"""Card packages over the bus (H8): protocol, refusals, registry, grace period, runtime and host lifecycle.

Everything here is synthetic: plugin ids ``lyndrix.card.*``, card types of a made-up thermostat."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.logic.cardpacks import (
    CARDS,
    DISCOVER,
    HOST_EMITS,
    HOST_SUBSCRIBES,
    REFUSAL_CODES,
    CardPackBook,
    CardPackRuntime,
    PackRefused,
    core_plugin_check,
    limits,
    parse_announcement,
)
from app.logic.cardpacks.protocol import BYE, _json_size_over, parse_bye
from app.logic.catalog import Catalog
from app.logic.connectors.sanitize import ProtocolError
from app.logic.host import DashboardHost
from app.model.card_schema import CardRegistry
from app.testing.bus import MemoryBus
from tests import test_entrypoint as legacy
from tests.host_support import HostCtx

# The legacy suite's fixture, registered here under its own name.
loaded = legacy.entrypoint

BUILTIN = CardRegistry.builtin()
THERMO = "lyndrix.card.thermo"
CLOCK = "lyndrix.card.clock_extras"


def entry(control: bool = False, **extra):
    marker = {"control": True} if control else True
    return {
        "schema": {
            "type": "object",
            "properties": {"entity": {"type": "string", "x-entity": marker}},
            "required": ["entity"],
            "additionalProperties": False,
        },
        **extra,
    }


def message(plugin=THERMO, cards=None, version="1.0.0"):
    return {"plugin": plugin, "version": version, "cards": cards if cards is not None else {"thermostat": entry(True)}}


def alive(_plugin):
    return None


def book(check=alive, **kwargs):
    return CardPackBook(check, **kwargs)


def refusal_of(payload, check=alive):
    with pytest.raises(PackRefused) as caught:
        parse_announcement(payload, check)
    return caught.value


# ── A good announcement ──────────────────────────────────────────────────────


def test_a_valid_announcement_is_parsed_into_card_types_of_that_plugin():
    result = parse_announcement(
        message(cards={"b-card": entry(), "a-card": entry(True, title="A", attributes=["x"])}), alive
    )
    assert (result.plugin, result.version) == (THERMO, "1.0.0")
    assert list(result.cards) == ["a-card", "b-card"], "sorted by type name"
    a = result.cards["a-card"]
    assert (a.plugin, a.control, a.title, a.attributes) == (THERMO, True, "A", ("x",))
    assert result.cards["b-card"].control is False
    assert result.cards["a-card"].config_schema["properties"]["entity"], "the common keys are merged like for built-ins"


def test_control_is_derived_from_the_x_entity_markers_anywhere_in_the_schema():
    nested = {
        "schema": {
            "type": "object",
            "properties": {"rows": {"type": "array", "items": {"$ref": "#/$defs/row"}}},
            "$defs": {
                "row": {
                    "type": "object",
                    "properties": {"e": {"type": "string", "x-entity": {"control": ["select_option"]}}},
                    "additionalProperties": False,
                }
            },
            "additionalProperties": False,
        }
    }
    display = {
        "schema": {
            "type": "object",
            "properties": {"e": {"type": "string", "x-entity": {"domains": ["light"]}}},
            "additionalProperties": False,
        }
    }
    result = parse_announcement(message(cards={"nested": nested, "display": display}), alive)
    assert {n: t.control for n, t in result.cards.items()} == {"nested": True, "display": False}


# ── Every refusal ────────────────────────────────────────────────────────────


def too_deep():
    value: object = "x"
    for _ in range(5000):
        value = [value]
    return value


class Boom(dict):
    def get(self, *args):
        raise RuntimeError("hostile")

    def __iter__(self):
        raise RuntimeError("hostile")


def with_(**changes):
    payload = message()
    payload.update(changes)
    return payload


def with_card(name="thermostat", value=None):
    return message(cards={name: entry(True) if value is None else value})


BAD_SCHEMAS = {
    "unknown keyword": {"schema": {"type": "object", "frobnicate": 1, "additionalProperties": False}},
    "open object": {"schema": {"type": "object", "properties": {}}},
    "not an object schema": {"schema": {"type": "string"}},
    "no type": {"schema": {"properties": {}, "additionalProperties": False}},
    "reserved common key": {
        "schema": {
            "type": "object",
            "properties": {"type": {"type": "string"}, "hidden": {"type": "boolean"}},
            "additionalProperties": False,
        }
    },
    "bad $ref": {
        "schema": {
            "type": "object",
            "properties": {"a": {"$ref": "http://elsewhere.invalid/x"}},
            "additionalProperties": False,
        }
    },
    "title too long": {**entry(), "title": "t" * 501},
    "title not a string": {**entry(), "title": 5},
    "bad attributes": {**entry(), "attributes": ["Not-Valid"]},
    "attributes not a list": {**entry(), "attributes": "brightness"},
    "reference cycle": {
        "schema": {
            "type": "object",
            "properties": {"a": {"$ref": "#/$defs/n"}},
            "$defs": {"n": {"$ref": "#/$defs/n"}},
            "additionalProperties": False,
        }
    },
}

REFUSALS = [
    # shape of the message
    pytest.param(None, "bad_payload", id="none"),
    pytest.param([], "bad_payload", id="list"),
    pytest.param("lyndrix.card.thermo", "bad_payload", id="string"),
    pytest.param(5, "bad_payload", id="number"),
    pytest.param(with_(_origin="peer-2"), "bad_payload", id="relayed"),
    pytest.param(with_(extra=1), "bad_payload", id="extra top-level key"),
    pytest.param({k: v for k, v in message().items() if k != "version"}, "bad_payload", id="no version"),
    pytest.param({k: v for k, v in message().items() if k != "cards"}, "bad_payload", id="no cards"),
    pytest.param(with_(features={}), "bad_payload", id="features are not a package's business"),
    # plugin id
    pytest.param({k: v for k, v in message().items() if k != "plugin"}, "bad_plugin", id="no plugin"),
    pytest.param(with_(plugin=5), "bad_plugin", id="plugin not a string"),
    pytest.param(with_(plugin="lyndrix.plugin.thermo"), "bad_plugin", id="not the card form"),
    pytest.param(with_(plugin="lyndrix.card.Thermo"), "bad_plugin", id="upper case"),
    pytest.param(with_(plugin="lyndrix.card.1thermo"), "bad_plugin", id="digit first"),
    pytest.param(with_(plugin="lyndrix.card."), "bad_plugin", id="empty name"),
    pytest.param(with_(plugin="lyndrix.card." + "a" * 49), "bad_plugin", id="name too long"),
    pytest.param(with_(plugin="lyndrix.card.thermo\n"), "bad_plugin", id="trailing newline"),
    pytest.param(with_(plugin="x.lyndrix.card.thermo"), "bad_plugin", id="prefix"),
    # version
    pytest.param(with_(version=1), "bad_version", id="version number"),
    pytest.param(with_(version=""), "bad_version", id="version empty"),
    pytest.param(with_(version="1.0 beta"), "bad_version", id="version with a space"),
    pytest.param(with_(version="9" * 33), "bad_version", id="version too long"),
    # cards
    pytest.param(with_(cards={}), "bad_cards", id="no cards"),
    pytest.param(with_(cards=[entry()]), "bad_cards", id="cards as a list"),
    pytest.param(with_(cards={f"t{i}": entry() for i in range(51)}), "too_many_cards", id="51 cards"),
    pytest.param(with_card("Thermostat"), "bad_type_name", id="upper case type"),
    pytest.param(with_card("1thermo"), "bad_type_name", id="digit first type"),
    pytest.param(with_card("a_b"), "bad_type_name", id="underscore type"),
    pytest.param(with_card("a" * 41), "bad_type_name", id="type too long"),
    pytest.param(with_card(""), "bad_type_name", id="empty type"),
    pytest.param(with_card("ok", 5), "bad_entry", id="entry not an object"),
    pytest.param(with_card("ok", {**entry(), "component": "x"}), "bad_entry", id="extra entry key"),
    pytest.param(with_card("ok", {"title": "no schema"}), "bad_entry", id="no schema"),
    *[pytest.param(with_card("ok", value), "bad_schema", id=f"schema: {why}") for why, value in BAD_SCHEMAS.items()],
    # size and hostility
    pytest.param(with_card("big", {**entry(), "description": "d" * 300_000}), "too_large", id="huge string"),
    pytest.param(
        with_(
            cards={
                f"t{i}": {
                    "schema": {
                        "type": "object",
                        "properties": {f"p{j}": {"type": "string"} for j in range(1200)},
                        "additionalProperties": False,
                    }
                }
                for i in range(50)
            }
        ),
        "too_large",
        id="too many nodes",
    ),
    pytest.param(with_card("deep", {"schema": too_deep()}), "bad_payload", id="deep nesting"),
    pytest.param(with_card("odd", {"schema": {"type": "object", "default": {1, 2}}}), "bad_payload", id="not JSON"),
    pytest.param(with_card("odd", {"schema": {"type": "object", "minimum": float("nan")}}), "bad_payload", id="nan"),
    pytest.param(with_card("odd", {"schema": {"type": "object", 5: 1}}), "bad_payload", id="non-string key"),
    pytest.param(with_card("odd", b"bytes"), "bad_payload", id="bytes"),
]


@pytest.mark.parametrize(("payload", "code"), REFUSALS)
def test_every_refusal_has_its_code_and_nothing_is_applied(payload, code):
    refusal = refusal_of(payload)
    assert refusal.code == code and code in REFUSAL_CODES
    host_book = book()
    assert host_book.announce(payload) is False and host_book.last_refusal.code == code
    assert host_book.registry == BUILTIN and host_book.summary()["types"] == 0


def test_a_cyclic_payload_is_refused_not_looped_on():
    cyclic: dict = {"schema": {"type": "object"}}
    cyclic["schema"]["self"] = cyclic
    assert refusal_of(with_card("loop", cyclic)).code == "bad_payload"


@pytest.mark.parametrize("answer", ["no_module_registry", "plugin_not_active", "plugin_not_card"])
def test_the_plugin_check_decides_before_anything_is_parsed(answer):
    calls = []

    def check(plugin):
        calls.append(plugin)
        return answer

    refusal = refusal_of(message(cards={"Bad Name": 5}), check)  # would be bad_type_name, but the check comes first
    assert refusal.code == answer and refusal.plugin == THERMO and calls == [THERMO]


def test_a_misbehaving_check_fails_closed():
    def raises(_plugin):
        raise RuntimeError("registry exploded")

    assert refusal_of(message(), raises).code == "plugin_not_active"
    assert refusal_of(message(), lambda _p: "something else").code == "plugin_not_active"
    assert refusal_of(message(), lambda _p: "").code == "plugin_not_active", "only None means fine"


def test_a_hostile_object_never_raises_out_of_the_book():
    host_book = book()
    for payload in (Boom(plugin=THERMO), Boom(), with_card("x", Boom()), SimpleNamespace(), object, lambda: 1, b"\xff"):
        assert host_book.announce(payload) is False
        assert host_book.last_refusal is not None
    assert host_book.registry == BUILTIN


def test_the_size_probe_stops_at_the_limit_without_building_the_text():
    big = {"a": ["x" * 1000] * 1000}
    assert _json_size_over(big, 1000) is True
    assert _json_size_over({"a": 1}, 1000) is False
    assert _json_size_over({"a": "é" * 600}, 1000) is True, "bytes, not characters"


# ── The plugin check against a core ─────────────────────────────────────────


class FakeModuleRegistry:
    def __init__(self, kinds, active):
        self.kinds, self.active = kinds, active

    def get(self, plugin):
        return SimpleNamespace(kind=self.kinds[plugin]) if plugin in self.kinds else None

    def is_active(self, plugin):
        return plugin in self.active


def test_the_core_check_wants_an_active_plugin_of_kind_card(monkeypatch):
    import core.api as core_api

    monkeypatch.setattr(
        core_api, "module_registry", FakeModuleRegistry({THERMO: "card", CLOCK: "app"}, {THERMO, CLOCK}), raising=False
    )
    assert core_plugin_check(THERMO) is None
    assert core_plugin_check(CLOCK) == "plugin_not_card"
    assert core_plugin_check("lyndrix.card.absent") == "plugin_not_active"
    monkeypatch.setattr(core_api, "module_registry", FakeModuleRegistry({THERMO: "card"}, set()), raising=False)
    assert core_plugin_check(THERMO) == "plugin_not_active", "loaded but disabled"


def test_a_core_without_a_module_registry_refuses_every_announcement(monkeypatch):
    import core.api as core_api

    monkeypatch.delattr(core_api, "module_registry", raising=False)
    assert core_plugin_check(THERMO) == "no_module_registry"
    assert refusal_of(message(), core_plugin_check).code == "no_module_registry"
    monkeypatch.setitem(sys.modules, "core.api", None)  # the import itself fails
    assert core_plugin_check(THERMO) == "no_module_registry"


def test_a_registry_that_lacks_the_methods_fails_closed(monkeypatch):
    import core.api as core_api

    monkeypatch.setattr(core_api, "module_registry", SimpleNamespace(), raising=False)
    assert core_plugin_check(THERMO) == "no_module_registry"
    monkeypatch.setattr(
        core_api, "module_registry", SimpleNamespace(get=lambda _p: 1 / 0, is_active=lambda _p: True), raising=False
    )
    assert core_plugin_check(THERMO) == "plugin_not_active"


# ── The book: collisions, replacement, bounds ────────────────────────────────


def test_a_type_of_the_host_or_of_an_earlier_package_is_refused_whole_first_wins():
    host_book = book()
    assert host_book.announce(message(THERMO, {"thermostat": entry(True)})) is True
    # a built-in type
    assert host_book.announce(message(CLOCK, {"fresh": entry(), "light": entry()})) is False
    refusal = host_book.last_refusal
    assert refusal.code == "type_taken" and refusal.types == ("light",) and "built-in" in refusal.message
    assert "fresh" not in host_book.registry.cards, "nothing half applied"
    # another package's type
    assert host_book.announce(message(CLOCK, {"fresh": entry(), "thermostat": entry()})) is False
    assert host_book.last_refusal.code == "type_taken" and THERMO in host_book.last_refusal.message
    assert "fresh" not in host_book.registry.cards and host_book.registry.cards["thermostat"].plugin == THERMO
    view = {p["plugin"]: p for p in host_book.view()}
    assert view[CLOCK]["state"] == "refused" and ["thermostat"] in [p.get("types") for p in view[CLOCK]["problems"]]
    assert view[THERMO]["state"] == "active" and view[THERMO]["problems"] == []


def test_the_same_package_replaces_its_set_atomically():
    host_book = book()
    host_book.announce(message(cards={"a-card": entry(), "b-card": entry()}, version="1.0.0"))
    changed = host_book.announce(message(cards={"b-card": entry(True), "c-card": entry()}, version="1.1.0"))
    assert changed and sorted(t for t in host_book.registry.cards if t not in BUILTIN.cards) == ["b-card", "c-card"]
    assert host_book.registry.cards["b-card"].control is True
    (pack,) = host_book.view()
    assert (pack["version"], pack["types"]) == ("1.1.0", ["b-card", "c-card"])
    # a refused re-announcement leaves the previous set alone
    assert host_book.announce(message(cards={"b-card": entry(), "light": entry()}, version="9.9.9")) is False
    assert host_book.view()[0]["version"] == "1.1.0" and host_book.view()[0]["types"] == ["b-card", "c-card"]
    assert [p["code"] for p in host_book.view()[0]["problems"]] == ["type_taken"]
    # a good one clears the problem again
    assert (
        host_book.announce(message(cards={"b-card": entry(True), "c-card": entry()}, version="1.1.0")) is False
    ), "unchanged"
    assert host_book.view()[0]["problems"] == []


def test_an_identical_announcement_changes_nothing():
    host_book = book()
    assert host_book.announce(message()) is True
    first = host_book.registry
    assert host_book.announce(copy.deepcopy(message())) is False
    assert host_book.registry == first


def test_at_most_twenty_packages():
    host_book = book()
    for i in range(limits.MAX_PACKS):
        assert host_book.announce(message(f"lyndrix.card.p{i}", {f"t{i}": entry()}))
    assert host_book.announce(message("lyndrix.card.extra", {"extra": entry()})) is False
    assert host_book.last_refusal.code == "too_many_packs" and "extra" not in host_book.registry.cards
    assert host_book.announce(message("lyndrix.card.p3", {"t3": entry(True)})), "a known package may still update"
    assert len(host_book.view()) == limits.MAX_PACKS + 1  # plus the refused one


def test_the_payload_is_copied_not_kept():
    payload = message()
    host_book = book()
    host_book.announce(payload)
    payload["cards"]["thermostat"]["schema"]["properties"]["entity"]["x-entity"] = False
    payload["cards"]["sneaky"] = entry()
    assert host_book.registry.cards["thermostat"].control is True and "sneaky" not in host_book.registry.cards


def test_problems_are_bounded_attributed_and_never_echo_the_payload():
    host_book = book()
    marker = "SECRET-MARKER-123"
    host_book.announce(with_(plugin="lyndrix.plugin." + marker))  # cannot be attributed
    host_book.announce(None)
    assert [p["plugin"] for p in host_book.view()] == [None], "the unattributable ones sit under null"
    for i in range(40):
        host_book.announce(message(f"lyndrix.card.p{i}", {"Bad": entry()}))
    for i in range(10):
        host_book.announce(message(THERMO, {"light": entry()}, version=f"1.{i}"))
        host_book.announce(message(THERMO, {f"t{i}": 5}))
    view = host_book.view()
    assert len(view) <= limits.MAX_REFUSED_PLUGINS + 1
    assert all(len(p["problems"]) <= limits.MAX_PROBLEMS_PER_PACK for p in view)
    assert marker not in json.dumps(view)
    assert all(set(p) == {"plugin", "version", "types", "state", "problems"} for p in view)


def test_the_registry_is_deterministic_whatever_order_the_packages_announce_in():
    announcements = [
        message("lyndrix.card.b", {"b2": entry(), "b1": entry(True)}),
        message("lyndrix.card.a", {"a1": entry()}),
        message("lyndrix.card.c", {"c1": entry()}),
    ]
    first, second = book(), book()
    for item in announcements:
        first.announce(copy.deepcopy(item))
    for item in reversed(announcements):
        second.announce(copy.deepcopy(item))
    assert first.registry == second.registry
    assert list(first.registry.cards) == list(second.registry.cards)
    assert list(first.registry.cards) == [*BUILTIN.cards, "a1", "b1", "b2", "c1"]
    assert first.view() == second.view()


# ── Leaving: the grace period ────────────────────────────────────────────────


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class World:
    """A plugin check the test controls, and a clock."""

    def __init__(self):
        self.active = {THERMO, CLOCK}
        self.clock = Clock()

    def check(self, plugin):
        return None if plugin in self.active else "plugin_not_active"


def graced(**kwargs):
    world = World()
    return world, CardPackBook(world.check, clock=world.clock, grace=60.0, reconfirm=10.0, **kwargs)


def test_bye_keeps_the_types_for_the_grace_period_then_drops_them_and_remembers_the_type():
    world, host_book = graced()
    host_book.announce(message())
    world.active.discard(THERMO)  # a stopped plugin
    assert host_book.bye(THERMO) is True and host_book.bye(THERMO) is False
    assert host_book.view()[0]["state"] == "leaving" and "thermostat" in host_book.registry.cards
    world.clock.now += 59
    assert host_book.sweep() == (False, []) and "thermostat" in host_book.registry.cards
    world.clock.now += 2
    changed, ask = host_book.sweep()
    assert changed and ask == []
    assert [(p["state"], p["types"], p["version"]) for p in host_book.view()] == [("missing", ["thermostat"], None)]
    assert "thermostat" not in host_book.registry.cards
    assert host_book.registry.missing == {"thermostat": THERMO}, "remembered: package missing, not a typo"


def test_an_announcement_within_the_grace_period_replaces_seamlessly():
    world, host_book = graced()
    host_book.announce(message(version="1.0.0"))
    host_book.bye(THERMO)
    world.clock.now += 30
    host_book.announce(message(cards={"thermostat": entry(True), "gauge": entry()}, version="1.1.0"))
    (pack,) = host_book.view()
    assert (pack["state"], pack["version"], pack["types"]) == ("active", "1.1.0", ["gauge", "thermostat"])
    world.clock.now += 300
    assert host_book.sweep() == (False, []), "the old grace period no longer applies"
    assert host_book.registry.missing == {}


def test_a_type_that_comes_back_is_no_longer_missing():
    world, host_book = graced()
    host_book.announce(message())
    host_book.bye(THERMO)
    world.active.discard(THERMO)
    world.clock.now += 61
    host_book.sweep()
    assert host_book.registry.missing
    host_book.announce(message(CLOCK, {"thermostat": entry()}))  # another package takes the name
    assert host_book.registry.missing == {} and host_book.registry.cards["thermostat"].plugin == CLOCK


def test_a_plugin_that_vanished_without_bye_starts_leaving_and_comes_back_if_it_is_back():
    world, host_book = graced()
    host_book.announce(message())
    world.active.discard(THERMO)
    assert host_book.sweep() == (False, []) and host_book.view()[0]["state"] == "leaving"
    world.active.add(THERMO)
    host_book.sweep()
    assert host_book.view()[0]["state"] == "active", "a check that fails once does not cost the package"
    world.active.discard(THERMO)
    host_book.sweep()
    world.clock.now += 61
    assert host_book.sweep()[0] is True and [p["state"] for p in host_book.view()] == ["missing"]


def test_a_bye_for_a_plugin_that_is_still_active_is_reconfirmed_once():
    # The bus does not say who sent a bye: a stray one must not remove a healthy package.
    world, host_book = graced()
    host_book.announce(message())
    host_book.bye(THERMO)
    world.clock.now += 61
    assert host_book.sweep() == (False, [THERMO]), "asked again, not removed"
    assert "thermostat" in host_book.registry.cards
    world.clock.now += 9
    assert host_book.sweep() == (False, [])
    world.clock.now += 2
    assert host_book.sweep()[0] is True and [p["state"] for p in host_book.view()] == ["missing"]
    # ... and an answer to the question keeps it
    host_book.announce(message())
    host_book.bye(THERMO)
    world.clock.now += 61
    host_book.sweep()
    host_book.announce(message())
    world.clock.now += 100
    assert host_book.sweep() == (False, []) and host_book.view()[0]["state"] == "active"


def test_the_memory_of_seen_types_is_bounded(monkeypatch):
    monkeypatch.setattr(limits, "KEEP_TYPES_IN_MEMORY", 5)
    host_book = book()
    host_book.announce(message(cards={f"t{i:02d}": entry() for i in range(10)}))
    assert len(host_book._seen) == 5


def test_parse_bye_is_strict():
    assert parse_bye({"plugin": THERMO}).plugin == THERMO
    for bad in (
        None,
        [],
        {},
        {"plugin": THERMO, "x": 1},
        {"plugin": 5},
        {"plugin": "nope"},
        {"plugin": THERMO, "_origin": "p"},
    ):
        with pytest.raises(ProtocolError):
            parse_bye(bad)


# ── The runtime on a bus ─────────────────────────────────────────────────────


class Recorder(Catalog):
    """A catalog that counts how often it was handed a registry."""

    def __init__(self):
        super().__init__(BUILTIN, loader=lambda: {"version": 0, "documents": []})
        self.pushed: list[CardRegistry] = []

    def set_registry(self, registry, *, rebuild=True):
        self.pushed.append(registry)
        super().set_registry(registry, rebuild=rebuild)


def runtime_on_bus(**kwargs):
    bus = MemoryBus()
    world = World()
    catalog = Recorder()
    options = dict(
        plugin_check=world.check,
        clock=world.clock,
        grace=60.0,
        reconfirm=10.0,
        sweep_seconds=3600.0,
        retry_delays=(0.01, 0.02),
    )
    options.update(kwargs)
    runtime = CardPackRuntime(bus.context("host"), catalog, **options)
    return bus, world, catalog, runtime


def test_the_runtime_asks_on_start_and_takes_announcements_from_the_bus():
    bus, _world, catalog, runtime = runtime_on_bus()
    runtime.start()
    assert bus.topics(DISCOVER) == [{}]
    bus.emit(CARDS, message())
    assert catalog.registry.cards["thermostat"].plugin == THERMO and len(catalog.pushed) == 1
    bus.emit(CARDS, message())  # identical: no new registry, no revalidation of every dashboard
    assert len(catalog.pushed) == 1
    assert runtime.summary() == {"active": 1, "leaving": 0, "missing": 0, "refused": 0, "types": 1}
    assert bus.errors == []


def test_nothing_is_taken_before_start_or_after_stop_and_stop_forgets_everything():
    bus, _world, catalog, runtime = runtime_on_bus()
    bus.context("x").emit(CARDS, message())  # nobody is listening yet
    runtime.start()
    bus.emit(CARDS, message())
    assert "thermostat" in catalog.registry.cards
    runtime.stop()
    assert catalog.registry == BUILTIN and runtime.view() == [] and runtime.running is False
    bus.emit(CARDS, message())
    assert catalog.registry == BUILTIN, "a stopped runtime ignores the bus"
    runtime.start()  # a reload: starts empty, asks again
    assert runtime.view() == [] and len(bus.topics(DISCOVER)) == 2
    assert bus.errors == []


def test_hostile_bus_traffic_leaves_no_error_in_any_handler():
    bus, _world, catalog, runtime = runtime_on_bus()
    runtime.start()
    for payload in (
        None,
        5,
        [],
        "x",
        Boom(),
        with_card("x", Boom()),
        with_card("deep", {"schema": too_deep()}),
        with_card("big", {"description": "d" * 400_000}),
        {"plugin": THERMO},
    ):
        bus.emit(CARDS, payload)
    for payload in (None, 5, {}, Boom(), {"plugin": THERMO, "extra": 1}):
        bus.emit(BYE, payload)
    assert bus.errors == [] and catalog.registry == BUILTIN


def test_bye_and_sweep_on_the_runtime_push_the_registry_after_the_grace_period():
    async def scenario():
        bus, world, catalog, runtime = runtime_on_bus()
        runtime.start()
        bus.emit(CARDS, message())
        world.active.discard(THERMO)
        bus.emit(BYE, {"plugin": THERMO})
        assert len(catalog.pushed) == 1 and "thermostat" in catalog.registry.cards
        world.clock.now += 61
        runtime._sweep()
        assert "thermostat" not in catalog.registry.cards and catalog.registry.missing == {"thermostat": THERMO}
        runtime.stop()
        assert bus.errors == []

    asyncio.run(scenario())


def test_a_stray_bye_is_answered_by_asking_again():
    async def scenario():
        bus, world, _catalog, runtime = runtime_on_bus()
        runtime.start()
        bus.emit(CARDS, message())
        bus.emit(BYE, {"plugin": THERMO})
        before = len(bus.topics(DISCOVER))
        world.clock.now += 61
        runtime._sweep()
        assert len(bus.topics(DISCOVER)) == before + 1
        runtime.stop()

    asyncio.run(scenario())


def test_a_plugin_that_announces_before_it_is_active_is_asked_again_later():
    async def scenario():
        bus, world, catalog, runtime = runtime_on_bus()
        world.active.discard(THERMO)  # setup() runs before the core marks the plugin active
        runtime.start()
        bus.emit(CARDS, message())
        assert "thermostat" not in catalog.registry.cards and runtime.view()[0]["state"] == "refused"
        world.active.add(THERMO)
        await asyncio.sleep(0.05)
        assert len(bus.topics(DISCOVER)) >= 2, "the host asked again"
        bus.emit(CARDS, message())  # the package answers
        assert catalog.registry.cards["thermostat"].plugin == THERMO and runtime.view()[0]["state"] == "active"
        runtime.stop()
        assert bus.errors == []

    asyncio.run(scenario())


def test_the_retries_are_bounded():
    async def scenario():
        bus, world, _catalog, runtime = runtime_on_bus(retry_delays=(0.01, 0.01))
        world.active.discard(THERMO)
        runtime.start()
        for _ in range(20):
            bus.emit(CARDS, message())
            await asyncio.sleep(0.03)
        assert len(bus.topics(DISCOVER)) == 1 + 2
        runtime.stop()

    asyncio.run(scenario())


# ── Host lifecycle and manifest ──────────────────────────────────────────────


def test_the_manifest_declares_the_card_topics(loaded):
    from tests.test_entrypoint import _declared

    manifest = loaded.manifest
    assert set(HOST_SUBSCRIBES) == {"dash:cards", "dash:cards_bye"} and set(HOST_EMITS) == {"dash:cards_discover"}
    assert set(HOST_SUBSCRIBES) <= set(_declared(manifest, "subscribe"))
    assert set(HOST_EMITS) <= set(_declared(manifest, "emit"))


def make_host(world=None, ctx=None):
    world = world or World()
    bus = MemoryBus()
    ctx = ctx or HostCtx(bus, {})
    host = DashboardHost(
        Catalog(BUILTIN, loader=lambda: {"version": 0, "documents": []}),
        recheck_seconds=3600,
        card_pack_options={"plugin_check": world.check, "clock": world.clock, "sweep_seconds": 3600.0},
    )
    host.set_context(ctx)
    return host, ctx, world


def test_the_host_asks_on_start_and_after_every_reload_and_a_stop_clears():
    async def scenario():
        world = World()
        bus = MemoryBus()
        host, _ctx, _ = make_host(world, HostCtx(bus, {}))
        await host.start()
        assert len(bus.topics(DISCOVER)) == 1
        bus.emit(CARDS, message())
        assert host.card_packs()[0]["plugin"] == THERMO and "thermostat" in host.catalog.registry.cards
        assert host.status_view(manage=False)["dashboards_host"]["card_packs"] == {
            "active": 1,
            "leaving": 0,
            "missing": 0,
            "refused": 0,
            "types": 1,
        }
        await host.stop()
        assert host.card_packs() == [] and host.catalog.registry == BUILTIN
        assert host.status_view(manage=False)["dashboards_host"]["card_packs"] == {
            "active": 0,
            "leaving": 0,
            "missing": 0,
            "refused": 0,
            "types": 0,
        }
        # the plugin reloads: a new ctx, a new host start, asks again, starts empty
        bus2 = MemoryBus()
        host.set_context(HostCtx(bus2, {}))
        await host.start()
        assert len(bus2.topics(DISCOVER)) == 1 and host.card_packs() == []
        await host.stop()
        assert bus.errors == [] and bus2.errors == []

    asyncio.run(scenario())


# ── The contract document ────────────────────────────────────────────────────

DOC = (Path(__file__).resolve().parents[1] / "docs" / "card-contract.md").read_text(encoding="utf-8")


def test_the_contract_document_lists_every_refusal_code_and_the_limits():
    table = DOC.split("## Ablehnungen", 1)[1].split("## Abmelden", 1)[0]
    assert set(re.findall(r"^\| `([a-z_]+)` \|", table, flags=re.MULTILINE)) == set(REFUSAL_CODES)
    assert f"höchstens {limits.MAX_PACKS}" in DOC and f"{limits.MAX_CARDS_PER_PACK}" in DOC
    assert f"{limits.MAX_MESSAGE_BYTES // 1024} KiB" in DOC and f"{int(limits.GRACE_SECONDS)} Sekunden" in DOC
    assert f"{int(limits.RECONFIRM_SECONDS)} Sekunden" in DOC and "1, 3, 8 und\n20 Sekunden" in DOC
    assert tuple(limits.ACTIVATION_RETRY_SECONDS) == (1.0, 3.0, 8.0, 20.0)
    assert limits.PLUGIN_RE.pattern in DOC.replace("\\.", "\\.")


def test_the_example_cards_file_in_the_document_is_accepted_by_the_host(tmp_path):
    from app.testing.card_pack import check_cards_file

    block = DOC.split("### `app/cards.json`", 1)[1].split("```json", 1)[1].split("```", 1)[0]
    path = tmp_path / "cards.json"
    path.write_text(block, encoding="utf-8")
    assert check_cards_file(path) == []
