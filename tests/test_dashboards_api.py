"""The dashboard host over HTTP (H2b): guards, the 401/403/404 matrix, ETags,
body caps, rate limits, actions, queries, away, connectors, cards, access."""

from __future__ import annotations

import asyncio
import contextlib
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.router as router_module
import app.api.sources as sources_module
from app.api.dashboards import MAX_ACTION_BODY, TICKET_ROUTES
from app.api.router import TOKEN_ROUTES, build_plugin_router
from app.logic import repository
from app.logic.catalog import Catalog
from app.logic.connectors.demo import DemoConnector
from app.logic.host import DashboardHost
from app.logic.service import DashboardsService
from app.logic.sources import GIT_FAILED_MESSAGE, SourceError, SourcesService
from app.model.card_schema import CardRegistry
from tests.conftest import HAVE_CORE, FakeCtx
from tests.host_support import (
    GHOST,
    GROUPS,
    HOUSE,
    MINE,
    TECH,
    USERS,
    FakeRequest,
    HostCtx,
    Reader,
    checker_for,
    groups_for,
    identity,
    perm,
    settle_host,
)

pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")

REGISTRY = CardRegistry.builtin()
MANIFEST = SimpleNamespace(
    custom_permissions=[{"id": "config:manage"}], roles=[{"id": "admin"}, {"id": "tablet"}, {"id": "viewer"}]
)


def store(name: str, text: str) -> None:
    repository.upsert_document(
        "local", f"{name}.yaml", kind="dashboard", content=text, updated_by="t", dashboard_id=name
    )


class Api:
    def login(self, user: str | None):
        self.app.state.identity = identity(user) if user else None
        return self.client

    def run(self, fn, *args):
        return self.client.portal.call(fn, *args)


