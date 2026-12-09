"""Sections of the old wall configuration (the converter's input) and notices."""

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.router import PERM_READ, PERM_WRITE, build_plugin_router
from app.logic import repository
from app.logic.service import DashboardsService
from app.model.config import ConfigError, parse_config
from tests.conftest import HAVE_CORE, FakeCtx
from tests.core_stub import FakeIdentity

NOTIFY_TOKEN = "not-real-notify-token-0123456789"


def _edit(example_yaml, change):
    data = yaml.safe_load(example_yaml)
    change(data)
    return yaml.safe_dump(data, allow_unicode=True)


# ── Configuration ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["header"]["system_mode"].update(entity="input_boolean.x"), "system_mode.entity"),
        (lambda d: d["header"]["system_mode"]["options"].append({"value": "Tag"}), "listed twice"),
        (lambda d: d["rooms"][0].update(auto_light="light.x"), "auto_light"),
        (
            lambda d: d["away"]["steps"].append({"entity": "cover.all_shutters", "action": "set_cover_position"}),
            "needs",
        ),
        (lambda d: d["admin"]["apps"].append({"name": "X", "url": "ftp://x"}), "not an http"),
        (lambda d: d["safety"]["smoke"].append({"entity": "binary_sensor.x", "room": "attic"}), "not a room id"),
    ],
)
def test_new_sections_are_checked(example_yaml, change, message):
    with pytest.raises(ConfigError) as exc:
        parse_config(_edit(example_yaml, change))
    assert message in "; ".join(exc.value.errors)


def test_client_view_keeps_check_urls_and_vikunja_ids_in_the_core(config):
    view = config.client_view()
    text = repr(view)
    assert "node1.example" not in text and "files.example" not in text
    assert view["admin"]["nodes"][0] == {"name": "Node 1", "icon": "dns", "temperature": "sensor.node1_cpu_temperature"}
    assert view["admin"]["jarvis"] is True
    assert "'view': 8" not in text
    assert view["header"]["system_mode"]["entity"] == "input_select.house_mode"


def test_panels_have_their_own_entities(config):
    # The first cover of a room is on the home screen already; the panel adds the rest.
    assert "cover.livingroom_terrace_door" in config.panel_entities("covers")
    assert "sensor.nas_pool_free" in config.panel_entities("admin")
    assert config.has_scope("panel:admin") and not config.has_scope("panel:attic")
    # Smoke and open windows are on the home screen: they can raise an alarm any time.
    home = config.home_entities()
    assert {"binary_sensor.workshop_smoke", "binary_sensor.workshop_smoke_fault", "binary_sensor.front_door"} <= home
    assert "input_boolean.livingroom_auto_light" in home


def test_auto_light_may_only_be_switched_on_and_off(config):
    rule = config.action_rules()["input_boolean.livingroom_auto_light"]
    assert rule.actions == {"turn_on", "turn_off"}


# ── Notices ──────────────────────────────────────────────────────────────────


def test_notices_are_replaced_by_key_and_expire(db):
    from datetime import timedelta

    from app.model.models import utcnow

    now = utcnow()
    first = repository.put_notice(text="Waschmaschine fertig", key="washer", icon="local_laundry_service", now=now)
    second = repository.put_notice(text="Waschmaschine fertig (2)", key="washer", now=now)
    repository.put_notice(text="Kurz", minutes=1, now=now)
    assert first["id"] == second["id"]
    # Newest first.
    assert [n["text"] for n in repository.list_notices(now)] == ["Kurz", "Waschmaschine fertig (2)"]
    assert [n["text"] for n in repository.list_notices(now + timedelta(minutes=2))] == ["Waschmaschine fertig (2)"]
    with pytest.raises(repository.Invalid):
        repository.put_notice(text="x", level="panic")
    repository.delete_notice(key="washer")
    assert repository.list_notices(now + timedelta(minutes=2)) == []


# ── Routes ───────────────────────────────────────────────────────────────────


@pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")
def test_notify_webhook_needs_its_own_token(db):
    service = DashboardsService()
    service.set_context(FakeCtx())
    app = FastAPI()
    app.include_router(build_plugin_router(service))
    with TestClient(app) as client:
        client.portal.call(service.init_db, "test")
        client.portal.call(service.apply_settings)
        app.state.identity = None
        body = {"text": "Trockner fertig", "key": "dryer", "icon": "local_laundry_service", "level": "ok"}
        assert client.post("/notify", json=body).status_code == 503  # no token set: webhook off

        service.settings = service.settings.__class__(notify_token=NOTIFY_TOKEN)
        assert client.post("/notify", json=body).status_code == 401
        assert client.post("/notify", json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
        sent = client.post("/notify", json=body, headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"})
        assert sent.status_code == 200

        assert client.get("/notices").status_code == 401
        app.state.identity = FakeIdentity("viewer", [PERM_READ])
        notices = client.get("/notices").json()["notices"]
        assert [n["text"] for n in notices] == ["Trockner fertig"]
        assert client.delete(f"/notices/{notices[0]['id']}").status_code == 403
        app.state.identity = FakeIdentity("tablet", [PERM_READ, PERM_WRITE])
        assert client.delete(f"/notices/{notices[0]['id']}").status_code == 200
        assert client.get("/notices").json()["notices"] == []

        client.post("/notify", json=body, headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"})
        assert client.delete("/notify/dryer", headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"}).status_code == 200
        assert client.get("/notices").json()["notices"] == []

        # A notice may name a room: the id of a room card of some dashboard. Without one it is refused.
        in_room = client.post(
            "/notify", json={**body, "room": "attic"}, headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"}
        )
        assert in_room.status_code == 422
