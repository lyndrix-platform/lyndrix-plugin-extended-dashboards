"""The catalog: every stored document, validated, in memory.

This is the interface later packages (permissions, stream, UI routes) use to ask
"which dashboards exist?". It is a per-instance view rebuilt from the database
on start and whenever ``extended_dashboards:documents_changed`` arrives, local or
from a peer. Readers always see one complete, immutable ``Snapshot`` — a rebuild
swaps the reference, nothing is locked around reads.

Validation happens here again (not only at ingest) because the card registry
can change: a stored document that no longer validates is reported as a problem
and its dashboard is not served, instead of crashing a card later.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from core.api import get_logger

from ..model.access_doc import AccessModel
from ..model.card_schema import CardRegistry
from ..model.dashboard import DashboardModel
from ..model.models import epoch
from . import repository
from .ingest import issues_json, validate_full

log = get_logger("Plugin:ExtendedDashboards:Catalog")

DEBOUNCE_SECONDS = 0.05


@dataclass(frozen=True)
class DashboardEntry:
    model: DashboardModel
    source: str
    source_type: str
    path: str
    revision: int
    writable: bool
    updated_at: Any
    content_hash: str

    @property
    def id(self) -> str:
        return self.model.id


@dataclass(frozen=True)
class Problem:
    """A document with something wrong.

    ``kind``: ``rejected`` (a newer version from the source was refused; the last
    valid one is still served), ``invalid`` (the stored text no longer validates,
    e.g. a card type disappeared; not served), ``duplicate_id`` (another
    document earlier in (source, path) order owns the id; not served) or
    ``card_pack_missing`` (the document is served, but cards of a card package
    that is not available are left out; its issues are warnings).
    """

    source: str
    path: str
    kind: str
    message: str
    issues: tuple[dict[str, Any], ...] = ()
    since: Any = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "path": self.path,
            "kind": self.kind,
            "message": self.message,
            "issues": list(self.issues),
            "since": epoch(self.since),
        }


@dataclass(frozen=True)
class Snapshot:
    version: int
    dashboards: tuple[DashboardEntry, ...] = ()
    by_id: Mapping[str, DashboardEntry] = field(default_factory=lambda: MappingProxyType({}))
    access: tuple[tuple[str, AccessModel], ...] = ()
    problems: tuple[Problem, ...] = ()


Loader = Callable[[], dict[str, Any]]


def build_snapshot(
    data: dict[str, Any],
    registry: CardRegistry,
    cache: dict[tuple[str, int], Any],
    registry_key: int | None = None,
) -> Snapshot:
    """Pure function of the stored rows and the registry (blocking: parses YAML).

    ``cache`` maps ``(content hash, registry key)`` to a validation outcome and is
    filled/pruned by the caller, so an unchanged document is parsed once.
    ``registry_key`` identifies the registry (default ``id(registry)``); a caller
    that swaps registries must pass a key that is never reused.
    """
    registry_key = id(registry) if registry_key is None else registry_key
    dashboards: list[DashboardEntry] = []
    by_id: dict[str, DashboardEntry] = {}
    access: list[tuple[str, AccessModel]] = []
    problems: list[Problem] = []

    for row in data["documents"]:
        kind, source, path = row["kind"], row["source"], row["path"]
        if kind not in ("dashboard", "access"):
            continue  # the legacy document is the wall dashboard's input, not a dashboard
        if row["error"]:
            problems.append(
                Problem(
                    source,
                    path,
                    "rejected",
                    "a newer version was rejected; "
                    + ("the last valid version is in use" if row["revision"] > 0 else "there is no valid version"),
                    tuple(row["error"]),
                    row["error_at"],
                )
            )
        if row["revision"] <= 0:
            continue
        key = (row["content_hash"], registry_key)
        outcome = cache.get(key)
        if outcome is None:
            outcome = validate_full(path, row["content"], registry)
        cache[key] = outcome
        _dashboard_id, errors, warnings, model = outcome
        if errors or model is None:
            problems.append(
                Problem(source, path, "invalid", "the stored document is no longer valid", tuple(issues_json(errors)))
            )
            continue
        if kind == "access":
            access.append((source, model))
            continue
        missing = [issue for issue in warnings if issue.code == "card_pack_missing"]
        if missing:
            problems.append(
                Problem(
                    source,
                    path,
                    "card_pack_missing",
                    f"{len(missing)} card(s) of an unavailable card package are left out; the dashboard is served",
                    tuple({**item, "level": "warning"} for item in issues_json(missing)),
                )
            )
        owner = by_id.get(model.id)
        if owner is not None:
            problems.append(
                Problem(
                    source,
                    path,
                    "duplicate_id",
                    f"dashboard id '{model.id}' is already used by {owner.source}/{owner.path}",
                )
            )
            continue
        entry = DashboardEntry(
            model=model,
            source=source,
            source_type=row["source_type"],
            path=path,
            revision=row["revision"],
            writable=row["source_writable"],
            updated_at=row["updated_at"],
            content_hash=row["content_hash"],
        )
        by_id[model.id] = entry
        dashboards.append(entry)
    return Snapshot(
        version=data["version"],
        dashboards=tuple(dashboards),
        by_id=MappingProxyType(by_id),
        access=tuple(access),
        problems=tuple(problems),
    )


class Catalog:
    def __init__(
        self,
        registry: CardRegistry | None = None,
        *,
        loader: Loader | None = None,
        spawn: Callable[..., Any] | None = None,
    ) -> None:
        self._registry = registry or CardRegistry.builtin()
        self._registry_serial = 0  # cache key of the registry; ``id()`` can be reused after a swap
        self._loader = loader or repository.load_catalog_rows
        self._spawn = spawn
        self._snapshot = Snapshot(version=0)
        self._subscribers: list[Callable[[Snapshot], None]] = []
        self._cache: dict[tuple[str, int], Any] = {}
        self._dirty = False
        self._runner: asyncio.Task | None = None
        self._rebuilds = 0

    # ── Reading (any thread, no locks) ──

    @property
    def snapshot(self) -> Snapshot:
        return self._snapshot

    @property
    def version(self) -> int:
        return self._snapshot.version

    @property
    def registry(self) -> CardRegistry:
        return self._registry

    @property
    def rebuilds(self) -> int:
        return self._rebuilds

    def dashboards(self) -> list[DashboardEntry]:
        return list(self._snapshot.dashboards)

    def get(self, dashboard_id: str) -> DashboardEntry | None:
        return self._snapshot.by_id.get(dashboard_id)

    def access_documents(self) -> list[tuple[str, AccessModel]]:
        return list(self._snapshot.access)

    def problems(self) -> list[Problem]:
        return list(self._snapshot.problems)

    # ── Change notification ──

    def subscribe(self, callback: Callable[[Snapshot], None]) -> Callable[[], None]:
        """Call ``callback(snapshot)`` after every rebuild. Returns the unsubscribe function."""
        self._subscribers.append(callback)

        def _unsubscribe() -> None:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

        return _unsubscribe

    def set_registry(self, registry: CardRegistry, *, rebuild: bool = True) -> None:
        """Another set of card types: validate everything again (the next rebuild).

        Before the first build was ever requested nothing is scheduled: that build
        reads the registry itself. ``rebuild=False`` only swaps (a host that stops)."""
        self._registry = registry
        self._registry_serial += 1
        if rebuild and (self._runner is not None or self._rebuilds > 0):
            self.request_rebuild()

    # ── Rebuilding ──

    def request_rebuild(self) -> None:
        """Schedule a rebuild; requests that arrive while one runs or waits are merged.
        Needs a running event loop (call it from handlers, not from threads)."""
        self._dirty = True
        if self._runner is not None and not self._runner.done():
            return
        loop = None if self._spawn else asyncio.get_running_loop()  # raise before a coroutine exists
        coroutine = self._run()
        self._runner = self._spawn(coroutine) if loop is None else loop.create_task(coroutine)

    async def _run(self) -> None:
        await asyncio.sleep(DEBOUNCE_SECONDS)  # let a burst of events finish first
        while self._dirty:
            self._dirty = False
            try:
                await self.rebuild()
            except Exception as exc:
                log.error(f"Catalog rebuild failed - {type(exc).__name__}: {exc}")
                return  # keep serving the previous snapshot; the next event retries

    async def rebuild(self) -> Snapshot:
        """Load, validate and swap. The old snapshot stays visible until the new one is complete."""
        registry, serial = self._registry, self._registry_serial
        data = await asyncio.to_thread(self._loader)
        cache = dict(self._cache)
        snapshot = await asyncio.to_thread(build_snapshot, data, registry, cache, serial)
        # Keep only what this build used, so the cache cannot grow without bound.
        live = {(r["content_hash"], serial) for r in data["documents"]}
        self._cache = {k: v for k, v in cache.items() if k in live}
        self._snapshot = snapshot
        self._rebuilds += 1
        for callback in list(self._subscribers):
            try:
                callback(snapshot)
            except Exception as exc:
                log.error(f"Catalog subscriber failed - {type(exc).__name__}: {exc}")
        return snapshot

    async def wait_idle(self) -> None:
        """Wait until no rebuild is pending (tests, shutdown)."""
        while self._runner is not None and not self._runner.done():
            await asyncio.shield(self._runner)

    def status(self) -> dict[str, Any]:
        snap = self._snapshot
        return {
            "version": snap.version,
            "dashboards": len(snap.dashboards),
            "problems": [p.as_dict() for p in snap.problems],
        }
