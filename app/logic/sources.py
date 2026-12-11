"""Sources: where dashboards come from, how they are read, saved and scheduled.

One singleton (``sources_service``) owns

* source CRUD with the write-only credentials (Vault, keyed by source name),
* reading a source (``db`` nothing, ``path`` and ``git`` → files → ``ingest``),
* the periodic sync loop, which runs on exactly one instance (a lease),
* saving and deleting documents (what the editor calls),
* the catalog and the one-time conversion of an old wall configuration.

Cluster behaviour in short: the stored documents are in the shared database, so
every instance serves the same revisions. The sync loop runs where the lease
``extended_dashboards:sources`` is held. A manual sync or a save is performed by
the instance that receives the request: a git checkout is per instance, and the
database writes are idempotent (hash-compared, row-locked), so two instances
cannot corrupt each other — at worst one of two simultaneous edits is told
"conflict". After every change the instance emits
``extended_dashboards:documents_changed`` (``cluster=True``) and every instance
rebuilds its catalog.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC as _UTC
from typing import Any

from core.api import get_logger

from ..model.card_schema import CardRegistry
from ..model.issues import Issue, leveled
from ..model.migration import LEGACY_PATH, LEGACY_SOURCE, content_hash
from ..model.sources import (
    LOCAL_SOURCE,
    MAX_FILE_BYTES,
    SourceConfigError,
    allows_group_mapping,
    check_document_path,
    check_source_name,
    document_kind,
    normalize_config,
    repo_id,
)
from . import files as fs
from . import repository, wall
from .catalog import Catalog
from .cluster_lock import Busy, cluster_lock
from .git_bridge import GitBridge
from .ingest import SyncReport, ingest, issues_json, validate_full, validate_text

log = get_logger("Plugin:ExtendedDashboards:Sources")

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"
CHANGED_TOPIC = "extended_dashboards:documents_changed"
LEASE_NAME = "extended_dashboards:sources"
TICK_SECONDS = 30.0
DEFAULT_PATH_INTERVAL = 5
SECRET_KEY_PREFIX = "edash_source_secret."  # noqa: S105 - a Vault key prefix, not a password
MAX_SECRET_BYTES = 16 * 1024
MAX_SOURCES = 50

_NO_SECRET_CHANGE = object()  # a secret argument left out: keep the stored one
KEEP = _NO_SECRET_CHANGE


GIT_FAILED_MESSAGE = "the remote reported an error (details are shown to administrators)"


class SourceError(Exception):
    """An operator-facing error with a machine-readable ``code``.

    ``message`` is written for the caller and is the only text the API shows to
    everybody. ``detail`` is raw text from a component outside this plugin (the git
    component's error can name accounts and hosts); the API shows it to
    administrators only and it is kept in the source's ``last_error``."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        issues: list[dict[str, Any]] | None = None,
        *,
        detail: str | None = None,
    ):
        super().__init__(message)
        self.code, self.message, self.status, self.issues, self.detail = code, message, status, issues, detail

    @property
    def full_text(self) -> str:
        """For the status record and the administrator's view: the raw detail if there is one."""
        return self.detail or self.message


@dataclass
class SaveResult:
    """Outcome of a save, delete or restore. ``admin_detail`` holds raw text from
    the git component (it can name accounts); the API shows it to administrators only."""

    ok: bool
    status: str  # saved | unchanged | deleted | invalid | conflict | read_only | failed
    message: str = ""
    issues: list[dict[str, Any]] = field(default_factory=list)
    revision: int | None = None
    content_hash: str | None = None
    admin_detail: str | None = None
    # Set on a successful save: what the document is allowed to do but should look at.
    warnings: list[dict[str, Any]] | None = None

    def as_dict(self, *, admin: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok, "status": self.status, "message": self.message}
        if self.issues:
            out["issues"] = leveled(self.issues)
        if self.warnings is not None:
            out["warnings"] = self.warnings
        if self.revision is not None:
            out["revision"] = self.revision
        if self.content_hash is not None:
            out["content_hash"] = self.content_hash
        if self.admin_detail and admin:
            out["detail"] = self.admin_detail
        return out


def author_for(username: str) -> tuple[str, str]:
    """``(author_name, author_email)`` for the git commit of this user.

    The core does not expose a user's address to plugins, so the email is
    synthetic and cannot receive mail (``.invalid`` is reserved for that).
    """
    name = re.sub(r"[\x00-\x1f\x7f<>]", "", username or "").strip()[:100] or "user"
    local = re.sub(r"[^a-z0-9._-]", "-", name.lower())[:64].strip("-.") or "user"
    return name, f"{local}@users.invalid"


def split_roots(raw: Any) -> list[str]:
    """The allowed-roots setting: absolute directories separated by commas or new lines."""
    roots: list[str] = []
    for item in re.split(r"[,\n]", str(raw or "")):
        item = item.strip()
        if item.startswith("/") and "\x00" not in item and ".." not in item.split("/"):
            roots.append(item.rstrip("/") or "/")
    return roots


