"""The dashboard host's parts without HTTP: attribute filter, scopes, rate
limiter, settings, nav entries, registration of rights, an older core."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.logic import repository
from app.logic.access import decide
from app.logic.catalog import Catalog
from app.logic.connectors.accounts import resolve_account
from app.logic.connectors.protocol import Account
from app.logic.host import (
    DashboardHost,
    away_plan,
    connector_uses,
    filter_history,
    filter_state,
    nav_entries,
    parse_settings,
    view_entities,
)
from app.logic.host.ratelimit import RateLimiter
from app.logic.ingest import ingest
from app.logic.sources import SourcesService
from app.model.card_schema import CardRegistry
from app.model.dashboard import validate_dashboard_text
from app.model.ids import SLUG_RE
from app.model.sources import SourceConfigError, allows_group_mapping, normalize_config
from app.testing.bus import MemoryBus
from tests.host_support import HOUSE, TECH, USERS, HostCtx, checker_for, settle_host

REGISTRY = CardRegistry.builtin()
MANIFEST = SimpleNamespace(custom_permissions=[{"id": "config:manage"}], roles=[{"id": "admin"}])


def model(text: str):
    result = validate_dashboard_text(text, REGISTRY)
    assert result.model is not None, result.errors
    return result.model


def allows(user):
    return checker_for(USERS)(user)


# ── Attribute filter ─────────────────────────────────────────────────────────


def test_filter_keeps_base_and_granted_attributes_only():
    state = {
        "s": "on",
        "lc": 1,
        "lu": 2,
        "registry_id": "r1",
        "junk": "x",
        "a": {
            "friendly_name": "K",
            "unit_of_measurement": "W",
            "brightness": 9,
            "access_token": "t0k",
            "token": "t",
            "not_listed": 1,
            "entity_picture": "/local/k.png",
        },
    }
    out = filter_state(state, ("brightness", "access_token"))
    assert out == {
        "s": "on",
        "lc": 1,
        "lu": 2,
        "registry_id": "r1",
        "a": {"friendly_name": "K", "unit_of_measurement": "W", "brightness": 9, "entity_picture": "/local/k.png"},
    }
    assert filter_state(None) is None
    assert filter_state({"s": "x", "a": "nope"}) == {"s": "x", "a": {}}
    camera = filter_state({"s": "idle", "a": {"entity_picture": "/api/camera_proxy/camera.x?token=abc"}})
    assert camera["a"] == {}, "a tokenised picture URL never leaves the host"
    assert state["a"]["access_token"] == "t0k", "the input is not changed"


def test_history_items_are_states():
    items = [{"s": "1", "lc": 1, "a": {"access_token": "x", "icon": "mdi:x"}, "extra": 1}, "junk", {"s": "2"}]
    assert filter_history(items) == [{"s": "1", "lc": 1, "a": {"icon": "mdi:x"}}, {"s": "2"}]
    assert filter_history({"not": "a list"}) == []


# ── Scopes ───────────────────────────────────────────────────────────────────


def test_view_scope_and_whole_dashboard_scope():
    house = model(HOUSE)
    grant = decide(house, allows("manager"))
    main = connector_uses(grant, view_entities(house, grant, "main"))["demo"]
    admin = connector_uses(grant, view_entities(house, grant, "admin"))["demo"]
    assert "light.server_room" not in main.entities and "light.kitchen" in main.entities
    assert "light.kitchen" not in admin.entities and "light.server_room" in admin.entities
    assert {"switch.coffee", "light.hall", "image.guest_wifi"} <= main.entities & admin.entities
    assert set(main.control) <= main.entities and "light.server_room" not in main.control
    whole = connector_uses(grant)["demo"]
    assert whole.entities == main.entities | admin.entities
    viewer = decide(house, allows("viewer"))
    assert connector_uses(viewer)["demo"].control == {}, "no control right, no control rule"
    assert "light.server_room" not in connector_uses(viewer)["demo"].entities


def test_away_plan_takes_entities_and_actions_from_the_configuration():
    house = model(HOUSE)
    steps, uses = away_plan(house, decide(house, allows("controller")))
    assert [(s.entity, s.action, s.name) for s in steps] == [
        ("demo/switch.coffee", "turn_off", "Kaffee"),
        ("demo/light.hall", "turn_off", None),
    ]
    use = uses["demo"]
    assert use.entities == {"switch.coffee", "light.hall"}
    assert {e: r.actions for e, r in use.control.items()} == {
        "switch.coffee": frozenset({"turn_off"}),
        "light.hall": frozenset({"turn_off"}),
    }
    assert away_plan(model(TECH), decide(model(TECH), allows("viewer"))) == ([], {})


# ── Small parts ──────────────────────────────────────────────────────────────


def test_rate_limiter():
    now = [0.0]
    limiter = RateLimiter(per_minute=60, burst=2, clock=lambda: now[0])
    assert [limiter.allow("a") for _ in range(3)] == [True, True, False]
    assert limiter.allow("b") is True
    now[0] += 1.0
    assert limiter.allow("a") is True and limiter.allow("a") is False


def test_settings_are_bounded():
    assert parse_settings({}) == parse_settings({"demo_connector": "false"})
    parsed = parse_settings({"demo_connector": "true", "max_streams_per_user": "0", "actions_per_minute": "x"})
    assert parsed.demo_connector is True and parsed.max_streams_per_user == 1 and parsed.actions_per_minute == 60


def test_nav_entries_only_for_dashboards_everyone_may_open():
    open_view = HOUSE  # nav: true, no access.view on the dashboard
    hidden_views = (
        HOUSE.replace("id: house", "id: shy")
        .replace(
            "  - id: main\n    title: Main\n", "  - id: main\n    title: Main\n    access: {view: dash.shy.view}\n"
        )
        .replace("    access: {view: dash.house.admin}\n", "    access: {view: dash.shy.view}\n")
    )
    snapshot = SimpleNamespace(
        dashboards=[
            SimpleNamespace(model=model(t))
            for t in (
                open_view,
                TECH,
                hidden_views,
                HOUSE.replace("nav: true", "nav: false").replace("id: house", "id: plain"),
            )
        ]
    )
    assert nav_entries(snapshot) == [
        {
            "id": "house",
            "label": "Haus",
            "url": "/apps/lyndrix-plugin-extended_dashboards/dashboards?dashboard=house",
            "icon": "home",
            "open_mode": "route",
            "group": "Dashboards",
        }
    ]


def test_overview_entry_only_while_no_dashboard_has_one():
    overview = {
        "id": "plugin.overview",
        "label": "Dashboards",
        "url": "/apps/lyndrix-plugin-extended_dashboards/dashboards",
        "icon": "dashboard",
        "open_mode": "route",
        "group": "Dashboards",
    }
    hidden = HOUSE.replace("nav: true", "nav: false").replace("id: house", "id: plain")

    def entries(*texts):
        return nav_entries(SimpleNamespace(dashboards=[SimpleNamespace(model=model(t)) for t in texts]))

    assert entries() == [overview], "no dashboard yet: the page must stay reachable"
    assert entries(TECH, hidden) == [overview], "restricted or nav: false only: reachable through the overview"
    assert [e["id"] for e in entries(TECH, hidden, HOUSE)] == ["house"], "never next to a dashboard's entry"
    assert not SLUG_RE.match(overview["id"]), "no dashboard can take the overview's id"


def test_resolve_without_personal_accounts():
    accounts = (
        Account("p-1", "Mine", "personal", "system", frozenset(), False),
        Account("home", "Home", "shared", None, frozenset(), True),
    )
    assert resolve_account("demo", accounts, "system", ()).account_id == "p-1"
    assert resolve_account("demo", accounts, "system", (), personal_allowed=False).account_id == "home"
    blocked = resolve_account("demo", accounts, "system", (), personal_required=True, personal_allowed=False)
    assert blocked.access == "personal_required"


def test_group_mapping_flag_in_source_config():
    assert normalize_config("path", {"path": "/srv/x"}) == {"path": "/srv/x"}
    assert normalize_config("path", {"path": "/srv/x", "allow_group_mapping": True})["allow_group_mapping"] is True
    assert "allow_group_mapping" not in normalize_config("path", {"path": "/srv/x", "allow_group_mapping": False})
    with pytest.raises(SourceConfigError):
        normalize_config("path", {"path": "/srv/x", "allow_group_mapping": "yes"})
    with pytest.raises(SourceConfigError):
        normalize_config("db", {"allow_group_mapping": True})
    git = normalize_config("git", {"url": "https://git.example.invalid/x.git", "allow_group_mapping": True})
    assert allows_group_mapping("git", git) and not allows_group_mapping("git", {**git, "allow_group_mapping": 1})
    assert allows_group_mapping("db", {}) and not allows_group_mapping("ftp", {"allow_group_mapping": True})


# ── Registration ─────────────────────────────────────────────────────────────

ACCESS_WITH_GROUPS = (
    "permissions:\n  - {id: dash.tech.view, label: Technik}\n"
    "roles:\n  - id: tech\n    label: Technik\n    permissions: [dash.tech.view]\n    auto_map_groups: [Admins]\n"
)


def make_host(ctx):
    sources = SourcesService(Catalog(REGISTRY))
    sources.set_context(ctx)
    host = DashboardHost(sources.catalog, manifest=MANIFEST, recheck_seconds=3600)
    host.set_context(ctx)
    return sources, host


def run(coro):
    return asyncio.run(coro)


def test_one_registration_per_change_and_none_when_unchanged(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    repository.upsert_document(
        "local", "tech.yaml", kind="dashboard", content=TECH, updated_by="t", dashboard_id="tech"
    )

    async def scenario():
        ctx = HostCtx(MemoryBus())
        sources, host = make_host(ctx)
        await sources.start("test")
        await host.start()
        await settle_host(host)
        first = len(ctx.calls("permissions"))
        await sources.catalog.rebuild()  # same documents
        await settle_host(host)
        unchanged = len(ctx.calls("permissions"))
        repository.upsert_document(
            "local", "house.yaml", kind="dashboard", content=HOUSE, updated_by="t", dashboard_id="house"
        )
        await sources.catalog.rebuild()
        await settle_host(host)
        changed = len(ctx.calls("permissions"))
        await host.stop()
        return ctx, host, first, unchanged, changed

    ctx, host, first, unchanged, changed = run(scenario())
    assert (first, unchanged, changed) == (1, 1, 2)
    assert {p["id"] for p in ctx.calls("permissions")[-1]} == {"dash.tech.view", "dash.house.admin"}
    assert host.registration.status == "registered"
    assert [[e["id"] for e in call] for call in ctx.nav_calls] == [
        ["plugin.overview"],  # tech has access.view: no entry of its own, so the overview stands in
        ["house"],
    ]


def test_group_mapping_needs_the_flag_for_path_sources(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    root = tmp_path / "roots"
    root.mkdir()
    repository.create_source("team", "path", {"path": str(root)})
    ingest("team", {"access.yaml": ACCESS_WITH_GROUPS, "tech.yaml": TECH}, registry=REGISTRY, updated_by="t")

    async def scenario():
        ctx = HostCtx(MemoryBus(), {"path_roots": str(tmp_path)})
        sources, host = make_host(ctx)
        await sources.start("test")
        await host.start()
        await settle_host(host)
        without = ctx.calls("roles")[-1]
        problems = [p.code for p in host.plan.problems]
        await sources.update_source("team", {"path": str(root), "allow_group_mapping": True})
        await settle_host(host)
        with_flag = ctx.calls("roles")[-1]
        await host.stop()
        return without, problems, with_flag

    without, problems, with_flag = run(scenario())
    assert without == [
        {"id": "tech", "label": "Technik", "description": "", "permissions": ["dash.tech.view"], "auto_map_groups": []}
    ]
    assert "group_mapping_not_allowed" in problems
    assert with_flag[0]["auto_map_groups"] == ["Admins"]


def test_an_older_core_is_reported_not_crashed(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    repository.upsert_document(
        "local", "house.yaml", kind="dashboard", content=HOUSE, updated_by="t", dashboard_id="house"
    )

    async def scenario():
        ctx = HostCtx(MemoryBus(), runtime_api=False, nav=False)
        sources, host = make_host(ctx)
        await sources.start("test")
        await host.start()
        await settle_host(host)
        view = host.status_view(manage=True)["dashboards_host"]
        await host.stop()
        return view

    view = run(scenario())
    assert view["registration"]["status"] == "unsupported" and view["registration"]["supported"] is False
    assert view["nav_entries"] is None and view["running"] is True


def test_demo_connector_follows_the_setting(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))

    async def scenario():
        bus = MemoryBus()
        ctx = HostCtx(bus, {"demo_connector": "false"})
        _sources, host = make_host(ctx)
        await host.start()
        off = host.runtime.registry.names()
        ctx.settings["demo_connector"] = "true"
        await host.apply_settings()
        on = host.runtime.registry.names()
        ctx.settings["demo_connector"] = "false"
        await host.apply_settings()
        again = host.runtime.registry.names()
        status, _details = host.health()
        await host.stop()
        return off, on, again, status, bus.errors

    off, on, again, status, errors = run(scenario())
    assert (off, on, again) == ([], ["demo"], [])
    assert status == "ok" and errors == []


# ── A ticket user's rights, as the core resolves them ──


def test_user_checker_prefers_the_core_helper(monkeypatch):
    import core.api as core_api

    from app.logic.host.host import load_user_checker

    asked = []

    def factory(username):
        asked.append(username)
        return lambda permission: permission == "plugin:x:one"

    monkeypatch.setattr(core_api, "user_permission_checker", factory, raising=False)
    checker = load_user_checker("ada")
    assert asked == ["ada"]
    assert checker("plugin:x:one") is True
    assert checker("plugin:x:two") is False


def test_user_checker_on_an_older_core_uses_the_effective_permissions(monkeypatch):
    import core.api as core_api

    from app.logic.host.host import load_user_checker

    class OldIdentity:
        def __init__(self, method, username, permissions=None):
            self.username = username
            self.permissions = permissions

        def effective_permissions(self):
            return self.permissions if self.permissions is not None else frozenset({"plugin:x:one"})

        def allows(self, permission):
            return permission in self.effective_permissions()

    monkeypatch.delattr(core_api, "user_permission_checker", raising=False)
    monkeypatch.setattr(core_api, "ApiIdentity", OldIdentity)
    checker = load_user_checker("ada")
    assert checker("plugin:x:one") is True
    assert checker("plugin:x:two") is False


def test_user_checker_fails_closed(monkeypatch):
    import core.api as core_api

    from app.logic.host.host import load_user_checker

    def broken(_username):
        raise RuntimeError("database gone")

    monkeypatch.setattr(core_api, "user_permission_checker", broken, raising=False)
    assert load_user_checker("ada")("plugin:x:one") is False


def test_the_demo_connector_listens_again_after_the_plugin_is_reloaded(db, tmp_path, monkeypatch):
    """Disable and enable: the core drops the old ctx's subscriptions, so the
    host must build a new demo connector on the new ctx, not restart the old one."""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))

    async def scenario():
        bus = MemoryBus()
        old = HostCtx(bus, {"demo_connector": "true"})
        sources, host = make_host(old)
        await sources.start("test")
        await host.start()
        await settle_host(host)
        await host.stop()
        old.close()  # what the core does on unload

        new = HostCtx(bus, {"demo_connector": "true"})
        host.set_context(new)
        await host.start()
        await settle_host(host)
        new.events.clear()
        bus.emit("dash:want", {"connector": "demo", "account": "default", "entities": ["light.example_test"]})
        for _ in range(5):
            await asyncio.sleep(0)
        phases = [p.get("phase") for topic, p, _c in new.events if topic == "dash:status"]
        await host.stop()
        return phases

    assert "connected" in run(scenario())
