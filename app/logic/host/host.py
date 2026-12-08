"""The dashboard host: connects catalog, rights and connector runtime.

One ``DashboardHost`` per plugin instance (process). It owns

* the ``ConnectorRuntime`` (started in ``start``, stopped in ``stop``) and,
  when the setting ``demo_connector`` is on, the in-process demo connector —
  which talks to the runtime over the bus only, like any connector plugin;
* the registration of runtime permissions and roles: after the catalog's
  first build and after every catalog change, one coalesced job builds the plan
  and applies it off the event loop (``Registrar`` skips an unchanged plan);
* the sidebar entries: one per dashboard with ``nav: true``, or the overview
  alone while no dashboard has one (the manifest declares no entry itself);
* the open streams: limits, and one shared timer that re-checks every stream's
  rights at least every ``RECHECK_SECONDS`` (and at once after a catalog change).

Nothing here decides rights itself — that is ``app.logic.access`` — and nothing
here talks HTTP — that is ``app.api.dashboards``. Every instance of a cluster
runs its own host; there is no shared state beyond the catalog in the database.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ...model.access_doc import AccessModel
from ...model.sources import allows_group_mapping
from .. import repository
from ..access import (
    EMPTY_PLAN,
    AccessSource,
    ApplyResult,
    Checker,
    Registrar,
    RegistrationPlan,
    build_plan,
    decide,
    reserved_from_manifest,
)
from ..card_data import CheckTarget, PipelineProject, empty_checks, run_checks, run_pipeline
from ..cardpacks import CardPackRuntime
from ..cardpacks.limits import MEMORY_KEY as CARD_MEMORY_KEY
from ..catalog import Catalog, DashboardEntry, Snapshot
from ..connectors import ConnectorRuntime, Session, user_groups
from ..connectors.demo import DemoConnector
from ..service import ADMIN_TTL_SECONDS, PIPELINE_TTL_SECONDS
from ..stream import StreamHub
from ..tickets import TicketSigner
from .attributes import filter_states
from .carddata import CardDataCache
from .ratelimit import RateLimiter
from .scopes import ScopeTooLarge, connector_uses, view_entities
from .streams import FEED_EVENTS, LiveStream, StreamBook

try:  # the platform logger in the core, stdlib otherwise (tests)
    from core.api import get_logger

    log = get_logger("Plugin:ExtendedDashboards:Host")
except Exception:  # pragma: no cover
    log = logging.getLogger("Plugin:ExtendedDashboards:Host")

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"
RECHECK_SECONDS = 60.0
#: Card types whose data the host fetches itself, with the cache lifetime.
CARD_DATA_TTL = {"checks": ADMIN_TTL_SECONDS, "pipeline": PIPELINE_TTL_SECONDS}
EMPTY_CARD_PACKS = {"active": 0, "leaving": 0, "missing": 0, "refused": 0, "types": 0}
DASHBOARD_ROUTE = "/apps/lyndrix-plugin-extended_dashboards/dashboards"
NAV_GROUP = "Dashboards"
#: Id of the sidebar entry for the overview. The dot keeps it apart from every dashboard id (a slug has none).
OVERVIEW_NAV_ID = "plugin.overview"


def dashboard_url(dashboard_id: str) -> str:
    """The shell address of a dashboard (CONTRACTS §5)."""
    return f"{DASHBOARD_ROUTE}?dashboard={dashboard_id}"


# ── Settings ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class HostSettings:
    demo_connector: bool = False
    max_streams_per_user: int = 10
    max_streams_total: int = 200
    actions_per_minute: int = 60


def _int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high)


def parse_settings(values: Mapping[str, Any]) -> HostSettings:
    demo = str(values.get("demo_connector") or "").strip().lower() in ("1", "true", "yes", "on")
    return HostSettings(
        demo_connector=demo,
        max_streams_per_user=_int(values.get("max_streams_per_user"), 10, 1, 100),
        max_streams_total=_int(values.get("max_streams_total"), 200, 1, 5000),
        actions_per_minute=_int(values.get("actions_per_minute"), 60, 1, 6000),
    )


# ── Who is asking ────────────────────────────────────────────────────────────


def _deny(_permission: str) -> bool:
    return False


def load_user_checker(username: str) -> Checker:
    """Blocking (database): the permission check for ``username`` as the core
    judges an unscoped login of that user now, for a stream that has only a
    ticket. Fails closed.

    Core API >= 1.15 offers exactly this (``user_permission_checker``, the
    ``superadmin`` flag included). An older core has no user lookup for
    plugins: there the check is built from the effective permissions alone, so
    an account that holds its rights only through the superadmin flag gets no
    stream (the ticket route refuses when the two views differ)."""
    try:
        import core.api as core_api

        factory = getattr(core_api, "user_permission_checker", None)
        if factory is not None:
            checker: Checker = factory(username)
            return checker
        probe = core_api.ApiIdentity(method="session", username=username)
        permissions = frozenset(probe.effective_permissions())
        return core_api.ApiIdentity(method="session", username=username, permissions=permissions).allows
    except Exception:
        return _deny


def access_sources(access: Iterable[tuple[str, AccessModel]], rows: Iterable[Mapping[str, Any]]) -> list[AccessSource]:
    """The catalog's access documents (in source order) with each source's
    type and group-mapping flag."""
    by_name = {row["name"]: row for row in rows}
    out = []
    for name, model in access:
        row = by_name.get(name)
        if row is None:
            continue
        out.append(
            AccessSource(
                name=name,
                type=row["type"],
                model=model,
                allow_group_mapping=allows_group_mapping(row["type"], row.get("config")),
            )
        )
    return out


def entry_key(entry: DashboardEntry | None) -> tuple[Any, ...]:
    """What identifies one revision of a dashboard in the catalog."""
    return () if entry is None else (entry.source, entry.path, entry.revision, entry.content_hash)


def nav_entries(snapshot: Snapshot) -> list[dict[str, Any]]:
    """The plugin's sidebar entries: one per ``nav: true`` dashboard. The core
    filters entries only by the caller's right on the plugin, not per entry, so
    a dashboard that not everyone with that right may open (``access.view`` on
    it, or on every view) gets no entry.

    The manifest declares no sidebar entry. So that the page stays reachable
    before the first dashboard exists, and when every dashboard is restricted
    or has ``nav: false``, the overview gets an entry while no dashboard has
    one — never next to one: for a user who sees a single dashboard the
    overview opens that dashboard, and the sidebar would show it twice."""
    entries = []
    for entry in snapshot.dashboards:
        model = entry.model
        if not model.nav or model.access_view is not None:
            continue
        if all(view.access_view is not None for view in model.views):
            continue
        entries.append(
            {
                "id": model.id,
                "label": model.title,
                "url": dashboard_url(model.id),
                "icon": model.icon,
                "open_mode": "route",
                "group": NAV_GROUP,
            }
        )
    if not entries:
        entries.append(
            {
                "id": OVERVIEW_NAV_ID,
                "label": "Dashboards",
                "url": DASHBOARD_ROUTE,
                "icon": "dashboard",
                "open_mode": "route",
                "group": NAV_GROUP,
            }
        )
    return entries


# ── The host ─────────────────────────────────────────────────────────────────


class DashboardHost:
    def __init__(
        self,
        catalog: Catalog,
        *,
        manifest: Any = None,
        recheck_seconds: float = RECHECK_SECONDS,
        card_pack_options: Mapping[str, Any] | None = None,
    ) -> None:
        self.ctx: Any = None
        self.catalog = catalog
        self.runtime: ConnectorRuntime | None = None
        self.cardpacks: CardPackRuntime | None = None
        self._cardpack_options = dict(card_pack_options or {})  # tests: plugin_check, clock, grace, ...
        self.demo: DemoConnector | None = None
        self.settings = HostSettings()
        self.tickets = TicketSigner()
        self.hub = StreamHub()
        self.book = StreamBook(self.settings.max_streams_per_user, self.settings.max_streams_total)
        self.limiter = RateLimiter(self.settings.actions_per_minute)
        self.card_cache = CardDataCache()
        self.legacy: Any = None  # the wall service (``bind_legacy``): timers, notices, settings
        self.registrar = Registrar()
        self.plan: RegistrationPlan = EMPTY_PLAN
        self.registration: ApplyResult | None = None
        self.nav: list[dict[str, Any]] | None = None
        self.recheck_seconds = recheck_seconds
        # Replaceable in tests: how a ticket's user is checked again, and their groups.
        self.user_checker: Callable[[str], Checker] = load_user_checker
        self.group_loader: Callable[[str], Coroutine[Any, Any, frozenset[str]]] = user_groups
        self._reserved = reserved_from_manifest(manifest)
        self._started = False
        self._dirty = False
        self._sync_task: asyncio.Task | None = None
        self._recheck_task: asyncio.Task | None = None
        self._unsubscribe: Callable[[], None] | None = None

    # ── Lifecycle ──

    def set_context(self, ctx: Any) -> None:
        self.ctx = ctx

    @property
    def running(self) -> bool:
        return self._started and self.runtime is not None and self.runtime.running

    def _spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> asyncio.Task:
        spawn = getattr(self.ctx, "create_task", None)
        return spawn(coro, name=name) if callable(spawn) else asyncio.get_running_loop().create_task(coro, name=name)

    async def start(self) -> None:
        """Start the runtime and the jobs. Needs the running loop; never blocks it."""
        if self._started:
            return
        self.runtime = ConnectorRuntime(self.ctx, log=logging.getLogger("Plugin:ExtendedDashboards:connectors"))
        self.runtime.start()
        options: dict[str, Any] = {
            # The memory of card types lives in the plugin's key/value table, shared by every instance.
            "memory_load": lambda: repository.get_meta(CARD_MEMORY_KEY),
            "memory_save": lambda text: repository.set_meta(CARD_MEMORY_KEY, text),
            "spawn": lambda coro: self._spawn(coro, "extended_dashboards:card_memory"),
            **self._cardpack_options,
        }
        self.cardpacks = CardPackRuntime(
            self.ctx, self.catalog, log=logging.getLogger("Plugin:ExtendedDashboards:cardpacks"), **options
        )
        self.cardpacks.start()  # asks the card packages to announce (dash:cards_discover)
        self._started = True
        self._unsubscribe = self.catalog.subscribe(lambda _snapshot: self.request_sync())
        await self.apply_settings()
        self._recheck_task = self._spawn(self._recheck_loop(), "extended_dashboards:stream_recheck")
        self.request_sync()

    async def stop(self) -> None:
        """Release everything: streams (with ``reload``), sessions, the demo
        connector, the runtime's connections, the jobs."""
        self._started = False
        for task in (self._recheck_task, self._sync_task):
            if task is not None and not task.done():
                task.cancel()
        self._recheck_task = self._sync_task = None
        for stream in self.book.all():
            stream.end("stopping")
            self.release(stream)
        if self.runtime is not None:
            self.runtime.stop()  # empty wants while the connectors still listen
        if self.cardpacks is not None:
            self.cardpacks.stop()  # forgets the packages: a reloaded host starts empty and asks again
            self.cardpacks = None
        if self.demo is not None:
            if self.demo.running:
                self.demo.stop()
            # Its bus subscriptions belong to this ctx and die with it when the
            # plugin unloads; the next start builds a new one on the new ctx.
            self.demo = None
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self.registrar.forget()

    async def apply_settings(self) -> None:
        ctx = self.ctx
        if ctx is None:
            return
        try:
            if hasattr(ctx, "aget_all_settings"):
                values = await ctx.aget_all_settings()
            else:
                values = await asyncio.to_thread(ctx.get_all_settings)
        except Exception as exc:
            log.warning(f"Dashboard host: settings not readable - {type(exc).__name__}")
            return
        self.settings = parse_settings(values or {})
        self.book.per_user = self.settings.max_streams_per_user
        self.book.total = self.settings.max_streams_total
        self.limiter.configure(self.settings.actions_per_minute)
        self._apply_demo()

    def _apply_demo(self) -> None:
        if not self._started:
            return
        if self.settings.demo_connector:
            if self.demo is None:
                self.demo = DemoConnector(self.ctx)
            if not self.demo.running:
                self.demo.start()
                log.info("Dashboard host: demo connector started")
        elif self.demo is not None and self.demo.running:
            self.demo.stop()
            log.info("Dashboard host: demo connector stopped")

    # ── Catalog changes: registration, nav, streams ──

    def request_sync(self) -> None:
        """Coalesced: one job at a time, at most one more queued."""
        self._dirty = True
        if self._started and (self._sync_task is None or self._sync_task.done()):
            self._sync_task = self._spawn(self._sync_runner(), "extended_dashboards:host_sync")

    async def _sync_runner(self) -> None:
        while self._dirty and self._started:
            self._dirty = False
            if self.catalog.rebuilds == 0:
                return  # nothing loaded yet; the first build calls us again
            snapshot = self.catalog.snapshot
            for step in (self._register, self._publish_nav, self._recheck_after_change):
                try:
                    await step(snapshot)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.error(f"Dashboard host: {step.__name__} failed - {type(exc).__name__}: {exc}")

    async def _register(self, snapshot: Snapshot) -> None:
        rows = await asyncio.to_thread(repository.list_sources)
        plan = build_plan(
            access_sources(snapshot.access, rows),
            [entry.model for entry in snapshot.dashboards],
            reserved_permissions=self._reserved[0],
            reserved_roles=self._reserved[1],
        )
        if plan.problems != self.plan.problems:
            for problem in plan.problems:
                level = logging.INFO if problem.level == "info" else logging.WARNING
                log.log(level, f"Dashboard rights: {problem.code} - {problem.message}")
        self.plan = plan
        result = await asyncio.to_thread(self.registrar.apply, self.ctx, plan)
        self.registration = result
        if result.status == "failed":
            log.error(f"Dashboard rights: registration failed - {result.error}")
        elif result.status == "registered":
            log.info(f"Dashboard rights: {result.permissions} permission(s), {result.roles} role(s) registered")

    async def _publish_nav(self, snapshot: Snapshot) -> None:
        register = getattr(self.ctx, "register_nav_entries", None)
        if not callable(register):
            return
        entries = nav_entries(snapshot)
        if entries != self.nav:
            register(entries)
            self.nav = entries

    async def _recheck_after_change(self, _snapshot: Snapshot) -> None:
        await self.recheck()

    @property
    def supports_runtime_permissions(self) -> bool:
        return callable(getattr(self.ctx, "register_permissions", None)) and callable(
            getattr(self.ctx, "register_roles", None)
        )

    # ── Who is asking ──

    async def rights_of(self, user: str) -> tuple[Checker, frozenset[str]]:
        """A ticket user's permission check and groups, as the core sees them now."""
        checker = await asyncio.to_thread(self.user_checker, user)
        groups = await self.group_loader(user)
        return checker, frozenset(groups)

    # ── Plugin-wide data: timers and notices on the streams ──

    def bind_legacy(self, service: Any) -> None:
        """Connect the wall service, the source of timers, notices and the
        settings the card data needs. Called once when the router is built."""
        self.legacy = service

    def has_room_card(self, room: str) -> bool:
        """Is ``room`` the id of a ``room`` card in any dashboard of the catalog?"""
        return any(
            card.type == "room" and card.id == room for entry in self.catalog.dashboards() for card in entry.model.cards
        )

    def wants_feed(self, event: str) -> bool:
        return any(event in stream.feeds and not stream.released for stream in self.book.all())

    def publish_feed(self, event: str, body: Any) -> None:
        """Offer ``timers`` / ``notices`` to every open stream whose view has the card."""
        for stream in self.book.all():
            stream.feed(event, body)

    async def feed_body(self, event: str) -> dict[str, Any] | None:
        """The current body of a plugin-wide event (as the old route answers
        it), or ``None`` when it cannot be read now."""
        service = self.legacy
        if service is None:
            return None
        try:
            if event == "timers":
                return dict(await service.timers_body())
            if event == "notices":
                return dict(await service.notices_body())
        except Exception as exc:
            log.warning(f"Dashboard host: {event} not readable - {type(exc).__name__}")
        return None

    # ── Card data ──

    async def card_data(self, entry: DashboardEntry, view_id: str, card: Any) -> dict[str, Any]:
        """``{type, data, fetched_at}`` for a ``checks`` or ``pipeline`` card,
        from the card's validated configuration (server-only fields included -
        they go in, never out). Cached per dashboard revision, view and card."""
        service = self.legacy
        if service is None or card.type not in CARD_DATA_TTL:
            raise RuntimeError("card data is not available")
        settings = service.settings
        config = card.config
        demo = bool(settings.demo_mode)

        async def produce() -> dict[str, Any]:
            if card.type == "checks":
                nodes = [CheckTarget(str(c["name"]), str(c["url"])) for c in config.get("nodes") or []]
                apps = [CheckTarget(str(c["name"]), str(c["url"])) for c in config.get("apps") or []]
                if not nodes and not apps:
                    return empty_checks()
                return await run_checks(nodes, apps, demo=demo)
            projects = [
                PipelineProject(**{k: p[k] for k in PipelineProject.__dataclass_fields__})
                for p in config.get("projects") or []
            ]
            if not projects:
                return {"configured": False, "tasks": []}
            return await run_pipeline(
                projects,
                str(config.get("waiting_label") or ""),
                demo=demo,
                vikunja_url=settings.vikunja_url,
                vikunja_token=settings.vikunja_token,
            )

        key = (entry.id, entry_key(entry), view_id, card.id, demo)
        data, fetched_at = await self.card_cache.get(key, CARD_DATA_TTL[card.type], produce)
        return {"type": card.type, "data": data, "fetched_at": fetched_at}

    # ── Streams ──

    def new_stream(
        self, user: str, groups: frozenset[str], entry: DashboardEntry, grant: Any, view_id: str
    ) -> LiveStream:
        """A stream object for one view (not yet open). Raises ``ScopeTooLarge``."""
        uses = connector_uses(grant, view_entities(entry.model, grant, view_id))
        view = entry.model.view(view_id)
        feeds = frozenset(FEED_EVENTS[c.type] for c in view.cards if c.type in FEED_EVENTS) if view else frozenset()
        return LiveStream(
            hub=self.hub,
            user=user,
            dashboard_id=entry.id,
            view_id=view_id,
            etag=grant.etag,
            groups=groups,
            entry_key=entry_key(entry),
            uses=uses,
            attributes=grant.attributes,
            feeds=feeds,
        )

    def attach(self, stream: LiveStream) -> Session:
        """Count the stream and open its runtime session. Raises ``StreamLimit``
        or ``RuntimeError`` (runtime not running); nothing is held then."""
        if not self.running or self.runtime is None:
            self.release(stream)
            raise RuntimeError("dashboard host is not running")
        try:
            self.book.add(stream)
            self.hub.add(stream.subscriber)
            scope = self.runtime.scope(stream.user, stream.groups, stream.uses)
            stream.session = self.runtime.open_session(scope, stream)
        except Exception:
            self.release(stream)
            raise
        return stream.session

    def release(self, stream: LiveStream) -> None:
        """Close the session and forget the stream. Idempotent; every exit path calls it."""
        session, stream.session = stream.session, None
        if session is not None and self.runtime is not None:
            self.runtime.close_session(session)
        self.book.remove(stream)
        self.hub.unsubscribe(stream.subscriber)
        stream.released = True

    def snapshot(self, stream: LiveStream) -> dict[str, Any]:
        """The ``snapshot`` event: filtered states, connector access, the grant's etag."""
        data: dict[str, Any] = {"states": {}, "connectors": []}
        if stream.session is not None and self.runtime is not None:
            data = self.runtime.snapshot(stream.session)
        return {
            "dashboard": stream.dashboard_id,
            "view": stream.view_id,
            "etag": stream.etag,
            "states": filter_states(data["states"], stream.attributes),
            "connectors": data["connectors"],
        }

    def stale(self, stream: LiveStream, checker: Checker, groups: frozenset[str]) -> str | None:
        """Why ``stream`` must be reopened, or ``None`` when everything it was
        opened with still holds."""
        entry = self.catalog.get(stream.dashboard_id)
        if entry is None or entry_key(entry) != stream.entry_key:
            return "dashboard_changed"
        grant = decide(entry.model, checker)
        if not grant.visible or stream.view_id not in grant.view_ids or grant.etag != stream.etag:
            return "access_changed"
        try:
            uses = connector_uses(grant, view_entities(entry.model, grant, stream.view_id))
        except ScopeTooLarge:
            return "access_changed"
        if uses != dict(stream.uses) or groups != stream.groups:
            return "access_changed"
        return None

    async def recheck(self) -> int:
        """Check every open stream again; end the stale ones. Returns how many ended."""
        streams = self.book.all()
        if not streams:
            return 0
        rights: dict[str, tuple[Checker, frozenset[str]]] = {}
        for user in sorted({s.user for s in streams}):
            rights[user] = await self.rights_of(user)
        ended = 0
        for stream in streams:
            if stream.released or stream.reload_reason is not None:
                continue
            reason = self.stale(stream, *rights[stream.user])
            if reason is not None:
                stream.end(reason)
                self.release(stream)
                ended += 1
        return ended

    async def _recheck_loop(self) -> None:
        while True:
            await asyncio.sleep(self.recheck_seconds)
            try:
                await self.recheck()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error(f"Dashboard host: stream re-check failed - {type(exc).__name__}: {exc}")

    # ── Health and status ──

    def health(self) -> tuple[str, dict[str, Any]]:
        if not self.running or self.runtime is None:
            return "ok", {"connectors": "not started"}
        status, details = self.runtime.health()
        return status, {"connectors": details, "streams": len(self.book)}

    async def load_card_memory(self) -> bool:
        """Read the remembered card types now (the database is ready): call it before the first
        catalog build, so a package type that nobody has announced yet is already "missing" and
        not "unknown". A no-op when it was read; ``False`` while the host or the database is not up."""
        return False if self.cardpacks is None else await self.cardpacks.load_memory()

    def card_packs(self) -> list[dict[str, Any]]:
        """Registered card packages and refused announcements (``GET /cards`` → ``packs``)."""
        return [] if self.cardpacks is None else self.cardpacks.view()

    def status_view(self, *, manage: bool) -> dict[str, Any]:
        """For ``/status``. Problem texts name dashboards and permissions, so
        they are for managers only; readers get the count."""
        result = self.registration
        registration: dict[str, Any] = {
            "supported": self.supports_runtime_permissions,
            "status": result.status if result is not None else "pending",
            "permissions": result.permissions if result is not None else 0,
            "roles": result.roles if result is not None else 0,
            "problems": len(self.plan.problems),
        }
        if manage:
            registration["problem_list"] = [p.as_dict() for p in self.plan.problems]
            if result is not None and result.error:
                registration["error"] = result.error
        connectors = []
        if self.runtime is not None:
            for item in self.runtime.describe():
                connectors.append({k: item[k] for k in ("connector", "name", "version", "state")})
        return {
            "dashboards_host": {
                "running": self.running,
                "streams": len(self.book),
                "demo_connector": self.settings.demo_connector,
                "connectors": connectors,
                "registration": registration,
                "card_packs": self.cardpacks.summary() if self.cardpacks is not None else EMPTY_CARD_PACKS,
                "nav_entries": None if self.nav is None else len(self.nav),
            }
        }