@pytest.fixture()
def api(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    for name, text in (("house", HOUSE), ("tech", TECH), ("mine", MINE), ("ghost", GHOST)):
        store(name, text)
    from app.testing.bus import MemoryBus

    bus = MemoryBus()
    ctx = HostCtx(bus, {"demo_connector": "true"})
    sources = SourcesService(Catalog(REGISTRY))
    sources.set_context(ctx)
    monkeypatch.setattr(router_module, "sources_service", sources)
    monkeypatch.setattr(sources_module, "sources_service", sources)
    host = DashboardHost(sources.catalog, manifest=MANIFEST, recheck_seconds=3600)
    host.set_context(ctx)
    users = {user: set(perms) for user, perms in USERS.items()}
    host.user_checker = checker_for(users)
    host.group_loader = groups_for(GROUPS)
    service = DashboardsService()
    service.set_context(FakeCtx())
    app = FastAPI()
    app.include_router(build_plugin_router(service, host))
    a = Api()
    a.app, a.host, a.bus, a.ctx, a.sources, a.users = app, host, bus, ctx, sources, users
    with TestClient(app) as client:
        a.client = client
        client.portal.call(sources.start, "test")
        client.portal.call(host.start)
        client.portal.call(settle_host, host)
        yield a
        client.portal.call(host.stop)
    assert bus.errors == []


def error_of(response):
    body = response.json() if hasattr(response, "json") else json.loads(response.body)
    assert set(body) == {"error"} and {"code", "message"} <= set(body["error"])
    return body["error"]


def stream_route(api):
    return next(r for r in api.app.routes if getattr(r, "path", "") == "/dashboards/{dashboard_id}/stream")


def ticket(api, user, dashboard="house", view=None):
    params = {"view": view} if view else {}
    response = api.login(user).post(f"/dashboards/{dashboard}/stream/ticket", params=params)
    assert response.status_code == 200, response.text
    return response.json()["ticket"]


async def connect(api, ticket_value, dashboard="house", request=None):
    response = await stream_route(api).endpoint(
        dashboard_id=dashboard, request=request or FakeRequest(), ticket=ticket_value, view=None
    )
    reader = Reader(response)
    assert await reader.next() == ("retry", None)
    return reader


# ── Guards ───────────────────────────────────────────────────────────────────


def test_every_new_route_declares_a_permission_except_the_ticket_stream(api):
    unguarded = []
    for route in api.app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None or route.path in TICKET_ROUTES | TOKEN_ROUTES:
            continue
        if not [d.call for d in dependant.dependencies if hasattr(d.call, "__lyndrix_permission__")]:
            unguarded.append(route.path)
    assert unguarded == []
    paths = {r.path for r in api.app.routes}
    assert TICKET_ROUTES <= paths and "/dashboards/{dashboard_id}/action" in paths
    assert "/dashboards/{dashboard_id}/cards/{card_id}/data" in paths


NEW_ROUTES = [
    ("get", "/dashboards"),
    ("get", "/dashboards/house"),
    ("post", "/dashboards/house/stream/ticket"),
    ("post", "/dashboards/house/action"),
    ("post", "/dashboards/house/query"),
    ("post", "/dashboards/house/away"),
    ("get", "/dashboards/house/cards/anything/data"),
    ("get", "/connectors"),
    ("get", "/cards"),
    ("get", "/access"),
    ("put", "/access"),
]


@pytest.mark.parametrize(("method", "path"), NEW_ROUTES)
def test_anonymous_401_and_no_entry_ticket_403(api, method, path):
    assert getattr(api.login(None), method)(path).status_code == 401
    assert getattr(api.login("stranger"), method)(path).status_code == 403


def test_access_routes_need_manage(api):
    for user in ("viewer", "controller"):
        client = api.login(user)
        assert client.get("/access").status_code == 403
        assert client.put("/access", json={"text": "permissions: []\n"}).status_code == 403


# ── Listing and documents ────────────────────────────────────────────────────


def test_list_per_user(api):
    def ids(user):
        return {d["id"]: d for d in api.login(user).get("/dashboards").json()["dashboards"]}

    viewer, controller, manager = ids("viewer"), ids("controller"), ids("manager")
    assert set(viewer) == {"house", "tech", "mine", "ghost"}
    assert set(controller) == {"house", "mine", "ghost"}
    assert set(manager) == {"house", "tech", "mine", "ghost"}
    assert [v["id"] for v in viewer["house"]["views"]] == ["main"]
    assert [v["id"] for v in manager["house"]["views"]] == ["main", "admin"]
    assert viewer["house"]["can_control"] is False and controller["house"]["can_control"] is True
    assert viewer["house"]["url"] == "/apps/lyndrix-plugin-extended_dashboards/dashboards?dashboard=house"


def test_unknown_and_invisible_look_the_same(api):
    client = api.login("controller")
    hidden, unknown = client.get("/dashboards/tech"), client.get("/dashboards/nope")
    assert hidden.status_code == unknown.status_code == 404
    assert (
        hidden.json() == unknown.json() == {"error": {"code": "dashboard_not_found", "message": "dashboard not found"}}
    )
    for path in ("/stream/ticket", "/action", "/query", "/away"):
        a = client.post(f"/dashboards/tech{path}", json={"entity": "demo/sensor.cpu", "action": "x"})
        b = client.post(f"/dashboards/nope{path}", json={"entity": "demo/sensor.cpu", "action": "x"})
        assert (a.status_code, a.json()) == (b.status_code, b.json()), path


def test_document_per_user_with_etag(api):
    client = api.login("viewer")
    response = client.get("/dashboards/house")
    assert response.status_code == 200
    body = response.json()
    assert [v["id"] for v in body["dashboard"]["views"]] == ["main"]
    assert body["views"] == ["main"] and body["can_control"] == {"main": False}
    assert body["feature_control"] is False and body["manage"] is False
    assert body["card_types"] == ["light", "sensor", "vacuum"]
    assert body["connectors"] == [{"connector": "demo", "access": "ok", "phase": "idle", "account_kind": "shared"}]
    text = response.text
    assert "server_room" not in text and "secret_temp" not in text and "dash.house.admin" not in text
    tag = response.headers["etag"]
    assert tag.startswith(f'"{body["etag"]}-')
    again = client.get("/dashboards/house", headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.headers["etag"] == tag
    assert client.get("/dashboards/house", headers={"If-None-Match": '"other"'}).status_code == 200
    manager = api.login("manager").get("/dashboards/house")
    assert manager.headers["etag"] != tag and manager.json()["views"] == ["main", "admin"]
    assert manager.json()["manage"] is True and manager.json()["can_control"] == {"main": True, "admin": True}


def test_cards_and_connectors(api):
    client = api.login("viewer")
    cards = client.get("/cards").json()
    light = next(c for c in cards["cards"] if c["type"] == "light")
    assert "brightness" in light["attributes"] and light["schema"]["required"] == ["entity"]
    assert {f["type"] for f in cards["features"]} >= {"away", "guests"}
    connectors = client.get("/connectors").json()["connectors"]
    demo = next(c for c in connectors if c["connector"] == "demo")
    # The implicit account of a connector without account_schema: label and scope only, never an id.
    assert demo["account"] == {"label": "default", "scope": "shared"} and demo["access"]["access"] == "ok"
    assert "accounts" not in demo and "id" not in demo["account"]
    assert demo["accounts_api"] is None, "the built-in demo is no connector plugin"


def test_connectors_name_the_account_routes_and_whether_the_caller_may_manage(api, monkeypatch):
    plugin = "lyndrix.connector.demo"
    _replace_demo(
        api, accounts=[{"id": "shared-1", "label": "House", "scope": "shared", "groups": [], "default": True}]
    )
    monkeypatch.setattr(api.host.runtime, "_plugin_lookup", {"demo": plugin}.get)
    keeper = frozenset({perm("api:read"), f"plugin:{plugin}:accounts.manage"})
    monkeypatch.setitem(USERS, "keeper", keeper)

    def entry(user):
        connectors = api.login(user).get("/connectors").json()["connectors"]
        return next(c for c in connectors if c["connector"] == "demo")

    expected = {
        "plugin": plugin,
        "base": f"/api/plugins/{plugin}",
        "permission": f"plugin:{plugin}:accounts.manage",
    }
    assert entry("keeper")["accounts_api"] == {**expected, "manage": True}
    # Managing dashboards is not managing a connector's accounts: the permission is the connector's own.
    assert entry("manager")["accounts_api"] == {**expected, "manage": False}
    assert "shared-1" not in json.dumps(entry("keeper")), "still no account id in this answer"


# ── Actions ──────────────────────────────────────────────────────────────────


def act(api, user, entity, action, dashboard="house", **extra):
    body = {"entity": entity, "action": action, **extra}
    return api.login(user).post(f"/dashboards/{dashboard}/action", json=body)


def test_action_happy_path_without_any_stream(api):
    # No stream anywhere: the action is demand of its own (CONTRACTS §3).
    assert act(api, "controller", "demo/light.kitchen", "turn_on", data={"brightness_pct": 40}).json() == {"ok": True}
    calls = api.bus.topics("dash:call")
    assert calls[-1]["entity_id"] == "light.kitchen" and calls[-1]["user"] == "controller"
    assert calls[-1]["data"] == {"brightness_pct": 40} and calls[-1]["account"] == "default"


@pytest.mark.parametrize(
    ("user", "entity", "action", "extra", "status", "code"),
    [
        # access library
        ("viewer", "demo/light.kitchen", "turn_on", {}, 403, "control_forbidden"),
        ("controller", "demo/sensor.power", "turn_on", {}, 403, "not_controllable"),
        ("controller", "demo/light.hall", "turn_off", {}, 403, "not_controllable"),  # feature entity
        ("controller", "demo/light.porch", "turn_on", {}, 403, "readonly"),
        ("controller", "demo/vacuum.robo", "pause", {}, 403, "action_not_allowed"),
        ("controller", "demo/light.server_room", "turn_on", {}, 404, "entity_not_found"),  # hidden view
        ("controller", "demo/light.nowhere", "turn_on", {}, 404, "entity_not_found"),
        ("controller", "light.kitchen", "turn_on", {}, 404, "entity_not_found"),  # unqualified
        # connector runtime
        ("controller", "demo/light.garage", "turn_on", {}, 409, "confirmation_required"),
        ("controller", "demo/light.kitchen", "explode", {}, 403, "action_not_declared"),
        ("controller", "demo/light.kitchen", "turn_on", {"data": {"brightness_pct": 500}}, 422, "bad_parameter"),
        ("controller", "demo/light.kitchen", "turn_on", {"data": {"nope": 1}}, 422, "bad_parameter"),
    ],
)
def test_action_rejections(api, user, entity, action, extra, status, code):
    response = act(api, user, entity, action, **extra)
    assert (response.status_code, error_of(response)["code"]) == (status, code)


def test_action_other_runtime_codes(api):
    # The dashboard demands a personal account; the demo has none.
    response = act(api, "controller", "demo/light.desk", "turn_on", dashboard="mine")
    assert (response.status_code, error_of(response)["code"]) == (403, "no_access")
    response = act(api, "controller", "ha/light.attic", "turn_on", dashboard="ghost")
    assert (response.status_code, error_of(response)["code"]) == (503, "connector_unavailable")
    ok = act(api, "controller", "demo/light.garage", "turn_on", confirmed=True)
    assert ok.status_code == 200
    # No stream wants the admin view's entity: it is switched all the same (a
    # call is demand); config:manage never switches, api:write does.
    assert act(api, "manager", "demo/light.server_room", "turn_on").status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"entity": "demo/light.kitchen"},
        {"entity": 5, "action": "turn_on"},
        {"entity": "demo/light.kitchen", "action": ""},
        {"entity": "demo/light.kitchen", "action": "turn_on", "data": [1]},
        {"entity": "demo/light.kitchen", "action": "turn_on", "confirmed": "yes"},
        {"entity": "demo/light.kitchen", "action": "turn_on", "extra": 1},
        {"entity": "x" * 400, "action": "turn_on"},
    ],
)
def test_action_bad_bodies_are_400(api, body):
    response = api.login("controller").post("/dashboards/house/action", json=body)
    assert (response.status_code, error_of(response)["code"]) == (400, "invalid_body")


