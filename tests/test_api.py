"""The plugin-wide HTTP surface: every route is guarded, the guards mean what
they say, and the old wall's routes are gone."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dashboards import TICKET_ROUTES
from app.api.router import PERM_MANAGE, PERM_READ, PERM_WRITE, TOKEN_ROUTES, build_plugin_router
from app.logic.service import DashboardsService
from tests.conftest import HAVE_CORE, FakeCtx
from tests.core_stub import FakeIdentity

pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")

#: What the old wall answered until 0.5.0 (method, path).
REMOVED_ROUTES = (
    ("get", "/config"),
    ("get", "/config/raw"),
    ("post", "/config/validate"),
    ("put", "/config"),
    ("get", "/state"),
    ("post", "/stream/ticket"),
    ("get", "/stream"),
    ("post", "/action"),
    ("get", "/tasks"),
    ("get", "/calendar"),
    ("post", "/away"),
    ("get", "/image/image.wifi"),
    ("get", "/admin/status"),
    ("get", "/admin/pipeline"),
    ("get", "/tablets"),
    ("put", "/tablets/tablet-a"),
    ("delete", "/tablets/tablet-a"),
)


@pytest.fixture()
def api(db):
    service = DashboardsService()
    service.set_context(FakeCtx())
    app = FastAPI()
    app.include_router(build_plugin_router(service))

    with TestClient(app) as client:
        client.portal.call(service.init_db, "test")
        client.portal.call(service.apply_settings)
        yield SimpleApi(app, client, service)


class SimpleApi:
    def __init__(self, app, client, service):
        self.app, self.client, self.service = app, client, service

    def login(self, *permissions, username="tester"):
        self.app.state.identity = FakeIdentity(username, permissions) if permissions else None
        return self.client


def test_every_route_except_the_webhook_declares_a_permission(api):
    unguarded = []
    for route in api.app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None or route.path in TOKEN_ROUTES | TICKET_ROUTES:
            continue
        guards = [d.call for d in dependant.dependencies if hasattr(d.call, "__lyndrix_permission__")]
        if not guards:
            unguarded.append(route.path)
    assert unguarded == []
    assert {r.path for r in api.app.routes if getattr(r, "dependant", None)} >= TOKEN_ROUTES


def test_anonymous_requests_get_401_everywhere(api):
    client = api.login()
    for method, path in (
        ("get", "/status"),
        ("get", "/timers"),
        ("get", "/notices"),
        ("delete", "/timers/1"),
        ("delete", "/notices/1"),
        ("post", "/jarvis/session"),
    ):
        assert getattr(client, method)(path).status_code == 401, path
    assert client.post("/timers", json={"label": "Tee", "seconds": 60}).status_code == 401


def test_a_viewer_reads_and_only_a_tablet_writes(api):
    viewer = api.login(PERM_READ)
    assert viewer.get("/status").status_code == 200
    assert viewer.get("/timers").status_code == 200
    assert viewer.get("/notices").status_code == 200
    assert viewer.post("/timers", json={"label": "Tee", "seconds": 60}).status_code == 403
    assert viewer.delete("/timers/1").status_code == 403
    assert viewer.delete("/notices/1").status_code == 403
    assert viewer.post("/jarvis/session").status_code == 403
    tablet = api.login(PERM_READ, PERM_WRITE)
    assert tablet.post("/timers", json={"label": "Tee", "seconds": 60}).status_code == 201
    assert tablet.post("/jarvis/session").status_code == 200


def test_the_old_wall_routes_are_gone(api):
    client = api.login(PERM_READ, PERM_WRITE, PERM_MANAGE)
    paths = {route.path for route in api.app.routes}
    for method, path in REMOVED_ROUTES:
        response = getattr(client, method)(path)
        assert response.status_code in (404, 405), f"{method} {path} -> {response.status_code}"
    for gone in ("/config", "/state", "/stream", "/action", "/tablets", "/away", "/tasks", "/calendar"):
        assert gone not in paths


def test_status_has_no_field_of_the_old_wall(api):
    api.service.set_context(FakeCtx({"notify_token": "not-a-real-token", "vikunja_url": "https://tasks.example"}))
    api.client.portal.call(api.service.apply_settings)
    body = api.login(PERM_READ).get("/status")
    status = body.json()
    assert status["ready"] is True
    assert status["settings"] == {"vikunja_set": False, "notify_token_set": True}
    assert {"catalog_version", "problems", "wall_derivation", "jarvis", "migration"} <= set(status)
    for old in (
        "configured",
        "config_etag",
        "config_errors",
        "ha",
        "streams",
        "entities_cached",
        "entities_configured",
    ):
        assert old not in status, old
    assert "not-a-real-token" not in body.text and "tasks.example" not in body.text


def test_old_settings_are_ignored(api):
    """Values an installation still holds from the old wall change nothing and show up nowhere."""
    api.service.set_context(
        FakeCtx(
            {"ha_url": "https://ha.example", "ha_token": "s3cr3t-token", "ha_verify_tls": "false", "demo_mode": "true"}
        )
    )
    api.client.portal.call(api.service.apply_settings)
    body = api.login(PERM_READ, PERM_MANAGE).get("/status").text
    assert "s3cr3t-token" not in body and "ha.example" not in body and "demo_mode" not in body
    assert not hasattr(api.service.settings, "ha_token")


def test_timers_over_http(api):
    client = api.login(PERM_READ, PERM_WRITE)
    created = client.post("/timers", json={"label": "Nudeln", "seconds": 420})
    assert created.status_code == 201
    timer = created.json()["timer"]
    assert timer["source"] == "api"
    listed = client.get("/timers").json()
    assert [t["id"] for t in listed["timers"]] == [timer["id"]] and listed["now"] >= timer["started_at"]
    assert client.post("/timers", json={"label": "x", "seconds": 0}).status_code == 422
    # No dashboard has a room card `attic` (there is no dashboard at all here).
    assert client.post("/timers", json={"label": "x", "seconds": 60, "room": "attic"}).status_code == 422
    # A tablet nobody registered: the page then repeats the timer without its name.
    assert client.post("/timers", json={"label": "x", "seconds": 60, "client_id": "tablet-none"}).status_code == 404
    assert client.delete(f"/timers/{timer['id']}").status_code == 200
    assert client.delete(f"/timers/{timer['id']}").status_code == 404
