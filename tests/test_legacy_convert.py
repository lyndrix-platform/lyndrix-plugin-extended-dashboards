"""Legacy wall configuration ↔ dashboard: the conversion must lose nothing."""

import copy
import os
from pathlib import Path

import pytest
import yaml

from app.model.card_schema import CardRegistry
from app.model.config import ConfigError, parse_config
from app.model.dashboard import validate_dashboard_text
from app.model.legacy_convert import (
    LegacyProjectionError,
    convert_legacy,
    legacy_differences,
    normalized_legacy,
    to_legacy,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "tests" / "fixtures" / "wall.legacy.example.yaml"
WALL = ROOT / "examples" / "dashboard.wall.yaml"


def roundtrip(legacy_text):
    """convert → validate → project back → compare. Returns (new text, report, differences)."""
    text, report = convert_legacy(legacy_text)
    result = validate_dashboard_text(text)
    assert result.ok, [str(e) for e in result.errors]
    differences = legacy_differences(parse_config(legacy_text), to_legacy(result.model))
    return text, report, differences


def dump(data):
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


# ── The example ──────────────────────────────────────────────────────────────


def test_example_round_trip_is_lossless(example_yaml):
    _, report, differences = roundtrip(example_yaml)
    assert differences == []
    assert "Round trip checked" in report and "WARNING" not in report


def test_the_projection_is_the_old_validated_model_field_for_field(example_yaml):
    old = parse_config(example_yaml)
    result = validate_dashboard_text(convert_legacy(example_yaml)[0])
    back = parse_config(dump(to_legacy(result.model)))
    assert normalized_legacy(back) == normalized_legacy(old)
    # including what the client view would hide: URLs, Vikunja ids, waiting label
    assert back.admin.nodes[0].url == old.admin.nodes[0].url
    assert back.admin.jarvis == old.admin.jarvis
    # and so, for the example, the client view and the action rules agree too
    assert back.client_view() == old.client_view()
    assert back.action_rules() == old.action_rules()
    assert [r.id for r in back.rooms] == [r.id for r in old.rooms]  # same order in the example


def test_the_shipped_wall_example_is_exactly_the_conversion(example_yaml):
    text, _ = convert_legacy(example_yaml)
    assert WALL.read_text(encoding="utf-8") == text


def test_conversion_is_deterministic_and_the_output_is_readable(example_yaml):
    first, _ = convert_legacy(example_yaml)
    assert convert_legacy(example_yaml)[0] == first
    lines = first.splitlines()
    assert lines[0].startswith("# Converted") and "Comments" in lines[1]
    assert "id: wall" in lines and 'start: "22:30"' in first
    assert "- {entity: light.livingroom_ceiling, name: Deckenlampe, icon: lightbulb}" in first
    assert max(len(line) for line in lines) < 130
    assert yaml.safe_load(first)["layout"] == {"type": "stage", "width": 1280, "height": 800}


def test_structure_of_the_converted_example(example_yaml):
    text, _ = convert_legacy(example_yaml)
    doc = yaml.safe_load(text)
    assert (doc["id"], doc["defaults"]) == ("wall", {"connector": "ha"})
    main, admin = doc["views"]
    assert [c["type"] for c in main["header"]] == ["clock", "weather", "notices", "mode-select", "people"]
    tiles = [
        c.get("id")
        for c in main["cards"]
        if c["type"] in ("room", "all-lights", "covers", "quick") and not c.get("hidden")
    ]
    assert tiles == yaml.safe_load(example_yaml)["tiles"]  # tile order = card order; ids of the old tiles kept
    assert [c["type"] for c in main["cards"][-5:]] == ["energy", "devices", "vacuum", "room", "media"]
    assert [c["type"] for c in main["side"]] == ["jarvis", "timer", "calendar", "tasks"]
    assert [c["type"] for c in admin["cards"]] == ["checks", "entities", "entities", "pipeline"]
    assert "access" not in admin
    assert list(doc["features"]) == ["night", "safety", "away", "guests"]
    hidden = [c for c in main["cards"] if c.get("hidden")]
    assert [c["type"] for c in hidden] == ["room", "media"] and hidden[0]["id"] == "balcony"


def test_the_admin_view_can_be_gated(example_yaml):
    text, report = convert_legacy(example_yaml, admin_permission="dash.wall.admin")
    model = validate_dashboard_text(text).model
    assert model.view("admin").access_view == "dash.wall.admin" and model.permissions_referenced == {"dash.wall.admin"}
    assert "without access rules" not in report
    assert "without access rules" in convert_legacy(example_yaml)[1]
    # the gate does not change the projection
    assert legacy_differences(parse_config(example_yaml), to_legacy(model)) == []
    # a bad permission id is caught by the converter's own validation and reported
    assert (
        "WARNING: the converted document does not validate"
        in convert_legacy(example_yaml, admin_permission="Not Valid")[1]
    )


def test_the_report_names_what_happened(example_yaml):
    _, report = convert_legacy(example_yaml)
    assert "Comments of the original file are not carried over" in report
    assert "balcony" in report and "hidden" in report
    assert report.splitlines()[0].startswith("Converted to dashboard 'wall': 2 view(s)")


# ── Variations the example does not cover ────────────────────────────────────


def test_minimal_legacy_config():
    _, _, differences = roundtrip("version: 1\n")
    assert differences == []


def test_empty_tiles_mean_the_default_order_and_become_explicit_cards():
    legacy = """
version: 1
house: {lights: light.all, covers: cover.all}
rooms:
  - {id: a, name: A, light: light.a}
  - {id: b, name: B, scenes: [{entity: scene.b}]}
"""
    text, _, differences = roundtrip(legacy)
    assert differences == []
    cards = yaml.safe_load(text)["views"][0]["cards"]
    assert [c["id"] for c in cards] == ["all_lights", "a", "b", "covers", "quick"]  # = default_tiles()


def test_more_rooms_than_fit_on_the_screen_keep_the_rest_hidden():
    rooms = "".join(f"  - {{id: r{i:02d}, name: Room {i}}}\n" for i in range(14))
    text, _, differences = roundtrip(f"version: 1\nrooms:\n{rooms}")
    assert differences == []
    cards = yaml.safe_load(text)["views"][0]["cards"]
    assert [c["id"] for c in cards if not c.get("hidden")] == [f"r{i:02d}" for i in range(12)]
    assert [c["id"] for c in cards if c.get("hidden")] == ["r12", "r13"]


def test_rooms_follow_the_tile_order_and_the_report_says_so():
    legacy = """
version: 1
rooms:
  - {id: a, name: A}
  - {id: b, name: B}
tiles: [b, a]
"""
    text, report, differences = roundtrip(legacy)
    assert differences == []  # rooms are compared by id
    assert [c["id"] for c in yaml.safe_load(text)["views"][0]["cards"]] == ["b", "a"]
    assert "Room order" in report


def test_house_groups_without_a_main_light_and_hidden_builtin_tiles_survive():
    legacy = """
version: 1
house:
  covers: cover.all
  light_groups: [{entity: light.inside, name: Innen}]
rooms: [{id: a, name: A}]
tiles: [a]
media: {players: [{entity: media_player.tv}]}
"""
    text, _, differences = roundtrip(legacy)
    assert differences == []
    cards = yaml.safe_load(text)["views"][0]["cards"]
    assert {c["type"]: c.get("entity") for c in cards if c.get("hidden")} == {
        "all-lights": None,
        "covers": "cover.all",
        "media": None,
    }


def test_header_modes_without_a_system_mode_and_every_room_field():
    legacy = """
version: 1
title: Haus
header:
  modes: [{id: night, label: Nacht, entity: input_boolean.night}]
  alarm: alarm_control_panel.house
rooms:
  - id: full
    name: Voll
    icon: home
    readonly: true
    confirm: true
    light: switch.lamp
    presence: binary_sensor.p
    temperature: sensor.t
    humidity: sensor.h
    lights: [{entity: light.a, name: A, icon: x, actions: [turn_on], attributes: [brightness]}]
    switches: [{entity: fan.f}]
    scenes: [{entity: script.s, mode: Tag}]
    covers: [{entity: cover.c}]
    media: media_player.m
    sensors: [{entity: sensor.s, kind: humidity}, {entity: binary_sensor.w, kind: window}]
    auto_light: switch.auto
    climate: climate.c
"""
    text, _, differences = roundtrip(legacy)
    assert differences == []
    doc = yaml.safe_load(text)
    assert doc["features"]["safety"] == {"alarm": "alarm_control_panel.house"}
    room = doc["views"][0]["cards"][0]
    assert (room["readonly"], room["confirm"]) == (True, True)
    model = validate_dashboard_text(text).model
    assert next(c for c in model.cards if c.id == "full").readonly


def test_admin_parts_in_every_combination():
    for admin in (
        "{nodes: [{name: N, url: 'https://n.example'}]}",
        "{apps: [{name: A, url: 'http://a.example/x', icon: home, temperature: sensor.t}]}",
        "{groups: [{title: G}]}",
        "{groups: [{title: G, values: [{entity: sensor.v, name: V, attributes: [battery]}]}]}",
        "{jarvis: {projects: [{name: H, project: 1, view: 2, open: 3, work: 4, review: 5}], waiting_label: wartet}}",
    ):
        text, _, differences = roundtrip(f"version: 1\nadmin: {admin}\n")
        assert differences == [], admin
        assert [v["id"] for v in yaml.safe_load(text)["views"]] == ["main", "admin"]
    assert [v["id"] for v in yaml.safe_load(convert_legacy("version: 1\nadmin: {}\n")[0])["views"]] == ["main"]


def test_strings_that_look_like_other_types_survive_the_yaml_round_trip():
    legacy = """
version: 1
title: "123"
rooms: [{id: a, name: "yes"}, {id: b, name: "null"}, {id: c, name: "12:30"}]
night: {start: "06:00", end: "22:30"}
guests: {text: "a: b # not a comment"}
"""
    assert roundtrip(legacy)[2] == []


def test_every_optional_section_may_be_set_to_an_empty_value():
    sections = ("header: {}", "house: {}", "strip: {}", "tasks: {lists: []}", "night: {}", "safety: {}")
    legacy = "version: 1\n" + "\n".join(sections) + "\nmedia: {players: []}\nadmin: {}\n"
    assert roundtrip(legacy)[2] == []


def test_an_invalid_legacy_config_raises_the_legacy_error():
    with pytest.raises(ConfigError, match=r"rooms\.0\.ligth"):
        convert_legacy("version: 1\nrooms:\n  - {id: a, name: A, ligth: light.a}\n")


# ── The reverse projection refuses what the old format cannot hold ───────────


def converted(example_yaml, edit):
    doc = yaml.safe_load(convert_legacy(example_yaml)[0])
    edit(doc)
    result = validate_dashboard_text(dump(doc))
    assert result.ok, [str(e) for e in result.errors]
    return result.model


def projection_errors(model):
    with pytest.raises(LegacyProjectionError) as info:
        to_legacy(model)
    return "\n".join(info.value.errors)


def test_projection_refuses_cards_without_a_legacy_equivalent(example_yaml):
    model = converted(example_yaml, lambda d: d["views"][0]["cards"].append({"type": "light", "entity": "light.x"}))
    assert "card type 'light' has no equivalent" in projection_errors(model)


def test_projection_refuses_a_second_singleton_card(example_yaml):
    model = converted(
        example_yaml, lambda d: d["views"][0]["header"].append({"type": "weather", "entity": "weather.b"})
    )
    assert "more than one 'weather' card" in projection_errors(model)


def test_projection_refuses_a_card_in_the_wrong_region(example_yaml):
    def move(doc):
        doc["views"][0]["side"].append({"type": "weather", "entity": "weather.b"})
        doc["views"][0]["header"] = [c for c in doc["views"][0]["header"] if c["type"] != "weather"]

    assert "belongs in 'header'" in projection_errors(converted(example_yaml, move))


def test_projection_refuses_other_views_other_connectors_and_reserved_room_ids(example_yaml):
    assert "view 'extra'" in projection_errors(
        converted(example_yaml, lambda d: d["views"].append({"id": "extra", "title": "E"}))
    )

    def other_connector(doc):
        doc["views"][0]["cards"][1]["light"] = "other/light.x"

    assert "several connectors" in projection_errors(converted(example_yaml, other_connector))

    reserved = validate_dashboard_text(
        "id: w\ntitle: W\ndefaults: {connector: ha}\nviews:\n"
        "  - id: main\n    title: M\n    cards: [{type: room, id: quick, name: Q}]\n"
    ).model
    assert "reserved for a built-in tile" in projection_errors(reserved)

    def untitled(doc):
        doc["views"][1]["cards"].append({"type": "entities", "entities": [{"entity": "sensor.x"}]})

    assert "needs a title" in projection_errors(converted(example_yaml, untitled))


def test_projection_of_a_new_style_document_that_stays_in_the_old_shape():
    text = """
id: wall
title: Haus
defaults: {connector: ha}
views:
  - id: main
    title: Main
    header: [{type: clock}]
    cards:
      - {type: room, id: kitchen, name: Küche, light: light.k}
      - {type: room, id: hall, name: Flur, hidden: true}
"""
    legacy = to_legacy(validate_dashboard_text(text).model)
    assert legacy["tiles"] == ["kitchen"] and [r["id"] for r in legacy["rooms"]] == ["kitchen", "hall"]
    assert parse_config(dump(legacy)).rooms[0].light == "light.k"


def test_differences_name_the_paths_that_changed(example_yaml):
    old = parse_config(example_yaml)
    projected = to_legacy(validate_dashboard_text(convert_legacy(example_yaml)[0]).model)
    broken = copy.deepcopy(projected)
    broken["rooms"][0]["name"] = "Anders"
    broken["admin"]["nodes"][0]["url"] = "https://other.example"
    broken["night"]["brightness"] = 9
    broken["tiles"] = broken["tiles"][:-1]
    found = legacy_differences(old, broken)
    assert "rooms.livingroom.name" in found and "admin.nodes[0].url" in found and "night.brightness" in found
    assert any(d.startswith("tiles (length") for d in found)
    assert legacy_differences(old, {**projected, "rooms": [{"id": "x"}]})[0].startswith("(invalid)")


def test_the_converter_warns_instead_of_losing_data_silently(example_yaml, monkeypatch):
    import app.model.legacy_convert as module

    real = module.to_legacy

    def lossy(model, registry=None):
        out = real(model, registry)
        out["night"]["brightness"] = 200
        return out

    monkeypatch.setattr(module, "to_legacy", lossy)
    _, report = convert_legacy(example_yaml)
    assert "WARNING: not lossless" in report and "night.brightness" in report


def test_converted_documents_validate_with_extra_card_packages(example_yaml):
    package = CardRegistry.from_data(
        {"cards": {"flow": {"schema": {"type": "object", "properties": {}, "additionalProperties": False}}}}
    )
    registry = CardRegistry.builtin().merged_with(package)
    text, report = convert_legacy(example_yaml, registry)
    assert "WARNING" not in report and validate_dashboard_text(text, registry).ok


# ── The private real-world file ──────────────────────────────────────────────


@pytest.mark.skipif(not os.environ.get("EDASH_PRIVATE_YAML"), reason="EDASH_PRIVATE_YAML not set")
def test_private_file_round_trip_is_lossless():
    """Run locally with EDASH_PRIVATE_YAML=<path>. On failure only paths are shown."""
    legacy_text = Path(os.environ["EDASH_PRIVATE_YAML"]).read_text(encoding="utf-8")
    text, report = convert_legacy(legacy_text)
    result = validate_dashboard_text(text)
    assert result.ok, [f"{e.path} [{e.code}]" for e in result.errors]
    differences = legacy_differences(parse_config(legacy_text), to_legacy(result.model))
    assert differences == [], differences
    assert "WARNING" not in report