def test_body_caps_and_garbage(api):
    client = api.login("controller")
    big = client.post(
        "/dashboards/house/action",
        content=b'{"entity": "' + b"x" * MAX_ACTION_BODY + b'"}',
        headers={"content-type": "application/json"},
    )
    assert (big.status_code, error_of(big)["code"]) == (413, "too_large")
    garbage = client.post("/dashboards/house/action", content=b"{nope", headers={"content-type": "application/json"})
    assert (garbage.status_code, error_of(garbage)["code"]) == (400, "invalid_body")
    listed = client.post("/dashboards/house/query", json=[1, 2])
    assert (listed.status_code, error_of(listed)["code"]) == (400, "invalid_body")


def test_rate_limit_per_user(api):
    api.host.limiter.configure(per_minute=1, burst=2)
    codes = [act(api, "controller", "demo/sensor.power", "x").status_code for _ in range(3)]
    assert codes == [403, 403, 429]
    assert error_of(act(api, "controller", "demo/sensor.power", "x"))["code"] == "rate_limited"
    assert act(api, "viewer", "demo/sensor.power", "x").status_code == 403, "another user has its own bucket"


# ── Queries ──────────────────────────────────────────────────────────────────


def query(api, user, kind, params, dashboard="house", **extra):
    return api.login(user).post(f"/dashboards/{dashboard}/query", json={"kind": kind, "params": params, **extra})


