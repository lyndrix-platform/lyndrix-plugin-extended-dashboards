"""Routes of the dashboard host (CONTRACTS §8), under ``/dashboards/{id}/…``.

Every route requires the plugin's read right through the core's
``require_permission`` — the entry ticket — and then decides with
``app.logic.access`` on the request identity's ``allows``. The one exception is
the stream, which an ``EventSource`` opens without headers: it carries a
short-lived ticket bound to user, dashboard, view and grant, and decides again
from the user's current rights when it connects and at least every minute.

Unknown and invisible look the same (404 with the same body). Errors have the
form ``{"error": {"code", "message", …}}``. Request bodies are read with a size
cap and checked here, so bad input never becomes a 500.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from core.api import ApiIdentity, require_permission
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from ..logic import repository
from ..logic.access import (
    AccessDenied,
    Checker,
    Grant,
    decide,
    require_control,
    require_entity,
    require_feature_control,
    require_view,
    require_visible,
    split_entity,
    visible_dashboards,
)
from ..logic.catalog import DashboardEntry
from ..logic.connectors import ConnectorError, ConnectorRuntime
from ..logic.connectors.calls import ERRORS
from ..logic.connectors.limits import valid_connector
from ..logic.connectors.protocol import QUERY_KINDS
from ..logic.host import (
    CARD_DATA_TTL,
    DashboardHost,
    ScopeTooLarge,
    StreamLimit,
    away_plan,
    check_openings,
    connector_uses,
    dashboard_url,
    filter_history,
    openings_to_check,
    openings_uses,
)
from ..logic.sources import SourceError, SourcesService
from ..logic.tickets import MAX_TICKET_LENGTH
from ..model.dashboard import REGIONS
from ..model.issues import leveled
from ..model.sources import ACCESS_FILE, LOCAL_SOURCE
from .sources import (
    MAX_DOCUMENT_BODY,
    _error,
    _hash_or_none,
    _int_or_none,
    _is_admin,
    _read_body,
    _Reply,
    _save_response,
)

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"
PERM_READ = f"plugin:{PLUGIN_ID}:api:read"
PERM_MANAGE = f"plugin:{PLUGIN_ID}:config:manage"

STREAM_ROUTE = "/dashboards/{dashboard_id}/stream"
#: Routes that authenticate by ticket instead of a permission dependency.
TICKET_ROUTES = frozenset({STREAM_ROUTE})
STREAM_PURPOSE = "dash-stream"
KEEPALIVE_SECONDS = 15.0

MAX_ACTION_BODY = 16 * 1024
MAX_QUERY_BODY = 8 * 1024
MAX_AWAY_BODY = 1024
MAX_ENTITY_REF = 300
MAX_ACTION = 64
MAX_VIEW_ID = 48
#: The one body for every reason a card's data is not served: unknown or
#: invisible dashboard, invisible view, unknown card, a card without host data.
CARD_NOT_FOUND = AccessDenied(404, "card_not_found", "card not found")


@dataclass(frozen=True)
class Caller:
    """Who asks. The system API key has no user: no personal account, no groups."""

    user: str
    checker: Checker
    system: bool


def caller_of(identity: Any) -> Caller:
    return Caller(
        user=str(identity.username),
        checker=identity.allows,
        system=getattr(identity, "is_system", False) is True,
    )


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'), ensure_ascii=False)}\n\n"


def _card_types(document: dict[str, Any]) -> list[str]:
    """Card types in the caller's document, so the browser loads only those bundles."""
    found = {
        card["type"]
        for view in document.get("views") or []
        for region in REGIONS
        for card in view.get(region) or []
        if isinstance(card, dict) and isinstance(card.get("type"), str)
    }
    return sorted(found)


def _matches(header: str | None, tag: str) -> bool:
    return header is not None and any(part.strip() == tag for part in header.split(","))


