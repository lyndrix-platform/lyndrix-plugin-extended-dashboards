"""Card packages in dashboards (H8): validity before/after an announcement, the grace period and
``card_pack_missing``, entity collection and the control rule from a package schema, the API shapes."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.router as router_module
import app.api.sources as sources_module
from app.api.router import build_plugin_router
from app.logic import repository
from app.logic.cardpacks import BYE, CARDS
from app.logic.catalog import Catalog, build_snapshot
from app.logic.host import DashboardHost
from app.logic.service import DashboardsService
from app.logic.sources import SourcesService
from app.model.card_schema import CardRegistry
from app.model.dashboard import validate_dashboard_text
from app.testing.bus import MemoryBus
from tests.conftest import HAVE_CORE, FakeCtx
from tests.host_support import GROUPS, USERS, HostCtx, checker_for, groups_for, identity, settle_host
from tests.test_card_packs import Clock

pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")

BUILTIN = CardRegistry.builtin()
THERMO = "lyndrix.card.thermo"
MANIFEST = SimpleNamespace(custom_permissions=[{"id": "config:manage"}], roles=[{"id": "admin"}])

THERMOSTAT = {
    "schema": {
        "type": "object",
        "properties": {
            "entity": {"type": "string", "x-entity": {"control": True}},
            "label": {"type": "string", "maxLength": 20},
        },
        "required": ["entity"],
        "additionalProperties": False,
    },
    "title": "Thermostat",
}
GAUGE = {
    "schema": {
        "type": "object",
        "properties": {"entity": {"type": "string", "x-entity": True}},
        "required": ["entity"],
        "additionalProperties": False,
    }
}


def announcement(version="1.0.0", cards=None):
    return {"plugin": THERMO, "version": version, "cards": cards or {"thermostat": THERMOSTAT, "gauge": GAUGE}}


def dashboard(dashboard_id: str, *cards: str) -> str:
    body = "".join(f"      - {card}\n" for card in cards)
    return (
        f"id: {dashboard_id}\ntitle: {dashboard_id}\ndefaults: {{connector: demo}}\n"
        f"views:\n  - id: main\n    title: Main\n    cards:\n{body}"
    )


PACKONLY = dashboard("packonly", "{type: thermostat, entity: light.kitchen}", "{type: gauge, entity: sensor.power}")
MIXED = dashboard(
    "mixed", "{type: light, entity: light.kitchen}", "{type: thermostat, entity: light.kitchen, label: Hall}"
)
NEVER = dashboard("never", "{type: light, entity: light.kitchen}", "{type: hologram, entity: light.kitchen}")


# ── Validation and the registry, without HTTP ────────────────────────────────


def registry_with(*, missing=None, cards=None):
    from app.logic.cardpacks import CardPackBook

    book = CardPackBook(lambda _p: None, builtin=BUILTIN)
    if cards is not False:
        book.announce(announcement())
    registry = book.registry
    return CardRegistry(registry.cards, registry.features, missing or registry.missing)


def test_a_package_type_is_unknown_before_and_valid_after_the_announcement():
    before = validate_dashboard_text(MIXED, BUILTIN)
    assert before.model is None and [e.code for e in before.errors] == ["unknown_type"]
    after = validate_dashboard_text(MIXED, registry_with())
    assert after.errors == [] and after.warnings == []
    card = next(c for c in after.model.cards if c.type == "thermostat")
    assert card.entities == ("demo/light.kitchen",)
    assert [(u.entity, u.control) for u in card.uses] == [("demo/light.kitchen", True)]
    assert card.client_config["label"] == "Hall"


def test_a_missing_package_leaves_the_card_out_and_keeps_the_document_valid():
    registry = CardRegistry(BUILTIN.cards, BUILTIN.features, {"thermostat": THERMO})
    result = validate_dashboard_text(MIXED, registry)
    assert result.errors == [] and result.model is not None
    assert [c.type for c in result.model.cards] == ["light"]
    (warning,) = result.warnings
    assert (
        warning.code == "card_pack_missing" and warning.path == "views[0].cards[1].type" and THERMO in warning.message
    )
    assert warning.line is not None, "points at the card in the text"
    # A type that never existed anywhere stays the error it is
    never = validate_dashboard_text(NEVER, registry)
    assert never.model is None and [e.code for e in never.errors] == ["unknown_type"]


def test_other_errors_of_a_dashboard_still_count_next_to_a_missing_package():
    text = dashboard("x", "{type: thermostat, entity: light.kitchen}", "{type: light}")
    result = validate_dashboard_text(text, CardRegistry(BUILTIN.cards, BUILTIN.features, {"thermostat": THERMO}))
    assert result.model is None and [e.code for e in result.errors] == ["required"]
    assert [w.code for w in result.warnings] == ["card_pack_missing"]


def test_two_instances_that_heard_the_packages_in_another_order_serve_the_same_catalog(db):
    from app.logic.cardpacks import CardPackBook

    other = {"plugin": "lyndrix.card.other", "version": "2.0.0", "cards": {"dial": GAUGE}}
    forward, backward = CardPackBook(lambda _p: None), CardPackBook(lambda _p: None)
    for item in (announcement(), other):
        forward.announce(item)
    for item in (other, announcement()):
        backward.announce(item)
    text = dashboard("same", "{type: dial, entity: sensor.power}", "{type: thermostat, entity: light.kitchen}")
    repository.upsert_document(
        "local", "same.yaml", kind="dashboard", content=text, updated_by="t", dashboard_id="same"
    )
    data = repository.load_catalog_rows()
    a, b = build_snapshot(data, forward.registry, {}), build_snapshot(data, backward.registry, {})
    assert a.dashboards[0].model == b.dashboards[0].model and a.problems == b.problems == ()
    assert [c.id for c in a.dashboards[0].model.cards] == ["dial-1", "thermostat-2"]


def test_the_catalog_reports_a_missing_package_as_a_warning_problem_and_serves_the_dashboard(db):
    repository.upsert_document(
        "local", "mixed.yaml", kind="dashboard", content=MIXED, updated_by="t", dashboard_id="mixed"
    )
    data = repository.load_catalog_rows()
    snapshot = build_snapshot(data, CardRegistry(BUILTIN.cards, BUILTIN.features, {"thermostat": THERMO}), {})
    assert [e.id for e in snapshot.dashboards] == ["mixed"]
    (problem,) = snapshot.problems
    assert (problem.kind, problem.path) == ("card_pack_missing", "mixed.yaml")
    (issue,) = problem.as_dict()["issues"]
    assert issue["code"] == "card_pack_missing" and issue["level"] == "warning"
    assert build_snapshot(data, registry_with(), {}).problems == ()


def test_the_validation_cache_is_keyed_by_the_registry_not_by_its_address(db):
    # id() of a freed registry can be handed to the next one; two quick swaps must not serve stale outcomes.
    repository.upsert_document(
        "local", "mixed.yaml", kind="dashboard", content=MIXED, updated_by="t", dashboard_id="mixed"
    )
    catalog = Catalog(BUILTIN)

    async def scenario():
        await catalog.rebuild()
        assert catalog.get("mixed") is None
        for _ in range(5):
            catalog.set_registry(registry_with(cards=False))
            catalog.set_registry(registry_with())
        await catalog.wait_idle()
        assert catalog.get("mixed") is not None
        catalog.set_registry(BUILTIN)
        await catalog.wait_idle()
        assert catalog.get("mixed") is None

    asyncio.run(scenario())


def test_setting_the_registry_before_the_first_build_schedules_nothing():
    catalog = Catalog(BUILTIN)
    catalog.set_registry(registry_with())  # no loop here: would raise if it tried to rebuild
    assert catalog.registry.cards["thermostat"].plugin == THERMO and catalog.rebuilds == 0


# ── Over HTTP ────────────────────────────────────────────────────────────────


class World:
    def __init__(self):
        self.active = {THERMO}
        self.clock = Clock()

    def check(self, plugin):
        return None if plugin in self.active else "plugin_not_active"


class Api:
    def login(self, user):
        self.app.state.identity = identity(user) if user else None
        return self.client

    def emit(self, topic, payload):
        """On the event loop, like the core's bus delivers (the catalog schedules its rebuild there)."""
        self.client.portal.call(self.bus.emit, topic, payload)

    def announce(self, payload=None):
        self.emit(CARDS, announcement() if payload is None else payload)

    def bye(self):
        self.emit(BYE, {"plugin": THERMO})

    def settle(self):
        self.client.portal.call(settle_host, self.host)

    def sweep(self, seconds):
        self.world.clock.now += seconds
        self.client.portal.call(self.host.cardpacks._sweep)
        self.settle()