def test_queries(api):
    history = query(api, "viewer", "history", {"entity_id": "demo/sensor.power", "from": 0, "to": 3600})
    assert history.status_code == 200 and len(history.json()["result"]) == 4
    assert set(history.json()["result"][0]) <= {"s", "lc", "lu", "a", "registry_id"}
    plain = query(api, "viewer", "history", {"entity_id": "sensor.power", "from": 0, "to": 3600})
    assert plain.status_code == 200, "a plain id takes the dashboard's default connector"
    image = query(api, "viewer", "image", {"entity_id": "demo/image.guest_wifi"})
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert image.headers["x-content-type-options"] == "nosniff" and image.content.startswith(b"\x89PNG")
    assert "sandbox" in image.headers["content-security-policy"]


@pytest.mark.parametrize(
    ("user", "kind", "params", "extra", "status", "code"),
    [
        ("viewer", "history", {"entity_id": "demo/light.server_room", "from": 0, "to": 1}, {}, 404, "entity_not_found"),
        ("viewer", "registries", {}, {"connector": "demo"}, 403, "manage_required"),
        ("controller", "registries", {}, {}, 403, "manage_required"),
        ("viewer", "shell", {}, {}, 422, "bad_query"),
        ("viewer", "history", {"entity_id": "demo/sensor.power", "from": 0, "to": 10**9}, {}, 422, "bad_parameter"),
        ("viewer", "image", {"entity_id": "demo/sensor.power"}, {}, 422, "bad_parameter"),
        ("viewer", "history", {"entity_id": "demo/sensor.power"}, {}, 422, "bad_parameter"),
        ("viewer", "history", {}, {}, 422, "bad_parameter"),
        (
            "viewer",
            "history",
            {"entity_id": "sensor.power", "from": 0, "to": 1},
            {"connector": "ha"},
            404,
            "entity_not_found",
        ),
        ("viewer", "history", "x", {}, 400, "invalid_body"),
        ("viewer", "history", {}, {"connector": "Bad Name"}, 400, "invalid_body"),
    ],
)
def test_query_rejections(api, user, kind, params, extra, status, code):
    response = query(api, user, kind, params, **extra)
    assert (response.status_code, error_of(response)["code"]) == (status, code), response.text


