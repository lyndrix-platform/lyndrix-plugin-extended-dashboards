"""Dashboard documents: validation with positions, derived sets, client document."""

import json
import textwrap
from pathlib import Path

import pytest

from app.model.card_schema import CardRegistry
from app.model.dashboard import validate_dashboard_data, validate_dashboard_text

WALL = Path(__file__).resolve().parents[1] / "examples" / "dashboard.wall.yaml"

BASE = """\
id: tech
title: Technik
defaults: {connector: ha}
views:
  - id: main
    title: Übersicht
    cards:
      - type: sensor
        entity: sensor.power
"""


def dash(text):
    return validate_dashboard_text(textwrap.dedent(text))


def model_of(text):
    result = dash(text)
    assert result.ok, [str(e) for e in result.errors]
    return result.model


def issues(text):
    result = dash(text)
    assert not result.ok and result.model is None
    return [(e.path, e.code, e.line) for e in result.errors]


def test_minimal_dashboard_and_defaults():
    model = model_of(BASE)
    assert (model.id, model.title, model.icon, model.nav) == ("tech", "Technik", "dashboard", True)
    assert model.layout == {"type": "grid"}
    assert model.default_connector == "ha"
    (card,) = model.cards
    assert (card.type, card.id, card.region, card.view, card.path) == (
        "sensor",
        "sensor-1",
        "cards",
        "main",
        "views[0].cards[0]",
    )
    assert card.entities == ("ha/sensor.power",)
    assert card.config["entity"] == "ha/sensor.power"  # qualified for the browser's store


def test_the_converted_example_is_a_valid_dashboard():
    result = validate_dashboard_text(WALL.read_text(encoding="utf-8"))
    assert result.ok, [str(e) for e in result.errors]
    model = result.model
    assert [v.id for v in model.views] == ["main", "admin"]
    assert {
        "room",
        "all-lights",
        "covers",
        "quick",
        "checks",
        "pipeline",
        "entities",
        "mode-select",
    } <= model.card_types_used
    assert set(model.features) == {"night", "safety", "away", "guests"}


# ── Errors carry path, line, column ──────────────────────────────────────────


def test_errors_have_path_position_message_and_code():
    result = dash("""\
        id: tech
        title: Technik
        defaults: {connector: ha}
        views:
          - id: main
            title: Übersicht
            cards:
              - type: room
                id: kitchen
                name: Küche
                light: sensor.kitchen_temperature
                ligth: light.x
        """)
    by_path = {e.path: e for e in result.errors}
    assert set(by_path) == {"views[0].cards[0].light", "views[0].cards[0].ligth"}
    wrong_domain = by_path["views[0].cards[0].light"]
    assert (wrong_domain.line, wrong_domain.column, wrong_domain.code) == (11, 16, "entity")
    typo = by_path["views[0].cards[0].ligth"]
    assert (typo.line, typo.column, typo.code) == (12, 9, "unknown_key")  # at the key
    assert "did you mean 'light'" in typo.message
    assert set(typo.as_dict()) == {"path", "line", "column", "message", "code"}


def test_all_errors_are_collected_not_just_the_first():
    found = issues("""\
        id: Tech!
        title: ""
        nope: 1
        views:
          - id: main
            title: A
            cards:
              - type: nonsense
              - type: sensor
              - type: light
                entity: light.x
                extra: 1
        """)
    assert {path for path, *_ in found} >= {
        "id",
        "title",
        "nope",
        "views[0].cards[0].type",
        "views[0].cards[1]",
        "views[0].cards[2].extra",
    }


def test_unknown_card_type_names_a_close_match_and_the_known_ones():
    result = dash(BASE.replace("type: sensor", "type: sensr"))
    (error,) = result.errors
    assert error.code == "unknown_type" and (error.line, error.column) == (8, 15)
    assert "did you mean 'sensor'" in error.message and "known:" in error.message


def test_syntax_problems_and_duplicate_keys_come_back_as_errors():
    assert [e.code for e in dash("id: a\nid: b\ntitle: T\nviews: []\n").errors][:1] == ["duplicate_key"]
    assert dash("a: [").errors[0].code == "yaml_syntax"
    assert dash("- 1\n").errors[0].code == "type"
    assert dash("id: a\ntitle: T\nviews: &v []\nx: *v\n").errors[0].code == "unsupported"


def test_hostile_documents_yield_errors_not_exceptions():
    for text in ("", "~", "[]", "id: a\ntitle: b\nviews: 5\n", "id: 1\ntitle: [a]\nviews: [[]]\n", "{" * 40):
        assert not dash(text).ok