def build_dashboards_router(host: DashboardHost, sources: SourcesService) -> APIRouter:
    router = APIRouter(tags=["Extended Dashboards: dashboards"])
    read = Depends(require_permission(PERM_READ))
    manage = Depends(require_permission(PERM_MANAGE))

    async def guarded(call: Callable[[], Awaitable[Any]]) -> Any:
        try:
            return await call()
        except _Reply as exc:
            return _error(exc.status, exc.code, exc.message, exc.issues, **exc.extra)
        except AccessDenied as exc:
            return JSONResponse(exc.as_dict(), status_code=exc.status)
        except ConnectorError as exc:
            return JSONResponse({"error": exc.to_dict()}, status_code=exc.status)
        except StreamLimit as exc:
            return _error(exc.status, exc.code, exc.message)
        except ScopeTooLarge:
            return _error(422, "dashboard_too_large", "this dashboard names more entities than one view may hold")
        except SourceError as exc:
            return _error(exc.status, exc.code, exc.message, exc.issues)

    def visible(dashboard_id: str, checker: Checker) -> tuple[DashboardEntry, Grant]:
        entry = host.catalog.get(dashboard_id)
        grant = require_visible(decide(entry.model if entry is not None else None, checker))
        assert entry is not None  # a visible grant needs a model
        return entry, grant

    def runtime() -> ConnectorRuntime:
        if not host.running or host.runtime is None:
            raise _Reply(503, "not_ready", "the dashboard host is starting - retry shortly")
        return host.runtime

    async def groups_of(caller: Caller) -> frozenset[str]:
        return frozenset() if caller.system else frozenset(await host.group_loader(caller.user))

    async def scope_for(caller: Caller, grant: Grant, uses: dict[str, Any]) -> Any:
        groups = await groups_of(caller)
        return runtime().scope(caller.user, groups, uses, manage=grant.manage, personal=not caller.system)

    def throttle(kind: str, caller: Caller) -> None:
        if not host.limiter.allow(f"{kind}:{caller.user}"):
            raise _Reply(429, "rate_limited", "too many requests - slow down")

    # ── Dashboards ───────────────────────────────────────────────────────────

    @router.get("/dashboards")
    async def list_dashboards(identity: ApiIdentity = read) -> Any:
        caller = caller_of(identity)
        entries = visible_dashboards([entry.model for entry in host.catalog.dashboards()], caller.checker)
        for entry in entries:
            entry["url"] = dashboard_url(entry["id"])
        return {"dashboards": entries}

    @router.get("/dashboards/{dashboard_id}")
    async def get_dashboard(dashboard_id: str, request: Request, identity: ApiIdentity = read) -> Any:
        async def run() -> Any:
            caller = caller_of(identity)
            _entry, grant = visible(dashboard_id, caller.checker)
            uses = connector_uses(grant)
            if host.running:
                connectors = runtime().access_views(await scope_for(caller, grant, uses))
            else:
                connectors = [
                    {"connector": name, "access": "unavailable", "phase": "error", "error": "connector_unavailable"}
                    for name in sorted(uses)
                ]
            # The document is covered by the grant's etag; the connector states
            # are live, so the validator covers them too.
            live = hashlib.sha256(json.dumps(connectors, sort_keys=True).encode("utf-8")).hexdigest()[:8]
            tag = f'"{grant.etag}-{live}"'
            headers = {"ETag": tag, "Cache-Control": "no-cache"}
            if _matches(request.headers.get("if-none-match"), tag):
                return Response(status_code=304, headers=headers)
            document = grant.client_document()
            assert document is not None
            body = {
                "dashboard": document,
                "etag": grant.etag,
                "url": dashboard_url(grant.dashboard_id or dashboard_id),
                "views": list(grant.view_ids),
                "default_view": grant.default_view,
                "can_control": {view: view in grant.control_view_ids for view in grant.view_ids},
                "feature_control": grant.feature_control,
                "manage": grant.manage,
                "card_types": _card_types(document),
                "connectors": connectors,
            }
            return JSONResponse(body, headers=headers)

        return await guarded(run)

    @router.get("/dashboards/{dashboard_id}/cards/{card_id}/data")
    async def card_data(
        dashboard_id: str,
        card_id: str,
        view: str | None = Query(default=None, max_length=MAX_VIEW_ID),
        identity: ApiIdentity = read,
    ) -> Any:
        """Data the host fetches for a card (``checks``, ``pipeline``): names and
        results only; the card's URLs and ids stay on the server. Same rights as
        ``GET /dashboards/{id}``; every refusal is the same 404."""

        async def run() -> Any:
            caller = caller_of(identity)
            throttle("carddata", caller)
            try:
                entry, grant = visible(dashboard_id, caller.checker)
                view_id = require_view(grant, view)
            except AccessDenied:
                raise AccessDenied(CARD_NOT_FOUND.status, CARD_NOT_FOUND.code, CARD_NOT_FOUND.message) from None
            # Only now the full model: the view passed, so the card must be one of it.
            model_view = entry.model.view(view_id)
            card = next((c for c in model_view.cards if c.id == card_id), None) if model_view else None
            if card is None or card.type not in CARD_DATA_TTL:
                raise AccessDenied(CARD_NOT_FOUND.status, CARD_NOT_FOUND.code, CARD_NOT_FOUND.message)
            if host.service is None:
                raise _Reply(503, "not_ready", "the dashboard host is starting - retry shortly")
            body = await host.card_data(entry, view_id, card)
            return JSONResponse(body, headers={"Cache-Control": "no-store"})

        return await guarded(run)

    # ── Stream ───────────────────────────────────────────────────────────────

    @router.post("/dashboards/{dashboard_id}/stream/ticket")
    async def stream_ticket(
        dashboard_id: str,
        view: str | None = Query(default=None, max_length=MAX_VIEW_ID),
        identity: ApiIdentity = read,
    ) -> Any:
        """A one-minute ticket for one view. The stream decides again from the
        user's current rights; a credential whose rights differ from its
        owner's (a scoped API key) gets no ticket rather than a wider stream."""

        async def run() -> Any:
            caller = caller_of(identity)
            if caller.system:
                raise _Reply(403, "stream_needs_user", "a live stream needs a user account")
            entry, grant = visible(dashboard_id, caller.checker)
            view_id = require_view(grant, view)
            checker, _groups = await host.rights_of(caller.user)
            if decide(entry.model, checker).etag != grant.etag:
                raise _Reply(
                    403, "stream_not_available", "this credential cannot open a live stream for this dashboard"
                )
            claims = {"p": STREAM_PURPOSE, "d": dashboard_id, "v": view_id, "g": grant.etag}
            return {
                "ticket": host.tickets.issue(caller.user, claims=claims),
                "expires_in": host.tickets.ttl,
                "view": view_id,
            }

        return await guarded(run)

    @router.get(STREAM_ROUTE)
    async def stream(
        dashboard_id: str,
        request: Request,
        ticket: str | None = Query(default=None, max_length=MAX_TICKET_LENGTH),
        view: str | None = Query(default=None, max_length=MAX_VIEW_ID),
    ) -> Any:
        """Live states of one view as Server-Sent Events: ``snapshot``, then
        ``state`` / ``status`` (``timers`` / ``notices`` where the view has such a
        card), ``ping`` every 15 s, ``reload`` when rights or
        the dashboard changed (the stream ends; fetch a new ticket)."""

        async def run() -> Any:
            opened = host.tickets.verify_claims(ticket)
            user, claims = opened if opened is not None else ("", {})
            if (
                opened is None
                or claims.get("p") != STREAM_PURPOSE
                or claims.get("d") != dashboard_id
                or (view is not None and view != claims.get("v"))
            ):
                raise _Reply(401, "invalid_ticket", "stream ticket missing, invalid or expired")
            runtime()
            host.book.check(user)
            checker, groups = await host.rights_of(user)
            entry = host.catalog.get(dashboard_id)
            grant = decide(entry.model if entry is not None else None, checker)
            view_id = require_view(grant, claims.get("v"))
            assert entry is not None
            if grant.etag != claims.get("g"):
                raise _Reply(409, "grant_changed", "your rights or the dashboard changed - reload it")
            live = host.new_stream(user, groups, entry, grant, view_id)
            return StreamingResponse(
                _events(host, live, request),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
            )

        return await guarded(run)

    # ── Action, query, away ──────────────────────────────────────────────────

    @router.post("/dashboards/{dashboard_id}/action")
    async def action(dashboard_id: str, request: Request, identity: ApiIdentity = read) -> Any:
        """``{entity, action, data?, confirmed?}`` — switch one entity. The access
        library and the runtime both check; the connector's own reply is not
        passed on (new states arrive on the stream)."""

        async def run() -> Any:
            caller = caller_of(identity)
            body = await _read_body(request, MAX_ACTION_BODY)
            _only(body, {"entity", "action", "data", "confirmed"})
            entity = _text(body.get("entity"), "entity", MAX_ENTITY_REF)
            name = _text(body.get("action"), "action", MAX_ACTION)
            data = body.get("data")
            if data is None:
                data = {}
            if not isinstance(data, dict):
                raise _Reply(400, "invalid_body", "data must be an object")
            confirmed = body.get("confirmed", False)
            if not isinstance(confirmed, bool):
                raise _Reply(400, "invalid_body", "confirmed must be true or false")
            throttle("action", caller)
            _entry, grant = visible(dashboard_id, caller.checker)
            require_control(grant, entity, name)
            connector, entity_id = split_entity(entity)
            scope = await scope_for(caller, grant, connector_uses(grant))
            await runtime().call(scope, connector, entity_id, name, data, confirmed=confirmed)
            return {"ok": True}

        return await guarded(run)

    @router.post("/dashboards/{dashboard_id}/query")
    async def query(dashboard_id: str, request: Request, identity: ApiIdentity = read) -> Any:
        """``{connector?, kind, params}`` — one read of the closed list. An
        ``entity_id`` may be qualified (``ha/light.x``) or plain (then
        ``connector``, else the dashboard's default connector)."""

        async def run() -> Any:
            caller = caller_of(identity)
            body = await _read_body(request, MAX_QUERY_BODY)
            _only(body, {"connector", "kind", "params"})
            kind = body.get("kind")
            if not isinstance(kind, str) or kind not in QUERY_KINDS:
                raise _Reply(422, "bad_query", "unknown query kind")
            params = body.get("params", {})
            if not isinstance(params, dict):
                raise _Reply(400, "invalid_body", "params must be an object")
            named = body.get("connector")
            if named is not None and not valid_connector(named):
                raise _Reply(400, "invalid_body", "connector must be a connector name")
            throttle("query", caller)
            entry, grant = visible(dashboard_id, caller.checker)
            entity_id: str | None = None
            if kind == "registries":
                if not grant.manage:
                    raise ConnectorError(
                        "manage_required",
                        "registries are only available to dashboard editors",
                        ERRORS["manage_required"],
                    )
                connector = named or entry.model.default_connector
                if connector is None:
                    raise _Reply(422, "bad_parameter", "say which connector")
                clean = params
            else:
                ref = params.get("entity_id")
                if not isinstance(ref, str) or not 0 < len(ref) <= MAX_ENTITY_REF:
                    raise _Reply(422, "bad_parameter", "params.entity_id is required")
                prefix = named or entry.model.default_connector
                qualified = ref if "/" in ref else f"{prefix}/{ref}"
                connector, entity_id = require_entity(grant, qualified)
                if named is not None and named != connector:
                    raise _Reply(400, "invalid_body", "connector does not match the entity")
                clean = {**params, "entity_id": entity_id}
            scope = await scope_for(caller, grant, connector_uses(grant))
            result = await runtime().query(scope, connector, kind, clean)
            if kind == "image":
                return _image(result)
            if kind == "history":
                result = filter_history(result, grant.attributes.get(f"{connector}/{entity_id}", ()))
            return {"kind": kind, "result": result}

        return await guarded(run)

    @router.post("/dashboards/{dashboard_id}/away")
    async def away(dashboard_id: str, request: Request, identity: ApiIdentity = read) -> Any:
        """Run ``features.away.steps`` in order. The host takes entities and
        actions from the configuration; the body is empty, ``{}`` or
        ``{"confirmed": true|false}``. A failing step does not stop the others.

        Window check first (``features.safety.openings``, unless
        ``features.away.check_openings`` is false): an open or unknown contact
        without ``confirmed: true`` is ``409 confirmation_required`` with
        ``error.openings`` and nothing runs. ``confirmed`` confirms the openings
        only; the steps themselves always ran confirmed (``confirmed=True`` per
        call) — pressing the away button is the confirmation for them."""

        async def run() -> Any:
            caller = caller_of(identity)
            body = await _read_body(request, MAX_AWAY_BODY, empty_ok=True)
            _only(body, {"confirmed"})
            confirmed = body.get("confirmed", False)
            if not isinstance(confirmed, bool):
                raise _Reply(400, "invalid_body", "confirmed must be true or false")
            throttle("action", caller)
            entry, grant = visible(dashboard_id, caller.checker)
            require_feature_control(grant)
            steps, uses = away_plan(entry.model, grant)
            if not steps:
                raise _Reply(404, "feature_not_configured", "this dashboard has no away sequence")
            openings: list[dict[str, Any]] = []
            to_check = openings_to_check(entry.model)
            if to_check:
                reading = await scope_for(caller, grant, openings_uses(grant, to_check))
                openings = await check_openings(runtime(), reading, to_check)
            if openings and confirmed is not True:
                raise _Reply(
                    409,
                    "confirmation_required",
                    "windows or doors are open or their state is unknown - confirm to leave anyway",
                    openings=openings,
                )
            scope = await scope_for(caller, grant, uses)
            results = []
            for step in steps:
                item: dict[str, Any] = {"entity": step.entity, "action": step.action, "ok": True}
                if step.name:
                    item["name"] = step.name
                connector, entity_id = split_entity(step.entity)
                try:
                    await runtime().call(scope, connector, entity_id, step.action, {}, confirmed=True)
                except ConnectorError as exc:
                    item.update(ok=False, error={"code": exc.code, "message": str(exc)})
                results.append(item)
            return {"ok": all(item["ok"] for item in results), "steps": results, "openings": openings}

        return await guarded(run)

    # ── Connectors and cards ─────────────────────────────────────────────────

    @router.get("/connectors")
    async def connectors(identity: ApiIdentity = read) -> Any:
        """Connectors with their declaration and the caller's own resolved
        account as ``{label, scope}`` — never an account id, never another
        user's account. ``accounts_api`` (where a connector plugin's accounts
        are managed) carries ``manage``: whether THIS caller holds the
        connector's ``accounts.manage`` permission."""

        async def run() -> Any:
            caller = caller_of(identity)
            if not host.running or host.runtime is None:
                return {"connectors": []}
            groups = await groups_of(caller)
            scope = host.runtime.scope(caller.user, groups, {}, personal=not caller.system)
            entries = host.runtime.describe(scope)
            for entry in entries:
                api = entry.get("accounts_api")
                if api is not None:
                    api["manage"] = bool(caller.checker(api["permission"]))
            return {"connectors": entries}

        return await guarded(run)

    @router.get("/cards")
    async def cards(identity: ApiIdentity = read) -> Any:
        registry = host.catalog.registry
        return {
            "cards": [
                {
                    "type": card.name,
                    "title": card.title,
                    "description": card.description,
                    "schema": card.schema,
                    "attributes": list(card.attributes),
                    "plugin": card.plugin,
                    "control": card.control,
                }
                for card in sorted(registry.cards.values(), key=lambda c: c.name)
            ],
            "features": [
                {"type": f.name, "title": f.title, "description": f.description, "schema": f.schema}
                for f in sorted(registry.features.values(), key=lambda f: f.name)
            ],
            "packs": host.card_packs(),
        }

    # ── Rights ───────────────────────────────────────────────────────────────

    @router.get("/access")
    async def get_access(identity: ApiIdentity = manage) -> Any:
        """The access document of the built-in source and the registration state."""

        async def run() -> Any:
            if not sources.is_ready:
                raise _Reply(503, "not_ready", "Extended Dashboards database not ready - retry shortly.")
            doc = await asyncio.to_thread(repository.get_document, LOCAL_SOURCE, ACCESS_FILE)
            registration = host.status_view(manage=True)["dashboards_host"]["registration"]
            return {
                "source": LOCAL_SOURCE,
                "path": ACCESS_FILE,
                "content": doc["content"] if doc else "",
                "revision": doc["revision"] if doc else 0,
                "content_hash": (doc["content_hash"] or None) if doc else None,
                "error": leveled(doc["error"]) if doc and doc["error"] else None,
                "registration": registration,
            }

        return await guarded(run)

    @router.put("/access")
    async def put_access(request: Request, identity: ApiIdentity = manage) -> Any:
        """``{text, expected_revision?, expected_hash?}`` — like ``PUT /documents``:
        validated, stored as a new revision, a stale revision is a conflict."""

        async def run() -> Any:
            if not sources.is_ready:
                raise _Reply(503, "not_ready", "Extended Dashboards database not ready - retry shortly.")
            body = await _read_body(request, MAX_DOCUMENT_BODY)
            _only(body, {"text", "expected_revision", "expected_hash"})
            if not isinstance(body.get("text"), str):
                raise _Reply(400, "invalid_body", "text must be a string")
            result = await sources.save_document(
                LOCAL_SOURCE,
                ACCESS_FILE,
                body["text"],
                identity.username,
                expected_revision=_int_or_none(body, "expected_revision"),
                expected_hash=_hash_or_none(body),
            )
            return _save_response(result, _is_admin(identity))

        return await guarded(run)

    return router