def test_registries_only_for_editors(api):
    response = query(api, "manager", "registries", {})
    assert response.status_code == 200 and response.json()["result"]["areas"]


def test_query_history_is_filtered(api, monkeypatch):
    leaky = [{"s": "1", "lc": 1, "a": {"access_token": "t0k", "friendly_name": "Power", "x": 1}, "secret": "y"}]

    async def fake_query(scope, connector, kind, params):
        return leaky

    monkeypatch.setattr(api.host.runtime, "query", fake_query)
    result = query(api, "viewer", "history", {"entity_id": "demo/sensor.power", "from": 0, "to": 5}).json()
    assert result["result"] == [{"s": "1", "lc": 1, "a": {"friendly_name": "Power"}}]


# ── Away ─────────────────────────────────────────────────────────────────────


def test_away_runs_only_the_configured_steps(api):
    assert error_of(api.login("viewer").post("/dashboards/house/away"))["code"] == "feature_control_forbidden"
    assert error_of(api.login("controller").post("/dashboards/house/away", json={"entity": "x"}))["code"] == (
        "invalid_body"
    )
    assert error_of(api.login("controller").post("/dashboards/tech/away"))["code"] == "dashboard_not_found"
    before = len(api.bus.topics("dash:call"))
    response = api.login("controller").post("/dashboards/house/away")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert [(s["entity"], s["action"], s["ok"]) for s in body["steps"]] == [
        ("demo/switch.coffee", "turn_off", True),
        ("demo/light.hall", "turn_off", True),
    ]
    assert body["steps"][0]["name"] == "Kaffee"
    calls = api.bus.topics("dash:call")[before:]
    assert [(c["entity_id"], c["action"], c["data"]) for c in calls] == [
        ("switch.coffee", "turn_off", {}),
        ("light.hall", "turn_off", {}),
    ]


def test_away_without_the_feature_is_404(api):
    response = api.login("controller").post("/dashboards/ghost/away")
    assert (response.status_code, error_of(response)["code"]) == (404, "feature_not_configured")


# ── Away: window check (H2e) ─────────────────────────────────────────────────

WINDOW, DOOR = "binary_sensor.window_example", "binary_sensor.door_example"
OPENINGS = f"""\
  safety:
    openings:
      - {{entity: {WINDOW}, name: Fenster Test}}
      - {{entity: {DOOR}}}
"""


def with_openings(api, *, check=None, openings=OPENINGS, top=""):
    text = HOUSE.replace("features:\n", top + "features:\n" + openings, 1)
    if check is not None:
        text = text.replace("  away:\n", f"  away:\n    check_openings: {str(check).lower()}\n", 1)
    store("house", text)

    async def rebuild():
        api.sources.catalog.request_rebuild()
        await settle_host(api.host)

    api.run(rebuild)


def states_queries(api):
    return [q for q in api.bus.topics("dash:query") if q["kind"] == "states"]


def away(api, user="controller", **body):
    return api.login(user).post("/dashboards/house/away", json=body or None)


def test_away_all_closed_runs_without_any_stream(api):
    with_openings(api)
    api.host.demo.override_states({WINDOW: "off", DOOR: "off"})
    assert len(api.host.runtime._sessions) == 0
    response = away(api)
    assert response.status_code == 200, response.text
    assert response.json()["openings"] == [] and response.json()["ok"] is True
    asked = states_queries(api)
    assert len(asked) == 1, "one states query per connector/account"
    assert asked[0]["params"] == {"entity_ids": [WINDOW, DOOR]} and asked[0]["user"] == "controller"
    assert len(api.bus.topics("dash:call")) == 2
    assert all(not want["entities"] for want in api.bus.topics("dash:want")), "no want for the check"


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({WINDOW: "on", DOOR: "off"}, [{"entity": f"demo/{WINDOW}", "name": "Fenster Test", "state": "open"}]),
        (
            {WINDOW: "off", DOOR: "unavailable"},
            [{"entity": f"demo/{DOOR}", "state": "unknown"}],
        ),
        ({WINDOW: None, DOOR: "off"}, [{"entity": f"demo/{WINDOW}", "name": "Fenster Test", "state": "unknown"}]),
        (
            {WINDOW: "on", DOOR: "unknown"},
            [
                {"entity": f"demo/{WINDOW}", "name": "Fenster Test", "state": "open"},
                {"entity": f"demo/{DOOR}", "state": "unknown"},
            ],
        ),
    ],
)
def test_away_open_or_unknown_needs_confirmation_and_runs_nothing(api, override, expected):
    with_openings(api)
    api.host.demo.override_states(override)
    response = away(api)
    assert response.status_code == 409, response.text
    error = error_of(response)
    assert error["code"] == "confirmation_required" and error["openings"] == expected
    assert api.bus.topics("dash:call") == [], "nothing ran"
    assert away(api, confirmed=False).status_code == 409
    assert api.bus.topics("dash:call") == []
    confirmed = away(api, confirmed=True)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["openings"] == expected and confirmed.json()["ok"] is True
    assert [c["entity_id"] for c in api.bus.topics("dash:call")] == ["switch.coffee", "light.hall"]