def test_error_count_is_capped():
    many = "".join(f"      - type: nonsense{n}\n" for n in range(300))
    result = dash("id: a\ntitle: T\nviews:\n  - id: m\n    title: M\n    cards:\n" + many)
    assert len(result.errors) <= 101 and result.errors[-1].code == "too_many_errors"


def test_views_are_required_and_ids_are_unique():
    assert [(p, c) for p, c, _ in issues("id: a\ntitle: T\nviews: []\n")] == [("views", "required")]
    found = issues("id: a\ntitle: T\nviews:\n  - {id: m, title: M}\n  - {id: m, title: N}\n")
    assert found == [("views[1].id", "duplicate", 5)]
    assert issues("id: a\ntitle: T\n") == [("", "required", 1)]


def test_grid_layout_takes_no_size_and_the_stage_defaults_are_applied():
    assert [p for p, *_ in issues(BASE + "layout: {type: grid, width: 800}\n")] == ["layout.width"]
    assert [p for p, *_ in issues(BASE + "layout: {type: stage, width: 10}\n")] == ["layout.width"]
    model = model_of(BASE + "layout: {type: stage}\n")
    assert model.client_document()["layout"] == {"type": "stage", "width": 1280, "height": 800}
    assert model_of(BASE + "layout: {type: stage, width: 1000, height: 600}\n").layout == {
        "type": "stage",
        "width": 1000,
        "height": 600,
    }


# ── Entities and connectors ──────────────────────────────────────────────────


def test_qualified_and_default_connector_references():
    model = model_of("""\
        id: t
        title: T
        defaults: {connector: ha}
        connectors: {ha: {account: personal}}
        views:
          - id: v
            title: V
            cards:
              - {type: sensor, entity: sensor.a}
              - {type: sensor, entity: checks/binary_sensor.node1_online}
              - {type: sensor, entity: ha/sensor.a}
        """)
    assert [c.entities for c in model.cards] == [
        ("ha/sensor.a",),
        ("checks/binary_sensor.node1_online",),
        ("ha/sensor.a",),
    ]
    assert model.allowed_entities() == {"ha/sensor.a", "checks/binary_sensor.node1_online"}
    assert model.connectors_used == {"ha", "checks"}
    assert model.connectors == {"ha": {"account": "personal"}}


def test_without_a_default_connector_references_need_a_prefix():
    text = BASE.replace("defaults: {connector: ha}\n", "")
    found = dash(text).errors
    assert [(e.path, e.code) for e in found] == [("views[0].cards[0].entity", "entity")] and "no connector" in found[
        0
    ].message
    assert model_of(text.replace("entity: sensor.power", "entity: ha/sensor.power")).connectors_used == {"ha"}


def test_a_declared_connector_without_references_still_counts_as_used():
    model = model_of(BASE + "connectors: {vikunja: {account: personal}}\n")
    assert model.connectors_used == {"ha", "vikunja"}


def test_connector_declarations_are_checked():
    assert [p for p, *_ in issues(BASE + "connectors: {HA: {account: personal}}\n")] == ["connectors.HA"]
    assert [p for p, *_ in issues(BASE + "connectors: {ha: {account: shared}}\n")] == ["connectors.ha.account"]
    assert [p for p, *_ in issues(BASE + "connectors: {ha: {}}\n")] == ["connectors.ha"]
    assert "defaults.connector" in [p for p, *_ in issues(BASE.replace("{connector: ha}", "{connector: Bad}"))]


def test_entity_sets_per_view_and_dashboard_include_features():
    model = model_of("""\
        id: t
        title: T
        defaults: {connector: ha}
        features:
          guests: {wifi: image.qr}
        views:
          - id: main
            title: Main
            header: [{type: weather, entity: weather.home}]
            cards: [{type: sensor, entity: sensor.a}]
          - id: admin
            title: Admin
            cards: [{type: sensor, entity: sensor.secret}]
        """)
    assert model.allowed_entities() == {"ha/weather.home", "ha/sensor.a", "ha/sensor.secret", "ha/image.qr"}
    assert model.allowed_entities(["main"]) == {"ha/weather.home", "ha/sensor.a", "ha/image.qr"}
    assert model.allowed_entities([]) == {"ha/image.qr"}  # features belong to the dashboard, not to a view
    assert model.feature_entities() == {"ha/image.qr"}


