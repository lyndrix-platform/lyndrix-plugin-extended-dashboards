"""The plugin's router: its plugin-wide routes and the assembly of the rest.

Mounted by the core at ``/api/plugins/lyndrix.plugin.extended_dashboards/``.

Here: ``/status``, the Jarvis session of a tablet, timers, notices and the
notify webhook - what every dashboard shares. The dashboards themselves
(``api/dashboards.py``) and sources and documents (``api/sources.py``) are
included at the end.

The router is registered ``public=True`` because two kinds of route cannot
carry a Lyndrix login: the SSE stream of a dashboard (``EventSource`` has no
``Authorization`` header; it authenticates with a short-lived ticket) and the
notify webhook (it authenticates with the plugin's ``notify_token``). **Every
other route declares its own ``require_permission`` dependency**, which
authenticates and authorizes in one step; ``tests/test_api.py`` and
``tests/test_dashboards_api.py`` fail if a route is added without one.

Permissions
-----------
``api:read``       see dashboards, timers and notices
``api:write``      switch things, manage timers, use Jarvis - what a wall tablet needs
``config:manage``  manage sources, documents and access
"""

from __future__ import annotations

import hmac
from typing import Any

from core.api import ApiIdentity, require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from ..logic import repository
from ..logic.host import DashboardHost
from ..logic.service import DashboardsService
from ..logic.sources import sources_service
from .dashboards import include_dashboard_routes
from .sources import include_source_routes

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"
PERM_READ = f"plugin:{PLUGIN_ID}:api:read"
PERM_WRITE = f"plugin:{PLUGIN_ID}:api:write"
PERM_MANAGE = f"plugin:{PLUGIN_ID}:config:manage"

# Webhook routes for automations and services: they authenticate with the
# plugin's own `notify_token` setting, not with a Lyndrix account.
TOKEN_ROUTES = frozenset({"/notify", "/notify/{key}"})


class TimerPayload(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    seconds: int = Field(ge=repository.MIN_TIMER_SECONDS, le=repository.MAX_TIMER_SECONDS)
    client_id: str | None = Field(default=None, max_length=64)
    room: str | None = Field(default=None, max_length=48)


class NoticePayload(BaseModel):
    text: str = Field(min_length=1, max_length=160)
    key: str | None = Field(default=None, max_length=64)
    icon: str | None = Field(default=None, max_length=48)
    level: str = Field(default="info", max_length=16)
    room: str | None = Field(default=None, max_length=48)
    minutes: int | None = Field(default=None, ge=1, le=repository.MAX_NOTICE_MINUTES)


def build_plugin_router(service: DashboardsService, host: DashboardHost | None = None) -> APIRouter:
    """The plugin's routes. With ``host`` also the dashboard host's routes
    (``api/dashboards.py``) and its part of ``/status``."""
    router = APIRouter(tags=["Extended Dashboards"])

    def _ensure_ready() -> None:
        if not service.is_ready:
            raise HTTPException(status_code=503, detail="Extended Dashboards database not ready — retry shortly.")

    # ── Status ───────────────────────────────────────────────────────────────

    @router.get("/status")
    async def status(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        out = {**service.status_view(), **await sources_service.status_extra()}
        if host is not None:
            out.update(host.status_view(manage=identity.allows(PERM_MANAGE)))
        return out

    # ── Jarvis ───────────────────────────────────────────────────────────────

    @router.post("/jarvis/session")
    async def jarvis_session(
        response: Response,
        client: str | None = Query(default=None, max_length=64),
        identity: ApiIdentity = Depends(require_permission(PERM_WRITE)),
    ) -> dict[str, Any]:
        """Where this tablet's Jarvis satellite listens and the token it shows
        there. Write permission: a viewer account gets no voice token. The
        token is in the body only — the tablet puts it into the socket's
        first message, never into a URL."""
        response.headers["Cache-Control"] = "no-store"
        client_id = None
        if client:
            try:
                client_id = repository.check_client_id(client)
            except repository.Invalid:
                client_id = None
        return service.jarvis.session(client_id)

    # ── Timers ───────────────────────────────────────────────────────────────

    @router.get("/timers")
    async def list_timers(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        return await service.timers_body()

    @router.post("/timers", status_code=201)
    async def create_timer(
        payload: TimerPayload, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        _ensure_ready()
        try:
            timer = await service.start_timer(
                label=payload.label,
                seconds=payload.seconds,
                client_id=payload.client_id,
                room=payload.room,
                username=identity.username,
                source="tablet" if payload.client_id else "api",
            )
        except repository.Invalid as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        return {"timer": timer}

    @router.delete("/timers/{timer_id}")
    async def delete_timer(
        timer_id: int, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        _ensure_ready()
        try:
            await service.cancel_timer(timer_id)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        return {"status": "ok"}

    # ── Notices ──────────────────────────────────────────────────────────────

    def _check_notify_token(request: Request) -> None:
        expected = service.settings.notify_token
        if not expected:
            raise HTTPException(status_code=503, detail="Set 'notify_token' in the plugin settings first.")
        given = request.headers.get("authorization", "")
        scheme, _, token = given.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="Wrong or missing notify token.")

    @router.post("/notify")
    async def notify(payload: NoticePayload, request: Request) -> dict[str, Any]:
        """Show a chip on the dashboards with a notices card (webhook for automations and
        services; `Authorization: Bearer <notify_token>`). The same `key`
        replaces an earlier chip."""
        _check_notify_token(request)
        _ensure_ready()
        try:
            notice = await service.put_notice(
                text=payload.text,
                key=payload.key,
                icon=payload.icon,
                level=payload.level,
                room=payload.room,
                minutes=payload.minutes,
                source="webhook",
            )
        except repository.Invalid as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        return {"notice": notice}

    @router.delete("/notify/{key}")
    async def unnotify(key: str, request: Request) -> dict[str, Any]:
        """Remove the chip sent under `key` (e.g. once the washer is emptied)."""
        _check_notify_token(request)
        _ensure_ready()
        try:
            await service.delete_notice(key=key)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        return {"status": "ok"}

    @router.get("/notices")
    async def list_notices(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        return await service.notices_body()

    @router.delete("/notices/{notice_id}")
    async def dismiss_notice(
        notice_id: int, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        """Tapped away on a tablet: gone on every tablet."""
        _ensure_ready()
        try:
            await service.delete_notice(notice_id=notice_id)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        return {"status": "ok"}

    include_source_routes(router)  # sources and documents (api/sources.py), all config:manage
    if host is not None:
        service.bind_host(host)
        host.bind_service(service)
        include_dashboard_routes(router, host, sources_service)  # /dashboards/…, /connectors, /cards, /access
    return router