def default_root() -> str:
    import os

    return os.path.join(os.environ.get("STORAGE_DIR", "/data/storage"), "plugins", PLUGIN_ID, "sources")


class SourcesService:
    def __init__(self, catalog: Catalog | None = None) -> None:
        self.ctx: Any = None
        self.catalog = catalog or Catalog(CardRegistry.builtin())
        self.git: GitBridge | None = None
        self.is_ready = False
        self.roots: list[str] = [default_root()]
        # Permission ids the manifest declares itself; a dashboard using one needs no access document.
        self.reserved_permissions: frozenset[str] = frozenset()
        self.path_interval = DEFAULT_PATH_INTERVAL
        self._locks: dict[str, asyncio.Lock] = {}
        self._loop_task: asyncio.Task | None = None
        self._leader = False
        self._unsubscribed: Any = None

    # ── Wiring ──────────────────────────────────────────────────────────────

    def set_context(self, ctx: Any) -> None:
        self.ctx = ctx
        self.git = GitBridge(ctx)
        spawn = getattr(ctx, "create_task", None)
        if spawn is not None:
            self.catalog._spawn = lambda coro: spawn(coro, name="extended_dashboards:catalog")

    def register(self) -> None:
        """Hook the lease (once, from ``setup``); older cores start the loop directly."""
        on_lease = getattr(self.ctx, "on_lease", None)
        if on_lease is not None:
            on_lease(LEASE_NAME, acquired=self._on_acquired, lost=self._on_lost)
        else:
            self._on_acquired()

    async def apply_settings(self) -> None:
        values = (
            await self.ctx.aget_all_settings()
            if hasattr(self.ctx, "aget_all_settings")
            else self.ctx.get_all_settings()
        )
        roots = split_roots(values.get("path_roots"))
        self.roots = roots or [default_root()]
        try:
            interval = int(str(values.get("path_interval_minutes") or DEFAULT_PATH_INTERVAL))
        except ValueError:
            interval = DEFAULT_PATH_INTERVAL
        self.path_interval = min(max(interval, 1), 1440)

    async def start(self, reason: str = "") -> None:
        """The database is ready: convert an old wall configuration once, load the catalog."""
        await self.apply_settings()
        await asyncio.to_thread(self._ensure_default_root)
        try:
            result = await asyncio.to_thread(wall.takeover, self.catalog.registry)
            if result.get("changed"):
                await self._changed(LEGACY_SOURCE)
        except Exception as exc:  # the plugin must start even if this fails
            log.error(f"Converting the old wall configuration failed - {type(exc).__name__}: {str(exc)[:300]}")
        self.is_ready = True
        await self.catalog.rebuild()
        log.info(f"Sources ready ({reason}); catalog version {self.catalog.version}")

    def _ensure_default_root(self) -> None:
        import os

        try:
            os.makedirs(default_root(), mode=0o750, exist_ok=True)
        except OSError as exc:
            log.info(f"Default source directory not created: {exc.strerror or exc}")

    async def shutdown(self) -> None:
        self._on_lost()

    # ── Lease and loop ──────────────────────────────────────────────────────

    def _on_acquired(self, *_args: Any) -> None:
        self._leader = True
        if self._loop_task is None or self._loop_task.done():
            coro = self._loop()
            spawn = getattr(self.ctx, "create_task", None)
            self._loop_task = (
                spawn(coro, name="extended_dashboards:sources_loop") if spawn else asyncio.ensure_future(coro)
            )
            log.info("Source sync loop started (this instance holds the lease)")

    def _on_lost(self, *_args: Any) -> None:
        self._leader = False
        task, self._loop_task = self._loop_task, None
        if task is not None and not task.done():
            task.cancel()
            log.info("Source sync loop stopped")

    @property
    def is_leader(self) -> bool:
        return self._leader

    async def _loop(self) -> None:
        while True:
            try:
                if self.is_ready:
                    await self.sync_due()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error(f"Source sync tick failed - {type(exc).__name__}: {exc}")
            await asyncio.sleep(TICK_SECONDS)

    async def sync_due(self, now: float | None = None) -> list[str]:
        """Sync every git/path source whose interval has passed. Returns their names."""
        current = time.time() if now is None else now
        synced: list[str] = []
        for source in await asyncio.to_thread(repository.list_sources):
            if source["type"] == "db":
                continue
            interval = (
                source["config"].get("interval_minutes") if source["type"] == "git" else self.path_interval
            ) or 15
            last = source["last_sync_at"]
            if last is not None and current - last.replace(tzinfo=_UTC).timestamp() < interval * 60:
                continue
            try:
                await self.sync_source(source["name"], reason="scheduled")
                synced.append(source["name"])
            except SourceError:
                continue  # recorded in last_error; the next tick retries after the interval
        return synced

    # ── Secrets ─────────────────────────────────────────────────────────────

    def _secret_key(self, name: str) -> str:
        return f"{SECRET_KEY_PREFIX}{name}"

    async def _get_secret(self, name: str) -> str | None:
        value = await self.ctx.aget_secret(self._secret_key(name))
        return value or None

    async def _put_secret(self, name: str, value: str) -> None:
        """Store (or, with ``""``, clear) the credential. The value is never logged."""
        if not await self.ctx.aset_secret(self._secret_key(name), value):
            raise SourceError("secret_store_failed", "the credential could not be stored (is Vault available?)", 503)

    @staticmethod
    def check_secret(auth_type: str, value: Any) -> str:
        if not isinstance(value, str) or not value:
            raise SourceError("invalid_secret", "secret must be a non-empty string or null")
        if len(value.encode("utf-8")) > MAX_SECRET_BYTES:
            raise SourceError("invalid_secret", "secret is too large")
        if auth_type == "token" and re.search(r"\s", value):
            raise SourceError("invalid_secret", "a token must not contain whitespace")
        if auth_type == "ssh" and not (value.lstrip().startswith("-----BEGIN ") and "PRIVATE KEY" in value):
            raise SourceError("invalid_secret", "an ssh credential must be a PEM private key")
        if auth_type == "none":
            raise SourceError("invalid_secret", "auth_type 'none' takes no secret")
        return value

    # ── Source CRUD ─────────────────────────────────────────────────────────

    @staticmethod
    def public_source(row: dict[str, Any]) -> dict[str, Any]:
        """A source as the API shows it: the internal ``has_secret`` flag becomes a top-level boolean."""
        config = dict(row["config"])
        has_secret = bool(config.pop("has_secret", False))
        return {**row, "config": config, "has_secret": has_secret}

    async def list_sources(self) -> list[dict[str, Any]]:
        return [self.public_source(r) for r in await asyncio.to_thread(repository.list_sources)]

    async def _source(self, name: str) -> dict[str, Any]:
        row = await asyncio.to_thread(repository.get_source, name)
        if row is None:
            raise SourceError("not_found", f"source '{name}' does not exist", 404)
        return row

    async def create_source(self, name: Any, source_type: Any, config: Any, secret: Any = KEEP) -> dict[str, Any]:
        """Returns the stored row (``public_source`` makes it presentable)."""
        try:
            check_source_name(name)
            normalized = normalize_config(source_type, config)
        except SourceConfigError as exc:
            raise SourceError("invalid_source", exc.message) from exc
        if name == LOCAL_SOURCE:
            raise SourceError("conflict", "the name 'local' is reserved for the built-in source", 409)
        self._check_path_config(source_type, normalized)
        if len(await asyncio.to_thread(repository.list_sources)) >= MAX_SOURCES:
            raise SourceError("limit", f"at most {MAX_SOURCES} sources are supported", 409)
        if await asyncio.to_thread(repository.get_source, name) is not None:
            raise SourceError("conflict", f"source '{name}' already exists", 409)
        auth = normalized.get("auth_type", "none")
        has_secret = secret is not KEEP and secret is not None
        if has_secret:
            self.check_secret(auth, secret)
        stored = {**normalized, "has_secret": False} if source_type != "db" else normalized
        try:
            await asyncio.to_thread(
                repository.create_source, name, source_type, stored, writable=True if source_type == "db" else None
            )
        except repository.Invalid as exc:
            raise SourceError("conflict", exc.message, 409) from exc
        if has_secret:
            try:
                await self._put_secret(name, secret)  # type: ignore[arg-type]
                stored["has_secret"] = True
                await asyncio.to_thread(repository.update_source_config, name, stored, writable=None)
            except Exception:
                await asyncio.to_thread(repository.delete_source, name)
                raise
        self._after_config_change(name)
        return await self._source(name)

    def _check_path_config(self, source_type: str, config: dict[str, Any]) -> None:
        if source_type != "path":
            return
        try:
            fs.check_below_roots(self.roots, config["path"])
        except fs.PathRejected as exc:
            raise SourceError("invalid_source", f"path: {exc}") from exc

    async def update_source(self, name: str, config: Any = KEEP, secret: Any = KEEP) -> dict[str, Any]:
        row = await self._source(name)
        if name == LOCAL_SOURCE or row["type"] == "db":
            raise SourceError("invalid_source", "a db source has nothing to configure", 400)
        old = dict(row["config"])
        has_secret = bool(old.pop("has_secret", False))
        try:
            new = normalize_config(row["type"], old if config is KEEP else config)
        except SourceConfigError as exc:
            raise SourceError("invalid_source", exc.message) from exc
        self._check_path_config(row["type"], new)
        auth = new.get("auth_type", "none")
        if secret is not KEEP and secret is not None:
            self.check_secret(auth, secret)
        if secret is None or auth == "none":
            if has_secret:
                await self._put_secret(name, "")
            has_secret = False
        elif secret is not KEEP:
            await self._put_secret(name, secret)
            has_secret = True
        stored = {**new, "has_secret": has_secret} if row["type"] != "db" else new
        # A changed target invalidates what was known about it: check the write access again.
        await asyncio.to_thread(repository.update_source_config, name, stored, writable=None)
        if allows_group_mapping(row["type"], old) != allows_group_mapping(row["type"], new):
            # The documents are the same, but what their roles may do is not:
            # every instance re-reads the catalog and registers the roles again.
            await self._changed(name)
        self._after_config_change(name)
        return await self._source(name)

    async def delete_source(self, name: str) -> int:
        row = await self._source(name)
        if name == LOCAL_SOURCE:
            raise SourceError("invalid_source", "the built-in source 'local' cannot be deleted", 400)
        async with self._guard(name):
            removed = await asyncio.to_thread(repository.delete_source, name)
        if row["config"].get("has_secret"):
            try:
                await self._put_secret(name, "")
            except SourceError:
                log.warning(f"Source '{name}' deleted, but its credential could not be cleared in Vault")
        log.info(f"Source '{name}' deleted with {removed} document(s)")
        if removed:
            await self._changed(name)
        return removed

    def _after_config_change(self, name: str) -> None:
        """A new or changed source: read it and probe the write access in the background."""
        spawn = getattr(self.ctx, "create_task", None)
        if spawn is not None:
            spawn(self._first_contact(name), name=f"extended_dashboards:source_{name}")

    async def _first_contact(self, name: str) -> None:
        try:
            row = await self._source(name)
            if row["type"] == "db":
                return
            await self.sync_source(name, reason="configured")
            await self.check_write(name)
        except SourceError:
            return  # recorded in last_error
        except Exception as exc:
            log.error(f"Source '{name}': first contact failed - {type(exc).__name__}: {exc}")

    # ── Reading ─────────────────────────────────────────────────────────────

    def _lock(self, name: str) -> asyncio.Lock:
        return self._locks.setdefault(name, asyncio.Lock())

    @asynccontextmanager
    async def _guard(self, name: str) -> AsyncIterator[None]:
        """One piece of work on a source at a time: in this process, and — where
        the instances share a database — across all of them. A checkout and a
        folder are shared storage; without this two instances collide in git."""
        async with self._lock(name):
            try:
                async with cluster_lock(name):
                    yield
            except Busy:
                raise SourceError(
                    "source_busy", "another instance is working on this source - retry in a moment", 503
                ) from None

    async def _credentials(self, config: dict[str, Any], name: str) -> tuple[str, str | None]:
        auth = config.get("auth_type", "none")
        if auth == "none":
            return auth, None
        secret = await self._get_secret(name) if config.get("has_secret") else None
        if not secret:
            raise SourceError("no_credential", f"auth_type '{auth}' needs a stored credential", 409)
        return auth, secret

    def _scan(self, roots: list[str], directory: str, subdir: str) -> fs.Scan:
        with fs.open_dir(roots, directory, subdir=subdir) as fd:
            return fs.scan_documents(fd)

    async def _read(self, row: dict[str, Any]) -> fs.Scan:
        """The files of a ``path`` or ``git`` source (the git checkout is refreshed first)."""
        config = row["config"]
        if row["type"] == "path":
            return await asyncio.to_thread(self._scan, list(self.roots), config["path"], "")
        auth, secret = await self._credentials(config, row["name"])
        assert self.git is not None
        rid = repo_id(row["name"], config["url"])
        reply = await self.git.sync(rid, config["url"], config["branch"], auth, secret)
        if not reply.ok:
            raise SourceError("sync_failed", GIT_FAILED_MESSAGE, 502, detail=f"git: {reply.error}")
        checkout = self.git.checkout_dir(rid)
        return await asyncio.to_thread(self._scan, [checkout], checkout, config["subdir"])

    async def sync_source(self, name: str, *, reason: str = "manual") -> SyncReport:
        """Read the source and ingest it. ``db`` sources have nothing to read."""
        async with self._guard(name):
            return await self._sync_locked(await self._source(name), reason)

    async def _sync_locked(
        self, row: dict[str, Any], reason: str, updated_by_for: dict[str, str] | None = None
    ) -> SyncReport:
        name = row["name"]
        if row["type"] == "db":
            return SyncReport(name)
        try:
            try:
                scan = await self._read(row)
            except fs.PathRejected as exc:
                raise SourceError("sync_failed", f"directory: {exc}", 502) from exc
            report = await asyncio.to_thread(
                lambda: ingest(
                    name,
                    scan.files,
                    registry=self.catalog.registry,
                    file_errors=scan.errors,
                    updated_by=f"sync:{name}",
                    updated_by_for=updated_by_for,
                )
            )
        except SourceError as exc:
            await asyncio.to_thread(repository.set_source_status, name, synced=True, last_error=exc.full_text)
            log.warning(f"Source '{name}' ({reason}): sync failed - {exc.code}")
            raise
        except Exception as exc:
            await asyncio.to_thread(
                repository.set_source_status, name, synced=True, last_error=f"internal error: {type(exc).__name__}"
            )
            log.error(f"Source '{name}' ({reason}): sync failed - {type(exc).__name__}: {exc}")
            raise SourceError("sync_failed", "the source could not be read", 500) from exc
        await asyncio.to_thread(repository.set_source_status, name, synced=True, last_error=None)
        if report.removed:
            log.info(f"Source '{name}': sync removed {len(report.removed)} document(s): {', '.join(report.removed)}")
        if report.changed:
            await self._changed(name)
        return report

    # ── Change announcement ─────────────────────────────────────────────────

    async def _changed(self, source: str) -> int:
        version = await asyncio.to_thread(repository.bump_version)
        self._emit(source, version)
        self.catalog.request_rebuild()
        return version

    def _emit(self, source: str, version: int) -> None:
        # Payload: only what a peer needs to know; no content, no secrets.
        self.ctx.emit(CHANGED_TOPIC, {"source": source, "version": version}, cluster=True)

    def on_documents_changed(self, payload: Any = None) -> None:
        """A change from this or another instance: rebuild the catalog. Never re-emits."""
        self.catalog.request_rebuild()

    # ── Writing ─────────────────────────────────────────────────────────────

    @staticmethod
    def _too_large(text: str) -> list[dict[str, Any]]:
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            return [
                {
                    "path": "",
                    "line": None,
                    "column": None,
                    "code": "too_large",
                    "message": f"a document may be at most {MAX_FILE_BYTES // 1024} KiB",
                }
            ]
        return []

    async def _validate_for_save(self, source: str, path: str, text: str) -> tuple[str | None, list[dict[str, Any]]]:
        issues = self._too_large(text)
        if issues:
            return None, issues
        dashboard_id, errors, _model = await asyncio.to_thread(validate_text, path, text, self.catalog.registry)
        if errors:
            return None, issues_json(errors)
        if document_kind(path) == "dashboard":
            owner = (await asyncio.to_thread(repository.list_dashboard_ids, (source, path))).get(dashboard_id or "")
            if owner is not None:
                return None, [
                    {
                        "path": "id",
                        "line": None,
                        "column": None,
                        "code": "duplicate",
                        "message": f"dashboard id '{dashboard_id}' is already used by {owner[0]}/{owner[1]}",
                    }
                ]
        return dashboard_id, []

    @staticmethod
    def _check_target(source: str, path: str, *, deleting: bool = False) -> None:
        """A document of the old wall view (``*.legacy.yaml``) is no longer supported:
        it cannot be written or restored, only deleted."""
        try:
            check_document_path(path)
        except SourceConfigError as exc:
            raise SourceError("invalid_path", exc.message) from exc
        if deleting:
            return
        if path == LEGACY_PATH or path.endswith(".legacy.yaml") or path.endswith(".legacy.yml"):
            raise SourceError(
                "invalid_path", "documents of the old wall view are no longer supported; they can only be deleted", 400
            )

    @staticmethod
    def _conflict(current: dict[str, Any] | None, expected_revision: int | None, expected_hash: str | None) -> bool:
        have_rev = current["revision"] if current and current["revision"] > 0 else 0
        if expected_revision is None and expected_hash is None:
            return have_rev != 0  # no revision given: only creating is allowed
        if expected_revision is not None and expected_revision != have_rev:
            return True
        return expected_hash is not None and (
            current is None or have_rev == 0 or current["content_hash"] != expected_hash
        )

    async def save_document(
        self,
        source: str,
        path: str,
        text: str,
        user: str,
        *,
        expected_revision: int | None = None,
        expected_hash: str | None = None,
    ) -> SaveResult:
        """Validate and store ``text`` as the new revision of ``source/path``.

        Invalid text is never stored (the issues come back). ``expected_revision``
        or ``expected_hash`` is what the caller edited; a mismatch is a conflict,
        not an overwrite; omitting both means "create".
        """
        self._check_target(source, path)
        row = await self._source(source)
        if row["type"] == "db":
            result = await self._save_db(source, path, text, user, expected_revision, expected_hash)
        else:
            async with self._guard(source):
                result = await self._save_file(row, path, text, user, expected_revision, expected_hash)
        if result.ok and result.status in ("saved", "unchanged"):
            result.warnings = await self._warnings_for(path, text)
        if result.ok and result.status == "saved":
            await self._changed(source)
        return result

    def _from_doc(self, doc: dict[str, Any], status: str = "saved", message: str = "") -> SaveResult:
        return SaveResult(True, status, message, revision=doc["revision"], content_hash=doc["content_hash"])

    def _conflict_result(self, exc_or_doc: Any) -> SaveResult:
        return SaveResult(
            False,
            "conflict",
            "the document was changed by someone else; reload it and apply your edit again",
            revision=getattr(exc_or_doc, "revision", None),
            content_hash=getattr(exc_or_doc, "content_hash", None),
        )

    async def _save_db(self, source, path, text, user, expected_revision, expected_hash) -> SaveResult:  # type: ignore[no-untyped-def]
        dashboard_id, issues = await self._validate_for_save(source, path, text)
        if issues:
            return SaveResult(False, "invalid", "the document is not valid", issues)
        try:
            doc = await asyncio.to_thread(
                lambda: repository.upsert_document(
                    source,
                    path,
                    kind=document_kind(path),
                    content=text,
                    updated_by=user,
                    dashboard_id=dashboard_id,
                    expected_revision=expected_revision,
                    expected_hash=expected_hash,
                    require_expected=True,
                )
            )
        except repository.Conflict as exc:
            return self._conflict_result(exc)
        return self._from_doc(doc, "saved" if doc["changed"] else "unchanged")

    async def _writable(self, row: dict[str, Any]) -> tuple[bool, str | None]:
        if row["writable"] is None:
            checked = await self._check_write_locked(row)
            return checked["writable"], checked.get("detail")
        return bool(row["writable"]), row["last_error"]

    async def _save_file(self, row, path, text, user, expected_revision, expected_hash) -> SaveResult:  # type: ignore[no-untyped-def]
        source = row["name"]
        _dashboard_id, issues = await self._validate_for_save(source, path, text)
        if issues:
            return SaveResult(False, "invalid", "the document is not valid", issues)
        writable, detail = await self._writable(row)
        if not writable:
            return SaveResult(False, "read_only", "this source cannot be written to", admin_detail=detail)
        try:
            # Bring the stored documents up to date first, so an edit made outside
            # since the last sync is a conflict and not silently overwritten.
            await self._sync_locked(row, "before save")
        except SourceError as exc:
            return SaveResult(
                False, "failed", "the source could not be refreshed before saving", admin_detail=exc.full_text
            )
        current = await asyncio.to_thread(repository.get_document, source, path)
        if self._conflict(current, expected_revision, expected_hash):
            return self._conflict_result(_Current(current))
        # The refresh may have changed the ids in use.
        _dashboard_id, issues = await self._validate_for_save(source, path, text)
        if issues:
            return SaveResult(False, "invalid", "the document is not valid", issues)

        if row["type"] == "path":
            try:
                await asyncio.to_thread(self._write_path, list(self.roots), row["config"]["path"], "", path, text)
            except fs.PathRejected as exc:
                return SaveResult(False, "failed", f"the file could not be written: {exc}")
        else:
            failure = await self._push(row, path, text, user, f"Update {path} via Lyndrix")
            if failure is not None:
                return failure
        # Success: read the source back (the file now holds our text) and attribute the change to the user.
        try:
            await self._sync_locked(row, "after save", updated_by_for={path: user})
        except SourceError as exc:
            return SaveResult(
                False, "failed", "saved, but the source could not be read back", admin_detail=exc.full_text
            )
        doc = await asyncio.to_thread(repository.get_document, source, path)
        if doc is None or doc["content_hash"] != content_hash(text):
            return SaveResult(False, "failed", "saved, but the document was not accepted when read back")
        return self._from_doc(doc)

    @staticmethod
    def _write_path(roots: list[str], directory: str, subdir: str, name: str, text: str | None) -> None:
        with fs.open_dir(roots, directory, subdir=subdir) as fd:
            if text is None:
                fs.delete_document_file(fd, name)
            else:
                fs.write_document(fd, name, text)

    async def _push(
        self, row: dict[str, Any], path: str, text: str | None, user: str, message: str
    ) -> SaveResult | None:
        """Write (or remove) the file in the checkout and push; ``None`` means pushed.

        On any failure the checkout is put back to the remote state by a fresh
        ``git:sync`` and a failed ``SaveResult`` is returned; the stored revision
        stays as it was.
        """
        assert self.git is not None
        config = row["config"]
        auth, secret = await self._credentials(config, row["name"])
        rid = repo_id(row["name"], config["url"])
        checkout = self.git.checkout_dir(rid)
        try:
            await asyncio.to_thread(self._write_path, [checkout], checkout, config["subdir"], path, text)
        except fs.PathRejected as exc:
            return SaveResult(False, "failed", f"the file could not be written to the checkout: {exc}")
        reply = await self.git.commit_push(rid, message, config["branch"], auth, secret, author_for(user))
        if reply.ok:
            return None
        reset = await self.git.sync(rid, config["url"], config["branch"], auth, secret)
        if not reset.ok:
            log.warning(f"Source '{row['name']}': the checkout could not be reset after a failed push")
        return SaveResult(
            False,
            "failed",
            "the change could not be pushed; the previous revision stays in use",
            admin_detail=reply.error,
        )

    async def delete_document(
        self,
        source: str,
        path: str,
        user: str,
        *,
        expected_revision: int | None = None,
        expected_hash: str | None = None,
    ) -> SaveResult:
        """Delete a document: the row for ``db``, the file for ``path``, a commit for ``git``."""
        self._check_target(source, path, deleting=True)
        row = await self._source(source)
        if expected_revision is None and expected_hash is None:
            raise SourceError("revision_required", "say which revision you are deleting (expected_revision)", 400)
        async with self._guard(source):
            current = await asyncio.to_thread(repository.get_document, source, path)
            if current is None:
                raise SourceError("not_found", f"document '{source}/{path}' does not exist", 404)
            if self._conflict(current, expected_revision, expected_hash):
                return self._conflict_result(_Current(current))
            if row["type"] != "db":
                writable, detail = await self._writable(row)
                if not writable:
                    return SaveResult(False, "read_only", "this source cannot be written to", admin_detail=detail)
                if row["type"] == "path":
                    try:
                        await asyncio.to_thread(
                            self._write_path, list(self.roots), row["config"]["path"], "", path, None
                        )
                    except fs.PathRejected as exc:
                        return SaveResult(False, "failed", f"the file could not be deleted: {exc}")
                else:
                    failure = await self._push(row, path, None, user, f"Delete {path} via Lyndrix")
                    if failure is not None:
                        return failure
            await asyncio.to_thread(repository.delete_document, source, path)
        log.info(f"Document {source}/{path} deleted by {user}")
        await self._changed(source)
        return SaveResult(True, "deleted", "the document was deleted")

    async def restore_revision(
        self, source: str, path: str, revision: int, user: str, *, expected_revision: int | None
    ) -> SaveResult:
        """Save an older revision of a ``db`` document as a new one (history is never rewritten)."""
        self._check_target(source, path)
        row = await self._source(source)
        if row["type"] != "db":
            raise SourceError("invalid_source", "only db sources keep a history; use git for the others", 400)
        try:
            old = await asyncio.to_thread(repository.get_revision, source, path, revision)
        except repository.NotFound as exc:
            raise SourceError("not_found", exc.message, 404) from exc
        return await self.save_document(source, path, old["content"], user, expected_revision=expected_revision)

    # ── Write check ─────────────────────────────────────────────────────────

    async def check_write(self, name: str) -> dict[str, Any]:
        row = await self._source(name)
        async with self._guard(name):
            return await self._check_write_locked(row)

    async def _check_write_locked(self, row: dict[str, Any]) -> dict[str, Any]:
        """Probe and store ``Source.writable``. ``detail`` is raw and for administrators."""
        name = row["name"]
        if row["type"] == "db":
            return {"writable": True}
        detail: str | None = None
        try:
            if row["type"] == "path":
                writable = await asyncio.to_thread(self._probe_path, list(self.roots), row["config"]["path"])
            else:
                config = row["config"]
                auth, secret = await self._credentials(config, name)
                assert self.git is not None
                rid = repo_id(name, config["url"])
                synced = await self.git.sync(rid, config["url"], config["branch"], auth, secret)
                if not synced.ok:
                    writable, detail = False, f"git: {synced.error}"
                else:
                    reply = await self.git.check_write(rid, config["branch"], auth, secret)
                    writable, detail = reply.can_push is True, (None if reply.can_push else f"git: {reply.error}")
        except fs.PathRejected as exc:
            writable, detail = False, f"directory: {exc}"
        except SourceError as exc:
            writable, detail = False, exc.full_text
        changed = row["writable"] is not writable
        await asyncio.to_thread(
            repository.set_source_status,
            name,
            last_error=None if writable else f"write check: {detail}",
            writable=writable,
            set_writable=True,
        )
        if changed:
            await self._changed(name)
        return {"writable": writable, **({"detail": detail} if detail else {})}

    @staticmethod
    def _probe_path(roots: list[str], directory: str) -> bool:
        with fs.open_dir(roots, directory) as fd:
            fs.probe_writable(fd)
        return True

    # ── Validation without storing ──────────────────────────────────────────

    async def _permission_warnings(self, model: Any) -> list[Issue]:
        """``permission_undeclared`` for every permission ``model`` references that the
        registration would have to declare itself. Decided by ``build_plan`` with the
        catalog's access documents (in precedence order) and the manifest's reserved
        ids, for this one dashboard: another dashboard auto-declaring the same id
        does not count as a declaration."""
        from .access import build_plan
        from .host.host import access_sources

        rows = await asyncio.to_thread(repository.list_sources)
        plan = build_plan(
            access_sources(self.catalog.snapshot.access, rows),
            [model],
            reserved_permissions=self.reserved_permissions,
        )
        labels = {p.id: p.label for p in plan.permissions if p.auto}
        return [
            Issue(
                ref.path,
                f"dashboard '{model.id}' uses the permission '{ref.permission}', which no access document "
                f"declares; the plugin will create it automatically with the generated label "
                f"'{labels[ref.permission]}', so the dashboard still works",
                "permission_undeclared",
                ref.line,
                ref.column,
            )
            for ref in model.permission_refs
            if ref.permission in labels
        ]

    async def _warnings_for(self, path: str, text: str) -> list[dict[str, Any]]:
        """Warnings of a document that validated: the validator's own, plus undeclared permissions of a dashboard."""
        _id, errors, warnings, model = await asyncio.to_thread(validate_full, path, text, self.catalog.registry)
        if errors or model is None:
            return []
        if document_kind(path) == "dashboard":
            warnings = [*warnings, *await self._permission_warnings(model)]
        return leveled(issues_json(warnings), "warning")

    async def validate(self, text: str, path: str = "dashboard.yaml", source: str | None = None) -> dict[str, Any]:
        issues = self._too_large(text)
        warnings: list[dict[str, Any]] = []
        summary: dict[str, Any] = {}
        if not issues:
            _dashboard_id, errors, found, model = await asyncio.to_thread(
                validate_full, path, text, self.catalog.registry
            )
            issues = issues_json(errors)
            if model is not None and document_kind(path) == "dashboard":
                summary = {
                    "id": model.id,
                    "title": model.title,
                    "views": len(model.views),
                    "cards": len(model.cards),
                }
                owner = (await asyncio.to_thread(repository.list_dashboard_ids, (source or "", path))).get(model.id)
                if owner is not None:
                    issues = [
                        {
                            "path": "id",
                            "line": None,
                            "column": None,
                            "code": "duplicate",
                            "message": f"dashboard id '{model.id}' is already used by {owner[0]}/{owner[1]}",
                        }
                    ]
                else:
                    found = [*found, *await self._permission_warnings(model)]
            elif model is not None:
                summary = {"permissions": len(model.permissions), "roles": len(model.roles)}
            warnings = leveled(issues_json(found), "warning")
        return {"ok": not issues, "issues": [*leveled(issues), *warnings], "summary": summary}

    # ── The rejected text of a file ─────────────────────────────────────────

    def _read_checked(self, roots: list[str], directory: str, subdir: str, name: str, expected: str) -> str | None:
        """The file's text if it reads cleanly and hashes to ``expected``; never raises."""
        try:
            with fs.open_dir(roots, directory, subdir=subdir) as fd:
                text = fs.read_document(fd, name)
        except (fs.PathRejected, OSError, ValueError):
            return None
        return text if content_hash(text) == expected else None

    async def rejected_text(self, row: dict[str, Any], doc: dict[str, Any]) -> tuple[str | None, str | None]:
        """``(text, hash)`` of the file a stored error refers to.

        The hash is the stored ``error_hash`` (``None`` for ``db`` sources, no
        error, or an unreadable file, which has no text). The text is read from
        what is on disk now, by the same safe reader as the sync, and only
        returned when it hashes to that value — so a file changed since the last
        sync gives ``None``. No sync, no git request, no cross-instance lock: a
        half-written file just fails the comparison.
        """
        digest = doc.get("error_hash")
        if not doc.get("error") or row["type"] not in ("git", "path") or not digest or digest == "unreadable":
            return None, None
        config = row["config"]
        if row["type"] == "path":
            args = (list(self.roots), config["path"], "")
        else:
            if self.git is None:
                return None, digest
            checkout = self.git.checkout_dir(repo_id(row["name"], config["url"]))
            args = ([checkout], checkout, config["subdir"])
        text = await asyncio.to_thread(self._read_checked, *args, doc["path"], digest)
        return text, digest

    # ── Status ──────────────────────────────────────────────────────────────

    async def status_extra(self) -> dict[str, Any]:
        """Added to ``/status`` without touching its other fields."""
        wall_error = None
        if self.is_ready:
            try:
                wall_error = await asyncio.to_thread(repository.get_meta, wall.ERROR_KEY)
            except Exception:  # /status must answer even when the database hiccups
                wall_error = None
        return {
            "catalog_version": self.catalog.version,
            # Without the issue lists: /status needs only read access; details are in GET /documents.
            "problems": [
                {k: v for k, v in p.as_dict().items() if k in ("source", "path", "kind", "message")}
                for p in self.catalog.problems()
            ],
            "wall_derivation": {"error": wall_error},
        }


class _Current:
    """Adapter so a stored document dict looks like a ``repository.Conflict``."""

    def __init__(self, doc: dict[str, Any] | None) -> None:
        self.revision = doc["revision"] if doc else None
        self.content_hash = doc["content_hash"] if doc and doc["revision"] > 0 else None


sources_service = SourcesService()