def test_entities_of_nested_lists_are_collected_in_document_order():
    model = model_of("""\
        id: t
        title: T
        defaults: {connector: ha}
        views:
          - id: v
            title: V
            cards:
              - type: room
                id: kitchen
                name: Küche
                light: light.kitchen_all
                lights:
                  - {entity: light.k1}
                  - {entity: x/light.k2, name: Two}
                scenes: [{entity: scene.cook, mode: Tag}]
        """)
    assert model.cards[0].entities == ("ha/light.kitchen_all", "ha/light.k1", "x/light.k2", "ha/scene.cook")


# ── Card ids ─────────────────────────────────────────────────────────────────


def test_card_ids_are_generated_from_type_and_position_across_the_regions():
    model = model_of("""\
        id: t
        title: T
        defaults: {connector: ha}
        views:
          - id: v
            title: V
            header: [{type: clock}]
            cards: [{type: sensor, entity: sensor.a}, {type: clock}]
            side: [{type: clock}, {type: timer}]
        """)
    assert [(c.region, c.id) for c in model.cards] == [
        ("header", "clock-1"),
        ("cards", "sensor-2"),
        ("cards", "clock-3"),
        ("side", "clock-4"),
        ("side", "timer-5"),
    ]


def test_a_generated_id_skips_one_that_an_author_took():
    model = model_of("""\
        id: t
        title: T
        views:
          - id: v
            title: V
            cards: [{type: clock, id: clock-2}, {type: clock}, {type: clock}]
        """)
    ids = [c.id for c in model.cards]
    assert ids == ["clock-2", "clock-3", "clock-4"] and len(set(ids)) == 3


def test_generated_ids_are_deterministic():
    assert [c.id for c in model_of(BASE).cards] == [c.id for c in model_of(BASE).cards]


def test_explicit_ids_must_be_unique_per_view_but_may_repeat_across_views():
    two = (
        "id: t\ntitle: T\nviews:\n"
        "  - id: a\n    title: A\n    cards: [{type: clock, id: x}]\n"
        "  - id: b\n    title: B\n    cards: [{type: clock, id: x}]\n"
    )
    assert model_of(two).cards[1].id == "x"
    clash = (
        "id: t\ntitle: T\nviews:\n  - id: a\n    title: A\n    cards: [{type: clock, id: x}, {type: timer, id: x}]\n"
    )
    found = issues(clash)
    assert found == [("views[0].cards[1].id", "duplicate", 6)]
    assert [p for p, *_ in issues(clash.replace("id: x}, {type: timer, id: x", "id: Bad Id}, {type: timer"))] == [
        "views[0].cards[0].id"
    ]


# ── readonly / confirm ───────────────────────────────────────────────────────


def test_the_strictest_readonly_and_confirm_win_per_card():
    model = model_of("""\
        id: t
        title: T
        confirm: true
        views:
          - id: a
            title: A
            readonly: true
            cards: [{type: clock}, {type: clock, readonly: false, confirm: false}]
          - id: b
            title: B
            cards: [{type: clock}, {type: clock, readonly: true}]
        """)
    flags = [(c.view, c.readonly, c.confirm) for c in model.cards]
    # a dashboard-level confirm can't be switched off by a card; a view-level readonly neither
    assert flags == [("a", True, True), ("a", True, True), ("b", False, True), ("b", True, True)]


def test_without_any_rule_nothing_is_restricted():
    assert [(c.readonly, c.confirm) for c in model_of(BASE).cards] == [(False, False)]
    assert issues(BASE + "readonly: yes please\n")[0][:2] == ("readonly", "type")


# ── Access ids and permissions ───────────────────────────────────────────────


@pytest.mark.parametrize("value", ["dash.tech.view", "a", "0-x_y.z", "a" * 64])
def test_valid_local_permission_ids(value):
    model = model_of(BASE + f"access: {{view: {value}}}\n")
    assert model.access_view == value and model.permissions_referenced == {value}


@pytest.mark.parametrize("value", ["plugin:x:dash.view", "Dash.View", ".a", "a b", "a" * 65, "-a", "ä"])
def test_invalid_local_permission_ids(value):
    found = issues(BASE + f'access: {{view: "{value}"}}\n')
    assert found[0][:2] == ("access.view", "pattern")


def test_permission_references_know_where_they_were_written():
    model = model_of(
        BASE.replace("    title: Übersicht\n", "    title: Übersicht\n    access:\n      view: dash.tech.admin\n")
        + "access:\n  view: dash.tech.view\n  control: dash.tech.control\n"
    )
    refs = {r.permission: (r.path, r.line) for r in model.permission_refs}
    assert refs == {
        "dash.tech.view": ("access.view", 13),
        "dash.tech.control": ("access.control", 14),
        "dash.tech.admin": ("views[0].access.view", 8),
    }
    assert model.views[0].access_view == "dash.tech.admin" and model.access_control == "dash.tech.control"