@pytest.fixture()
def api(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    for name, text in (("packonly", PACKONLY), ("mixed", MIXED), ("never", NEVER)):
        repository.upsert_document(
            "local", f"{name}.yaml", kind="dashboard", content=text, updated_by="t", dashboard_id=name
        )
    bus = MemoryBus()
    ctx = HostCtx(bus, {"demo_connector": "true"})
    sources = SourcesService(Catalog(BUILTIN))
    sources.set_context(ctx)
    monkeypatch.setattr(router_module, "sources_service", sources)
    monkeypatch.setattr(sources_module, "sources_service", sources)
    world = World()
    host = DashboardHost(
        sources.catalog,
        manifest=MANIFEST,
        recheck_seconds=3600,
        card_pack_options={
            "plugin_check": world.check,
            "clock": world.clock,
            "grace": 60.0,
            "reconfirm": 10.0,
            "sweep_seconds": 3600.0,
        },
    )
    host.set_context(ctx)
    host.user_checker = checker_for({u: set(p) for u, p in USERS.items()})
    host.group_loader = groups_for(GROUPS)
    service = DashboardsService()
    service.set_context(FakeCtx({"demo_mode": True}))
    app = FastAPI()
    app.include_router(build_plugin_router(service, host))
    a = Api()
    a.app, a.host, a.bus, a.world, a.sources = app, host, bus, world, sources
    with TestClient(app) as client:
        a.client = client
        client.portal.call(sources.start, "test")
        client.portal.call(host.start)
        client.portal.call(settle_host, host)
        yield a
        client.portal.call(host.stop)
    assert bus.errors == []


def ids(api, user):
    return {d["id"] for d in api.login(user).get("/dashboards").json()["dashboards"]}


def act(api, user, entity, dashboard="packonly"):
    return api.login(user).post(f"/dashboards/{dashboard}/action", json={"entity": entity, "action": "turn_on"})


def test_a_dashboard_with_package_cards_is_not_served_until_the_package_announces(api):
    assert ids(api, "manager") == set(), "never/mixed/packonly all use types nobody knows yet"
    assert {p.kind for p in api.sources.catalog.problems()} == {"invalid"}
    api.announce()
    api.settle()
    assert ids(api, "manager") == {"packonly", "mixed"}, "'never' stays broken: nobody ever had a 'hologram'"
    kinds = {p.path: p.kind for p in api.sources.catalog.problems()}
    assert kinds == {"never.yaml": "invalid"}


def test_the_control_rule_of_a_package_schema_feeds_the_same_rights_as_built_in_cards(api):
    api.announce()
    api.settle()
    # a viewer has no control right: cannot switch through the package card ...
    response = act(api, "viewer", "demo/light.kitchen")
    assert response.status_code == 403 and response.json()["error"]["code"] == "control_forbidden"
    # ... a user with the right can
    assert act(api, "controller", "demo/light.kitchen").json() == {"ok": True}
    # a field without x-entity.control is display only, for everyone
    response = act(api, "controller", "demo/sensor.power")
    assert response.status_code == 403 and response.json()["error"]["code"] == "not_controllable"
    # both dashboards carry the entities the package cards name (the stream scope is built from them)
    entry = api.sources.catalog.get("packonly")
    assert {e for card in entry.model.cards for e in card.entities} == {"demo/light.kitchen", "demo/sensor.power"}
    assert api.login("controller").get("/dashboards/packonly").json()["card_types"] == ["gauge", "thermostat"]


def test_cards_lists_plugin_and_control_per_type_and_the_packs(api):
    api.announce()
    api.announce({**announcement(THERMO), "plugin": "lyndrix.card.other", "cards": {"light": GAUGE}})  # refused
    api.settle()
    body = api.login("viewer").get("/cards").json()
    types = {c["type"]: c for c in body["cards"]}
    assert (types["thermostat"]["plugin"], types["thermostat"]["control"]) == (THERMO, True)
    assert (types["gauge"]["plugin"], types["gauge"]["control"]) == (THERMO, False)
    assert (types["light"]["plugin"], types["light"]["control"]) == (None, True)
    assert (types["clock"]["plugin"], types["clock"]["control"]) == (None, False)
    assert set(types["thermostat"]) == {"type", "title", "description", "schema", "attributes", "plugin", "control"}
    assert body["packs"] == [
        {"plugin": THERMO, "version": "1.0.0", "types": ["gauge", "thermostat"], "state": "active", "problems": []},
        {
            "plugin": "lyndrix.card.other",
            "version": None,
            "types": [],
            "state": "refused",
            "problems": [
                {"code": "plugin_not_active", "message": "the plugin is not an active plugin of the core"},
            ],
        },
    ]
    assert [t for t in types if types[t]["plugin"] is None] == sorted(t for t in BUILTIN.cards)


def test_status_has_a_small_card_packs_summary(api):
    assert api.login("viewer").get("/status").json()["dashboards_host"]["card_packs"] == {
        "active": 0,
        "leaving": 0,
        "missing": 0,
        "refused": 0,
        "types": 0,
    }
    api.announce()
    api.settle()
    api.bye()
    assert api.login("viewer").get("/status").json()["dashboards_host"]["card_packs"] == {
        "active": 0,
        "leaving": 1,
        "missing": 0,
        "refused": 0,
        "types": 2,
    }


def test_the_grace_period_keeps_dashboards_whole_then_the_card_goes_and_the_rest_is_served(api):
    api.announce()
    api.settle()
    api.world.active.discard(THERMO)  # the plugin is stopping
    api.bye()
    api.sweep(59)
    assert {p["state"] for p in api.login("viewer").get("/cards").json()["packs"]} == {"leaving"}
    mixed = api.login("manager").get("/dashboards/mixed").json()
    assert mixed["card_types"] == ["light", "thermostat"], "still complete inside the grace period"
    api.sweep(2)
    assert ids(api, "manager") == {"packonly", "mixed"}, "valid as a whole"
    mixed = api.login("manager").get("/dashboards/mixed").json()
    assert mixed["card_types"] == ["light"] and [
        c["type"] for v in mixed["dashboard"]["views"] for c in v["cards"]
    ] == ["light"]
    # the problem is reported with its level; never.yaml is still an error
    documents = {d["path"]: d for d in api.login("manager").get("/documents").json()["documents"]}
    (problem,) = documents["mixed.yaml"]["problems"]
    assert problem["kind"] == "card_pack_missing"
    assert [(i["code"], i["level"]) for i in problem["issues"]] == [("card_pack_missing", "warning")]
    assert documents["never.yaml"]["problems"][0]["issues"][0]["code"] == "unknown_type"
    # the type is gone from /cards, the pack with it
    body = api.login("viewer").get("/cards").json()
    assert "thermostat" not in {c["type"] for c in body["cards"]} and [
        (p["state"], p["types"]) for p in body["packs"]
    ] == [("missing", ["gauge", "thermostat"])]
    # the package comes back (an upgrade, a re-enable): everything is whole again
    api.world.active.add(THERMO)
    api.announce(announcement("1.1.0"))
    api.settle()
    mixed = api.login("manager").get("/dashboards/mixed").json()
    assert mixed["card_types"] == ["light", "thermostat"]
    documents = {d["path"]: d for d in api.login("manager").get("/documents").json()["documents"]}
    assert documents["mixed.yaml"]["problems"] == []


def test_a_reload_inside_the_grace_period_is_seamless_for_dashboards(api):
    api.announce()
    api.settle()
    version = api.sources.catalog.version
    api.bye()
    api.sweep(20)
    api.announce(announcement("1.0.1"))
    api.settle()
    assert ids(api, "manager") == {"packonly", "mixed"}
    assert api.login("manager").get("/dashboards/mixed").json()["card_types"] == ["light", "thermostat"]
    assert api.login("viewer").get("/cards").json()["packs"][0]["state"] == "active"
    assert api.sources.catalog.version >= version


def test_the_packs_are_available_without_a_running_core_registry(api):
    # the default check (no module registry in this stand-in core) refuses everything, fail closed
    from app.logic.cardpacks import CardPackRuntime

    runtime = CardPackRuntime(api.bus.context("second"), api.sources.catalog)
    runtime.start()
    api.announce()
    refused = runtime.view()
    assert refused[0]["state"] == "refused" and refused[0]["problems"][0]["code"] == "no_module_registry"
    runtime.stop()
