"""The helpers a card package's own tests import (app/testing/card_pack.py)."""

from __future__ import annotations

import json

from app.logic.cardpacks.protocol import BYE, CARDS, DISCOVER
from app.testing.card_pack import CardPackHarness, check_cards_file

PLUGIN = "lyndrix.card.thermo"

CARD = {
    "title": "Thermostat",
    "schema": {
        "type": "object",
        "properties": {"entity": {"type": "string", "x-entity": {"control": True}}},
        "required": ["entity"],
        "additionalProperties": False,
    },
}


def write(tmp_path, data, name="cards.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_check_cards_file_accepts_what_the_host_accepts(tmp_path):
    assert check_cards_file(write(tmp_path, {"cards": {"thermostat": CARD}})) == []


def test_check_cards_file_names_every_schema_problem(tmp_path):
    bad = {"schema": {"type": "object", "properties": {"a": {"type": "str"}, "b": {"nope": 1}}}}
    problems = check_cards_file(write(tmp_path, {"cards": {"thermostat": bad}}))
    assert len(problems) >= 2 and all(p.startswith("cards.thermostat.schema") for p in problems)


def test_check_cards_file_applies_the_protocol_limits_and_shape(tmp_path):
    assert (
        check_cards_file(tmp_path / "missing.json")[0].endswith("(FileNotFoundError)")
        or "cannot be read" in check_cards_file(tmp_path / "missing.json")[0]
    )
    assert "cannot be read" in check_cards_file(write(tmp_path, "{nope"))[0]
    assert "exactly one key" in check_cards_file(write(tmp_path, []))[0]
    assert "exactly one key" in check_cards_file(write(tmp_path, {"cards": {"a": CARD}, "features": {}}))[0]
    assert check_cards_file(write(tmp_path, {"cards": {}}))[0].startswith("bad_cards")
    assert check_cards_file(write(tmp_path, {"cards": {"Bad": CARD}}))[0].startswith("bad_type_name")
    assert check_cards_file(write(tmp_path, {"cards": {f"t{i}": CARD for i in range(51)}}))[0].startswith(
        "too_many_cards"
    )
    assert check_cards_file(write(tmp_path, {"cards": {"a": {**CARD, "component": "x"}}}))[0].startswith("bad_entry")


def test_check_cards_file_refuses_the_names_of_built_in_cards(tmp_path):
    problems = check_cards_file(write(tmp_path, {"cards": {"light": CARD, "thermostat": CARD}}))
    assert problems == ["type_taken: card type 'light' is a built-in card type"]


def test_the_harness_feeds_an_announcement_to_a_real_registry():
    harness = CardPackHarness()
    pack = harness.announce(PLUGIN, {"thermostat": CARD}, version="0.3.0")
    assert pack == {"plugin": PLUGIN, "version": "0.3.0", "types": ["thermostat"], "state": "active", "problems": []}
    assert harness.cards()["thermostat"] == {"plugin": PLUGIN, "control": True}
    assert harness.cards()["light"] == {"plugin": None, "control": True}
    assert harness.discovered == 1, "the host asked first"
    result = harness.validate_dashboard(
        "id: t\ntitle: T\ndefaults: {connector: demo}\nviews:\n  - id: m\n    title: M\n"
        "    cards:\n      - {type: thermostat, entity: light.kitchen}\n"
    )
    assert result.errors == [] and result.model.cards[0].uses[0].control is True


def test_the_harness_shows_a_refusal_as_the_host_sees_it():
    harness = CardPackHarness()
    pack = harness.announce(PLUGIN, {"light": CARD})  # a built-in name
    assert pack["state"] == "refused" and pack["problems"][0]["code"] == "type_taken"
    assert "light" in harness.cards() and harness.cards()["light"]["plugin"] is None
    other = CardPackHarness({"lyndrix.plugin.thing": "app"}, auto_register=False)
    assert other.announce("lyndrix.card.nobody", {"a": CARD})["problems"][0]["code"] == "plugin_not_active"
    assert other.announce("lyndrix.card.thermo", {"a": CARD})["problems"][0]["code"] == "plugin_not_active"
    kinds = CardPackHarness({PLUGIN: "app"}, auto_register=False)
    assert kinds.announce(PLUGIN, {"a": CARD})["problems"][0]["code"] == "plugin_not_card"


def test_a_packages_own_entrypoint_can_run_on_the_harness_bus():
    harness = CardPackHarness({PLUGIN: "card"})
    ctx = harness.bus.context("thermo")

    def setup(ctx):  # what docs/card-contract.md shows, reduced to the bus part
        def announce():
            ctx.emit(CARDS, {"plugin": PLUGIN, "version": "0.1.0", "cards": {"thermostat": CARD}})

        @ctx.subscribe(DISCOVER)
        def _on_discover(_payload):
            announce()

        announce()

    setup(ctx)  # the package starts before the host: nobody listens yet
    assert harness.packs == []
    harness.start()  # the host asks, the package answers
    assert harness.pack(PLUGIN)["state"] == "active" and harness.bus.errors == []
    harness.bye(PLUGIN)
    assert harness.pack(PLUGIN)["state"] == "leaving" and harness.bus.topics(BYE) == [{"plugin": PLUGIN}]