def test_unknown_access_keys_are_errors():
    assert [p for p, *_ in issues(BASE + "access: {edit: x}\n")] == ["access.edit"]


# ── Features ─────────────────────────────────────────────────────────────────


def test_unknown_features_are_errors_and_entities_count():
    found = dash(BASE + "features: {nigth: {}}\n").errors
    assert [(e.path, e.code) for e in found] == [
        ("features.nigth", "unknown_feature")
    ] and "did you mean 'night'" in found[0].message
    model = model_of(BASE + "features: {safety: {openings: [{entity: binary_sensor.door}]}}\n")
    assert model.features["safety"].entities == ("ha/binary_sensor.door",)
    assert model.features["safety"].config["openings"] == [{"entity": "ha/binary_sensor.door"}]


def test_feature_defaults_are_applied():
    cfg = model_of(BASE + "features: {night: {start: '22:30', end: '06:00'}}\n").features["night"].config
    assert (cfg["brightness"], cfg["wake_seconds"]) == (2, 30)


def test_night_rules_span_the_dashboard():
    assert [p for p, *_ in issues(BASE + "features: {night: {start: '22:30'}}\n")] == ["features.night"]
    assert [p for p, *_ in issues(BASE + "features: {night: {start: '25:30', end: '06:00'}}\n")] == [
        "features.night.start"
    ]
    found = dash(BASE + "features: {night: {system_modes: [Schlafen]}}\n").errors
    assert [(e.path, e.code) for e in found] == [("features.night.system_modes", "reference")]
    ok = BASE.replace(
        "    cards:",
        "    header: [{type: mode-select, entity: input_select.mode, options: [{value: Schlafen}]}]\n    cards:",
    )
    assert model_of(ok + "features: {night: {system_modes: [Schlafen]}}\n")
    assert [p for p, *_ in issues(ok + "features: {night: {system_modes: [Party]}}\n")] == [
        "features.night.system_modes"
    ]


def test_smoke_detectors_must_name_a_room_card():
    room = "      - {type: room, id: hall, name: Flur}\n"
    text = BASE + room
    assert model_of(text + "features: {safety: {smoke: [{entity: binary_sensor.s, room: hall}]}}\n")
    found = issues(text + "features: {safety: {smoke: [{entity: binary_sensor.s, room: attic}]}}\n")
    assert [(p, c) for p, c, _ in found] == [("features.safety.smoke[0].room", "reference")]


def test_mode_select_needs_entity_and_options_together_and_unique_values():
    base = BASE.replace("    cards:", "    header:\n      - type: mode-select\n%s    cards:")
    assert [p for p, *_ in issues(base % "        entity: input_select.m\n")] == ["views[0].header[0]"]
    dup = base % "        entity: input_select.m\n        options: [{value: A}, {value: A}]\n"
    assert [p for p, *_ in issues(dup)] == ["views[0].header[0].options"]
    assert [
        p
        for p, *_ in issues(
            base
            % "        modes: [{id: x, label: X, entity: input_boolean.a}, {id: x, label: Y, entity: input_boolean.b}]\n"  # noqa: E501
        )
    ] == ["views[0].header[0].modes"]


def test_attributes_may_not_ask_for_credentials():
    text = (
        BASE.replace("entity: sensor.power", "entity: sensor.power")
        + "      - {type: devices, devices: [{entity: switch.a, attributes: [access_token]}]}\n"
    )
    assert [(p, c) for p, c, _ in issues(text)] == [("views[0].cards[1].devices[0].attributes[0]", "forbidden")]
    assert model_of(text.replace("access_token", "battery_level"))


def test_card_positions_must_stay_inside_the_grid():
    ok = "      - {type: clock, at: {column: 1, row: 1, columns: 12, rows: 2}}\n"
    assert model_of(BASE + ok)
    assert [p for p, *_ in issues(BASE + ok.replace("column: 1", "column: 3"))] == ["views[0].cards[1].at"]
    assert [p for p, *_ in issues(BASE + ok.replace("columns: 12", "columns: 13"))] == ["views[0].cards[1].at.columns"]
    assert [p for p, *_ in issues(BASE + "      - {type: clock, at: {x: 1}}\n")] == ["views[0].cards[1].at.x"]


