"""The plugin-wide service: what is not part of one dashboard.

It bootstraps the tables, reads the plugin settings the cards need on the
server (Jarvis, Vikunja, the notify token) and owns the two things every
dashboard shares: timers and notices. Home Assistant is not known here - a
dashboard reaches its systems through connector plugins (``logic/host``).

Cluster: every instance runs this service. Timers and notices live in the
shared database; a change is announced on the bus (``cluster=True``) and each
instance re-broadcasts to the streams it holds. Nothing here is state another
instance needs.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any

from ..model.migration import MARKER_KEY as MIGRATION_MARKER
from . import repository
from .jarvis import JarvisConfig

try:  # the platform logger when running in the core, stdlib otherwise (tests)
    from core.api import get_logger

    log = get_logger("Plugin:ExtendedDashboards")
except Exception:  # pragma: no cover - exercised only outside the core
    import logging

    log = logging.getLogger("Plugin:ExtendedDashboards")

TIMERS_CHANGED_TOPIC = "extended_dashboards:timers_changed"
NOTICES_CHANGED_TOPIC = "extended_dashboards:notices_changed"


@dataclass(frozen=True)
class Settings:
    jarvis_url: str = ""
    jarvis_tokens: str = field(default="", repr=False)
    vikunja_url: str = ""
    vikunja_token: str = field(default="", repr=False)
    notify_token: str = field(default="", repr=False)


class DashboardsService:
    def __init__(self) -> None:
        self.ctx: Any = None
        self.is_ready = False  # tables exist
        self.settings = Settings()
        self.jarvis = JarvisConfig.from_settings("", "")
        self.migration: dict[str, Any] | None = None  # marker of the takeover from the predecessor plugin
        # The dashboard host (``bind_host``): receives timers and notices for its
        # streams and knows the rooms of every dashboard in the catalog.
        self.host: Any = None

    # ── Wiring ───────────────────────────────────────────────────────────────

    def set_context(self, ctx: Any) -> None:
        self.ctx = ctx

    def bind_host(self, host: Any) -> None:
        """Connect the dashboard host (once, when the router is built)."""
        self.host = host

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self.ctx is not None:
            self.ctx.emit(topic, payload, cluster=True)

    async def init_db(self, reason: str = "") -> None:
        """Create the tables (and take over the predecessor plugin's rows once)."""
        from ..model import database

        try:
            await asyncio.to_thread(database.ensure_tables)
            self.is_ready = True
            self.migration = await asyncio.to_thread(self._read_migration)
            log.info(f"Extended Dashboards: database ready ({reason})")
        except Exception as exc:
            self.is_ready = False
            log.error(f"Extended Dashboards: database bootstrap failed — {exc}")

    @staticmethod
    def _read_migration() -> dict[str, Any] | None:
        raw = repository.get_meta(MIGRATION_MARKER)
        try:
            value = json.loads(raw) if raw else None
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    # ── Settings ─────────────────────────────────────────────────────────────

    def _read_settings(self) -> Settings:
        """Blocking (Vault) — call through ``asyncio.to_thread``."""
        ctx = self.ctx
        if ctx is None:
            return self.settings
        values = ctx.get_all_settings() or {}
        return Settings(
            jarvis_url=str(values.get("jarvis_url") or "").strip(),
            jarvis_tokens=str(values.get("jarvis_tokens") or "").strip(),
            vikunja_url=str(values.get("vikunja_url") or "").strip().rstrip("/"),
            vikunja_token=str(values.get("vikunja_token") or "").strip(),
            notify_token=str(values.get("notify_token") or "").strip(),
        )

    async def apply_settings(self) -> None:
        """Re-read the settings."""
        try:
            new = await asyncio.to_thread(self._read_settings)
        except Exception as exc:
            log.warning(f"Extended Dashboards: settings not readable — {exc}")
            return
        if new == self.settings:
            return
        self.settings = new
        self.jarvis = JarvisConfig.from_settings(new.jarvis_url, new.jarvis_tokens)
        if self.jarvis.error:
            log.warning(f"Extended Dashboards: Jarvis settings ignored — {self.jarvis.error}")

    # ── Rooms ────────────────────────────────────────────────────────────────

    def _knows_room(self, room: str) -> bool:
        """Is ``room`` the id of a ``room`` card in any dashboard of the catalog?"""
        return self.host is not None and self.host.has_room_card(room)

    # ── Notices (chips sent by automations or services) ─────────────────────

    async def notices(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(repository.list_notices)

    async def notices_body(self) -> dict[str, Any]:
        """Body of ``GET /notices`` and of the ``notices`` stream event."""
        return {"notices": await self.notices()}

    async def put_notice(self, **fields: Any) -> dict[str, Any]:
        room = fields.get("room")
        if room is not None and not self._knows_room(room):
            raise repository.Invalid(f"room '{room}' is not a room card of any dashboard")
        notice = await asyncio.to_thread(lambda: repository.put_notice(**fields))
        await self._notices_changed()
        return notice

    async def delete_notice(self, *, notice_id: int | None = None, key: str | None = None) -> None:
        await asyncio.to_thread(lambda: repository.delete_notice(notice_id=notice_id, key=key))
        await self._notices_changed()

    async def _notices_changed(self) -> None:
        if self.ctx is not None:
            # Our own emit comes back through the bus handler, which broadcasts.
            self._emit(NOTICES_CHANGED_TOPIC, {})
        else:
            await self.broadcast_notices()

    async def broadcast_notices(self) -> None:
        """Send the current notices to this instance's streams that show them."""
        if self.host is None or not self.host.wants_feed("notices"):
            return
        try:
            body = await self.notices_body()
        except Exception as exc:
            log.warning(f"Extended Dashboards: notices not readable — {exc}")
            return
        self.host.publish_feed("notices", body)

    # ── Timers ───────────────────────────────────────────────────────────────

    async def timers(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(repository.list_timers)

    async def timers_body(self) -> dict[str, Any]:
        """Body of ``GET /timers`` and of the ``timers`` stream event."""
        return {"now": int(time.time()), "timers": await self.timers()}

    async def start_timer(
        self,
        *,
        label: str,
        seconds: int,
        client_id: str | None,
        room: str | None,
        username: str,
        source: str = "tablet",
    ) -> dict[str, Any]:
        if room is not None and not self._knows_room(room):
            raise repository.Invalid(f"room '{room}' is not a room card of any dashboard")
        timer = await asyncio.to_thread(
            repository.create_timer,
            label=label,
            seconds=seconds,
            client_id=client_id,
            room=room,
            created_by=username,
            source=source,
        )
        await self._timers_changed("created", timer["id"])
        return timer

    async def cancel_timer(self, timer_id: int) -> None:
        await asyncio.to_thread(repository.delete_timer, timer_id)
        await self._timers_changed("deleted", timer_id)

    async def _timers_changed(self, reason: str, timer_id: int) -> None:
        if self.ctx is not None:
            # Our own emit comes back through the bus handler, which broadcasts.
            self._emit(TIMERS_CHANGED_TOPIC, {"reason": reason, "id": timer_id})
        else:
            await self.broadcast_timers()

    async def broadcast_timers(self) -> None:
        """Send the current timer list to this instance's streams that show it."""
        if self.host is None or not self.host.wants_feed("timers"):
            return
        try:
            body = await self.timers_body()
        except Exception as exc:
            log.warning(f"Extended Dashboards: timers not readable — {exc}")
            return
        self.host.publish_feed("timers", body)

    # ── Status / health ──────────────────────────────────────────────────────

    def status_view(self) -> dict[str, Any]:
        return {
            "ready": self.is_ready,
            "migration": self.migration,
            "settings": {
                "vikunja_set": bool(self.settings.vikunja_url and self.settings.vikunja_token),
                "notify_token_set": bool(self.settings.notify_token),
            },
            "jarvis": self.jarvis.status(),
        }


dashboards_service = DashboardsService()