def test_away_with_the_connector_gone_counts_everything_unknown(api):
    with_openings(api)
    api.host.demo.stop()
    api.run(api.bus.settle)
    response = away(api)
    assert response.status_code == 409
    assert [(o["entity"], o["state"]) for o in error_of(response)["openings"]] == [
        (f"demo/{WINDOW}", "unknown"),
        (f"demo/{DOOR}", "unknown"),
    ]
    assert states_queries(api) == [] and api.bus.topics("dash:call") == []
    body = away(api, confirmed=True).json()  # leaving is never blocked; the steps fail on their own
    assert len(body["openings"]) == 2 and {s["error"]["code"] for s in body["steps"]} == {"connector_unavailable"}


def test_away_with_a_broken_check_asks_instead_of_failing(api, monkeypatch):
    with_openings(api)

    async def broken(*_args, **_kwargs):
        raise RuntimeError("dummy defect")

    monkeypatch.setattr(api.host.runtime, "states", broken)
    response = away(api)
    assert response.status_code == 409
    assert {o["state"] for o in error_of(response)["openings"]} == {"unknown"}
    assert api.bus.topics("dash:call") == []
    assert away(api, confirmed=True).status_code == 200


def test_away_without_the_state_capability_counts_everything_unknown(api):
    class Stateless(DemoConnector):
        def hello_payload(self):
            payload = super().hello_payload()
            payload["capabilities"] = [c for c in payload["capabilities"] if c != "state"]
            return payload

    with_openings(api)
    api.host.demo.stop()

    async def start():
        demo = Stateless(api.ctx)
        demo.start()
        await api.bus.settle()
        return demo

    demo = api.run(start)
    response = away(api)
    assert response.status_code == 409 and {o["state"] for o in error_of(response)["openings"]} == {"unknown"}
    assert states_queries(api) == [], "no states query to a connector without the capability"
    demo.stop()


def test_away_check_off_or_no_openings_sends_no_states_query(api):
    response = away(api)  # house as stored: no safety feature
    assert response.status_code == 200 and response.json()["openings"] == []
    with_openings(api, check=False)
    api.host.demo.override_states({WINDOW: "on", DOOR: "on"})
    response = away(api)
    assert response.status_code == 200 and response.json()["openings"] == []
    assert states_queries(api) == []
    assert len(api.bus.topics("dash:call")) == 4


def test_away_rights_and_body_are_checked_before_any_query(api):
    with_openings(api)
    response = away(api, "viewer")
    assert (response.status_code, error_of(response)["code"]) == (403, "feature_control_forbidden")
    for body in ({"confirmed": True, "entity": "demo/light.kitchen"}, {"confirmed": "yes"}, {"steps": []}):
        response = api.login("controller").post("/dashboards/house/away", json=body)
        assert (response.status_code, error_of(response)["code"]) == (400, "invalid_body"), body
    assert states_queries(api) == [] and api.bus.topics("dash:call") == []
    for body in (None, {}, {"confirmed": False}):
        api.host.demo.override_states({WINDOW: "off", DOOR: "off"})
        assert api.login("controller").post("/dashboards/house/away", json=body).status_code == 200


def test_away_personal_connector_without_an_account_is_unknown_not_an_error(api):
    with_openings(api, top="connectors: {demo: {account: personal}}\n")
    response = away(api)  # controller has no personal demo account
    assert response.status_code == 409
    assert {o["state"] for o in error_of(response)["openings"]} == {"unknown"}
    assert states_queries(api) == []