def test_hidden_cards_still_count_for_entities_and_types():
    model = model_of(BASE + "      - {type: media, hidden: true, players: [{entity: media_player.tv}]}\n")
    assert model.cards[1].hidden and "ha/media_player.tv" in model.allowed_entities()
    assert "media" in model.card_types_used


# ── The registry is passed in ────────────────────────────────────────────────


def test_card_packages_extend_the_registry_per_call():
    package = CardRegistry.from_data(
        {
            "cards": {
                "energy-flow": {
                    "schema": {
                        "type": "object",
                        "properties": {"source": {"type": "string", "x-entity": {"domains": ["sensor"]}}},
                        "required": ["source"],
                        "additionalProperties": False,
                    }
                }
            }
        }
    )
    text = (
        BASE + "      - {type: energy-flow, source: sensor.power_total, at: {column: 1, row: 3, columns: 6, rows: 4}}\n"
    )
    assert not validate_dashboard_text(text).ok  # the built-ins do not know it
    result = validate_dashboard_text(text, CardRegistry.builtin().merged_with(package))
    assert result.ok and result.model.card_types_used == {"sensor", "energy-flow"}
    assert "ha/sensor.power_total" in result.model.allowed_entities()
    bad = validate_dashboard_text(
        text.replace("sensor.power_total", "light.x"), CardRegistry.builtin().merged_with(package)
    )
    assert [e.path for e in bad.errors] == ["views[0].cards[1].source"]


def test_validating_parsed_data_without_positions():
    result = validate_dashboard_data(
        {"id": "a", "title": "T", "views": [{"id": "m", "title": "M", "cards": [{"type": "x"}]}]}
    )
    assert [(e.path, e.line, e.column) for e in result.errors] == [("views[0].cards[0].type", None, None)]


# ── The client document ──────────────────────────────────────────────────────


def test_client_document_is_json_and_has_effective_flags_and_filled_ids():
    model = model_of(WALL.read_text(encoding="utf-8"))
    doc = model.client_document()
    json.dumps(doc)  # serialisable
    assert set(doc) == {
        "id",
        "title",
        "icon",
        "nav",
        "layout",
        "readonly",
        "confirm",
        "defaults",
        "connectors",
        "features",
        "views",
    }
    main = doc["views"][0]
    assert set(main) >= {"id", "title", "readonly", "confirm", "header", "cards", "side"}
    bedroom = next(c for c in main["cards"] if c.get("id") == "bedroom")
    nursery = next(c for c in main["cards"] if c.get("id") == "nursery")
    assert (bedroom["confirm"], bedroom["readonly"]) == (True, False)
    assert (nursery["readonly"], nursery["confirm"]) == (True, False)
    assert all("id" in c and "type" in c for c in main["cards"] + main["header"] + main["side"])
    assert bedroom["light"] == "ha/light.bedroom_all"  # the store key
    assert bedroom["icon"] == "bed"
    assert next(c for c in main["cards"] if c["id"] == "workshop")["icon"] == "construction"
    dining = next(c for c in main["cards"] if c["id"] == "balcony")
    assert dining["icon"] == "deck" and dining["hidden"] is True


def test_client_document_leaves_out_what_only_the_host_may_know():
    model = model_of(WALL.read_text(encoding="utf-8"))
    text = json.dumps(model.client_document())
    assert "https://" not in text and "node1.example" not in text  # check URLs
    admin = model.client_document()["views"][1]
    checks = next(c for c in admin["cards"] if c["type"] == "checks")
    assert [n["name"] for n in checks["nodes"]] == ["Node 1", "Node 2"] and all("url" not in n for n in checks["nodes"])
    pipeline = next(c for c in admin["cards"] if c["type"] == "pipeline")
    assert "projects" not in pipeline and "waiting_label" not in pipeline  # the old client view hid both
    assert '"access"' not in text
    # the model keeps them for the host
    assert model.view("admin").cards[0].config["nodes"][0]["url"].startswith("https://")


def test_client_document_can_leave_out_views_and_has_a_stable_etag():
    model = model_of(WALL.read_text(encoding="utf-8"))
    assert [v["id"] for v in model.client_document(["main"])["views"]] == ["main"]
    assert model.client_etag() == model.client_etag() and len(model.client_etag()) == 32
    assert model.client_etag(["main"]) != model.client_etag()
    other = model_of(WALL.read_text(encoding="utf-8").replace("title: Musterhaus", "title: Anderes Haus"))
    assert other.client_etag() != model.client_etag()


def test_access_rules_do_not_reach_the_client():
    model = model_of(BASE + "access: {view: dash.tech.view}\n")
    assert "dash.tech" not in json.dumps(model.client_document())