# ── Helpers ──────────────────────────────────────────────────────────────────


def _only(body: dict[str, Any], allowed: set[str]) -> None:
    unknown = set(body) - allowed
    if unknown:
        raise _Reply(400, "invalid_body", f"unknown field: {sorted(unknown)[0][:40]}")


def _text(value: Any, what: str, limit: int) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= limit:
        raise _Reply(400, "invalid_body", f"{what} must be a text of 1-{limit} characters")
    return value


def _image(result: dict[str, Any]) -> Response:
    """The validated image as bytes (never inline HTML-capable content)."""
    return Response(
        content=base64.b64decode(result["data"], validate=True),
        media_type=result["content_type"],
        headers={
            "Cache-Control": "private, max-age=60",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


async def _feed_frames(host: DashboardHost, stream: Any) -> AsyncIterator[str]:
    """``timers`` / ``notices`` right after a snapshot, for the cards this view has."""
    for event in sorted(stream.feeds):
        body = await host.feed_body(event)
        if body is not None and not stream.released and stream.reload_reason is None:
            yield _sse(event, body)


async def _events(host: DashboardHost, stream: Any, request: Request) -> AsyncIterator[str]:
    """The SSE body. Opens the runtime session itself, so a response that is
    never iterated holds nothing; releases it on every way out."""
    try:
        try:
            host.attach(stream)
        except StreamLimit as exc:
            yield _sse("error", {"code": exc.code, "message": exc.message})
            return
        except RuntimeError:
            yield _sse("error", {"code": "not_ready", "message": "the dashboard host is not running"})
            return
        yield "retry: 3000\n\n"
        stream.subscriber.reset()
        yield _sse("snapshot", host.snapshot(stream))
        async for frame in _feed_frames(host, stream):
            yield frame
        while True:
            if stream.reload_reason is not None:
                yield _sse("reload", {"reason": stream.reload_reason})
                break
            if await request.is_disconnected():
                break
            try:
                event, data = await asyncio.wait_for(stream.subscriber.queue.get(), KEEPALIVE_SECONDS)
            except TimeoutError:
                yield _sse("ping", {"now": int(time.time())})
                continue
            if event == "reload":
                continue  # handled at the top of the loop
            if event == "resync":
                if stream.released:
                    continue  # ended meanwhile: no empty snapshot before the reload
                stream.subscriber.reset()
                yield _sse("snapshot", host.snapshot(stream))
                async for frame in _feed_frames(host, stream):
                    yield frame
            else:
                yield _sse(event, data)
    finally:
        host.release(stream)


def include_dashboard_routes(router: APIRouter, host: DashboardHost, sources: SourcesService) -> None:
    """The one line ``build_plugin_router`` needs."""
    router.include_router(build_dashboards_router(host, sources))
