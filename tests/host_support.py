"""Test doubles for the dashboard host (H2b): synthetic dashboards, three users,
a ctx on the in-memory bus, and a reader for the SSE generator."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from app.testing.bus import BusContext, MemoryBus
from tests.core_stub import FakeIdentity

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"


def perm(local: str) -> str:
    return f"plugin:{PLUGIN_ID}:{local}"


HOUSE = """\
id: house
title: Haus
icon: home
nav: true
defaults: {connector: demo}
features:
  away:
    steps:
      - {entity: switch.coffee, action: turn_off, name: Kaffee}
      - {entity: light.hall, action: turn_off}
  guests:
    wifi: image.guest_wifi
views:
  - id: main
    title: Main
    cards:
      - {type: light, entity: light.kitchen}
      - {type: light, entity: light.porch, readonly: true}
      - {type: light, entity: light.garage, confirm: true}
      - {type: sensor, entity: sensor.power}
      - type: vacuum
        vacuums:
          - {entity: vacuum.robo, actions: [start]}
  - id: admin
    title: Admin
    access: {view: dash.house.admin}
    cards:
      - {type: light, entity: light.server_room}
      - {type: sensor, entity: sensor.secret_temp}
"""

TECH = """\
id: tech
title: Technik
nav: true
access: {view: dash.tech.view}
defaults: {connector: demo}
views:
  - id: main
    title: Main
    cards:
      - {type: sensor, entity: sensor.cpu}
"""

MINE = """\
id: mine
title: Meins
defaults: {connector: demo}
connectors: {demo: {account: personal}}
views:
  - id: main
    title: Main
    cards:
      - {type: light, entity: light.desk}
"""

GHOST = """\
id: ghost
title: Geist
defaults: {connector: ha}
views:
  - id: main
    title: Main
    cards:
      - {type: light, entity: light.attic}
"""

USERS: dict[str, frozenset[str]] = {
    # One dashboard right, no write right: sees house/main and tech, switches nothing.
    "viewer": frozenset({perm("api:read"), perm("dash.tech.view")}),
    # Switches in house/main; does not see tech or house/admin.
    "controller": frozenset({perm("api:read"), perm("api:write")}),
    # Edits dashboards: sees everything, switches where api:write counts.
    "manager": frozenset({perm("api:read"), perm("api:write"), perm("config:manage")}),
    # No entry ticket at all.
    "stranger": frozenset(),
}
GROUPS: dict[str, frozenset[str]] = {"controller": frozenset({"family"})}


def identity(user: str) -> FakeIdentity:
    return FakeIdentity(user, USERS[user])


class HostCtx(BusContext):
    """A plugin ctx on the memory bus with settings, runtime permissions and nav
    entries. ``runtime_api=False`` / ``nav=False`` mimic an older core."""

    def __init__(self, bus: MemoryBus, settings: dict[str, Any] | None = None, *, runtime_api=True, nav=True):
        super().__init__(bus, "extended_dashboards")
        self.settings = dict(settings or {})
        self.registered: list[tuple[str, list[dict[str, Any]]]] = []
        self.nav_calls: list[list[dict[str, Any]]] = []
        self.events: list[tuple[str, Any, bool]] = []
        if runtime_api:
            self.register_permissions = self._register_permissions
            self.register_roles = self._register_roles
        if nav:
            self.register_nav_entries = self._register_nav

    def emit(self, topic, payload=None, *, cluster=False):
        self.events.append((topic, payload, cluster))
        super().emit(topic, payload, cluster=cluster)

    def get_all_settings(self):
        return dict(self.settings)

    def _register_permissions(self, permissions):
        self.registered.append(("permissions", list(permissions)))
        return len(permissions)

    def _register_roles(self, roles):
        self.registered.append(("roles", list(roles)))
        return len(roles)

    def _register_nav(self, entries):
        self.nav_calls.append(list(entries))
        return len(entries)

    def calls(self, kind: str) -> list[list[dict[str, Any]]]:
        return [payload for name, payload in self.registered if name == kind]


def checker_for(users: dict[str, frozenset[str]]):
    """The host's ``user_checker`` over a mutable map (tests change rights)."""

    def load(user: str):
        return lambda permission: permission in users.get(user, frozenset())

    return load


def groups_for(groups: dict[str, frozenset[str]]):
    async def load(user: str) -> frozenset[str]:
        return groups.get(user, frozenset())

    return load


async def settle_host(host, rounds: int = 3) -> None:
    """Let catalog rebuilds and the host's sync job finish."""
    for _ in range(rounds):
        await host.catalog.wait_idle()
        task = host._sync_task
        if task is not None and not task.done():
            await asyncio.shield(task)
        await asyncio.sleep(0)


class FakeRequest:
    def __init__(self) -> None:
        self.disconnected = False

    async def is_disconnected(self) -> bool:
        return self.disconnected


def parse_frame(frame: str) -> tuple[str, Any]:
    if frame.startswith("retry:"):
        return "retry", None
    event, data = frame.split("\n", 1)
    return event.removeprefix("event: "), json.loads(data.removeprefix("data: ").strip())


class Reader:
    """Reads frames from a stream's body iterator (on the test loop)."""

    def __init__(self, response) -> None:
        self.response = response
        self.body = response.body_iterator
        self.seen: list[tuple[str, Any]] = []

    async def next(self, timeout: float = 3.0) -> tuple[str, Any]:
        frame = parse_frame(await asyncio.wait_for(self.body.__anext__(), timeout))
        self.seen.append(frame)
        return frame

    async def until(self, event: str, timeout: float = 3.0) -> Any:
        while True:
            name, data = await self.next(timeout)
            if name == event:
                return data

    async def close(self) -> None:
        await self.body.aclose()