def test_states_is_not_reachable_over_http(api):
    for user in ("viewer", "manager"):
        response = query(api, user, "states", {"entity_ids": [f"demo/{WINDOW}"]})
        assert (response.status_code, error_of(response)["code"]) == (422, "bad_query")
    assert api.bus.topics("dash:query") == []


# ── Without a stream on this instance (H2d) ──────────────────────────────────


def _no_stream_round(api):
    """Action, query and away as the one route set a browser uses."""
    assert act(api, "controller", "demo/light.kitchen", "turn_on").json() == {"ok": True}
    history = query(api, "viewer", "history", {"entity_id": "demo/sensor.power", "from": 0, "to": 3600})
    assert history.status_code == 200 and len(history.json()["result"]) == 4
    image = query(api, "viewer", "image", {"entity_id": "demo/image.guest_wifi"})
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
    away = api.login("controller").post("/dashboards/house/away")
    assert away.status_code == 200 and away.json()["ok"] is True, away.text


def test_action_query_away_without_any_stream(api):
    assert len(api.host.runtime._sessions) == 0
    _no_stream_round(api)
    assert all(not want["entities"] for want in api.bus.topics("dash:want")), "nothing was wanted"
    assert api.bus.topics("dash:state") == [], "no state for an account nobody here wants"


class Drain:
    """Reads a stream in the background into ``frames`` (a timeout on the
    reader itself would cancel, and so end, the stream)."""

    def __init__(self, api, reader):
        self.api, self.reader, self.frames = api, reader, []

        async def start():
            async def pump():
                while True:
                    self.frames.append(await reader.next(30))

            return asyncio.get_running_loop().create_task(pump())

        self.task = api.run(start)

    def states(self, wait=0.3):
        self.api.run(asyncio.sleep, wait)
        out = {}
        for name, data in self.frames:
            if name == "snapshot":
                out.update(data["states"])
            elif name == "state":
                out.update(data)
        return out

    def wait_for(self, predicate, timeout=3.0):
        """Poll ``states()`` until ``predicate(states)`` holds; returns the states."""
        for _ in range(int(timeout / 0.05)):
            states = self.states(0.05)
            if predicate(states):
                return states
        raise AssertionError("stream never reached the expected state")

    def state_keys(self):
        return {key for name, data in self.frames if name == "state" for key in data}

    def close(self):
        async def stop():
            self.task.cancel()  # cancels the pending read, which ends the stream
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
            await self.reader.close()
            await asyncio.sleep(0.05)

        self.api.run(stop)
        assert len(self.api.host.runtime._sessions) == 0, "the stream released its runtime session"


def test_same_with_a_stream_of_another_user_on_other_entities(api):
    # viewer watches tech (sensor.cpu) on the same shared account.
    drain = Drain(api, api.run(connect, api, ticket(api, "viewer", dashboard="tech"), "tech"))
    drain.states()
    _no_stream_round(api)
    drain.states()
    assert drain.state_keys() <= {"demo/sensor.cpu"}, f"leaked into viewer's stream: {drain.state_keys()}"
    # The forged case: a state for the kitchen nobody here wants is not delivered.
    api.bus.emit(
        "dash:state",
        {
            "connector": "demo",
            "account": "default",
            "full": False,
            "changes": {"light.kitchen": {"s": "on", "a": {}, "lc": 1}},
        },
    )
    assert "demo/light.kitchen" not in drain.states()
    drain.close()


def test_stream_of_another_user_showing_the_entity_still_gets_the_state(api):
    drain = Drain(api, api.run(connect, api, ticket(api, "viewer")))  # house/main shows the kitchen
    before = drain.wait_for(lambda states: "demo/light.kitchen" in states)["demo/light.kitchen"]["s"]
    action = "turn_off" if before == "on" else "turn_on"
    assert act(api, "controller", "demo/light.kitchen", action).status_code == 200
    drain.wait_for(lambda states: states["demo/light.kitchen"]["s"] != before)
    drain.close()


def _replace_demo(api, **kwargs):
    api.host.demo.stop()

    async def start():
        demo = DemoConnector(api.ctx, **kwargs)
        demo.start()
        await asyncio.sleep(0)
        return demo

    return api.run(start)


def test_connector_not_connected_is_503_on_every_route(api):
    demo = _replace_demo(api, max_connections=0)
    response = act(api, "controller", "demo/light.kitchen", "turn_on")
    assert (response.status_code, error_of(response)["code"]) == (503, "not_connected")
    response = query(api, "viewer", "history", {"entity_id": "demo/sensor.power", "from": 0, "to": 3600})
    assert (response.status_code, error_of(response)["code"]) == (503, "not_connected")
    away = api.login("controller").post("/dashboards/house/away").json()
    assert away["ok"] is False and {s["error"]["code"] for s in away["steps"]} == {"not_connected"}
    demo.stop()


def test_personal_dashboard_calls_only_the_callers_own_account(api):
    owned = {"id": "p-c1", "label": "Controller privat", "scope": "personal", "owner": "controller", "groups": []}
    demo = _replace_demo(api, accounts=[{**owned, "default": False}])
    assert act(api, "controller", "demo/light.desk", "turn_on", dashboard="mine").status_code == 200
    # manager has no personal account: no_access, and nothing reaches controller's account.
    calls_before = len(api.bus.topics("dash:call"))
    response = act(api, "manager", "demo/light.desk", "turn_on", dashboard="mine")
    assert (response.status_code, error_of(response)["code"]) == (403, "no_access")
    assert len(api.bus.topics("dash:call")) == calls_before
    # manager gets one of their own: the call goes there.
    mine = {"id": "p-m1", "label": "Manager privat", "scope": "personal", "owner": "manager", "groups": []}
    demo.set_accounts([{**owned, "default": False}, {**mine, "default": False}])
    api.run(asyncio.sleep, 0)
    assert act(api, "manager", "demo/light.desk", "turn_on", dashboard="mine").status_code == 200
    sent = {(c["account"], c["user"]) for c in api.bus.topics("dash:call")}
    assert sent == {("p-c1", "controller"), ("p-m1", "manager")}
    demo.stop()


# ── Status and access ────────────────────────────────────────────────────────


def test_status_carries_the_host_next_to_the_plugin_wide_fields(api):
    viewer = api.login("viewer").get("/status").json()
    assert {"ready", "jarvis", "catalog_version", "problems"} <= set(viewer)
    assert not {"configured", "ha", "config_etag"} & set(viewer), "the old wall reports nothing any more"
    host = viewer["dashboards_host"]
    assert host["running"] is True and host["demo_connector"] is True
    assert [c["connector"] for c in host["connectors"]] == ["demo"]
    assert host["registration"]["status"] == "registered" and "problem_list" not in host["registration"]
    manager = api.login("manager").get("/status").json()["dashboards_host"]["registration"]
    assert any(p["code"] == "permission_auto_declared" for p in manager["problem_list"])


def test_access_document_round_trip(api):
    client = api.login("manager")
    empty = client.get("/access").json()
    assert (empty["source"], empty["path"], empty["revision"], empty["content"]) == ("local", "access.yaml", 0, "")
    assert empty["registration"]["supported"] is True
    text = (
        "permissions:\n  - {id: dash.house.admin, label: Haus Admin}\nroles:\n  - id: house-admin\n"
        "    label: Haus Admin\n    permissions: [dash.house.admin]\n"
    )
    saved = client.put("/access", json={"text": text})
    assert saved.status_code == 200, saved.text
    assert client.put("/access", json={"text": text}).status_code == 409, "a stale (missing) revision is a conflict"
    bad = client.put("/access", json={"text": "permissions: 5\n", "expected_revision": 1})
    assert (bad.status_code, error_of(bad)["code"]) == (422, "invalid_document")
    assert error_of(client.put("/access", json={"text": text, "x": 1}))["code"] == "invalid_body"
    api.run(settle_host, api.host)
    after = client.get("/access").json()
    assert after["revision"] == 1 and after["content"] == text
    roles = api.ctx.calls("roles")[-1]
    assert [r["id"] for r in roles] == ["house-admin"]


def test_a_source_error_reaches_the_client_as_its_curated_message_only(api, monkeypatch):
    """``PUT /access`` goes through ``SourcesService``: a ``SourceError`` shows its message,
    never its raw detail (that is for ``POST /sources/{name}/sync`` and administrators) or its cause."""
    secret = "Traceback (most recent call last): password=hunter2 /srv/lyndrix/storage"

    async def failing(*args, **kwargs):
        raise SourceError("sync_failed", GIT_FAILED_MESSAGE, 502, detail="git: " + secret)

    monkeypatch.setattr(api.sources, "save_document", failing)
    response = api.login("manager").put("/access", json={"text": "permissions: []\nroles: []\n"})
    assert response.status_code == 502
    assert error_of(response) == {"code": "sync_failed", "message": GIT_FAILED_MESSAGE}
    assert "hunter2" not in response.text
