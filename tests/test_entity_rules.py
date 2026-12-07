"""What the server enforces from the schema: control rules, attributes,
server-only fields and minItems."""

import json
import os
import textwrap
from pathlib import Path

import pytest

from app.model.card_schema import CardRegistry, validate_against_schema, vet_schema
from app.model.catalog import DOMAIN_ACTIONS, domain_of
from app.model.config import parse_config
from app.model.dashboard import validate_dashboard_text
from app.model.issues import Issues
from app.model.legacy_convert import convert_legacy


def obj(props, required=()):
    schema = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


def strings(**kw):
    return {"type": "array", "items": {"type": "string"}, **kw}


ITEM = obj(
    {
        "entity": {"type": "string", "x-entity": {"control": True}},
        "actions": strings(),
        "attributes": strings(),
    },
    ["entity"],
)

# A card package: nothing here is a built-in.
PACKAGE = CardRegistry.from_data(
    {
        "cards": {
            "box": {
                "attributes": ["battery_level"],
                "schema": obj(
                    {
                        "all": {"type": "string", "x-entity": {"control": True}},
                        "pick": {"type": "string", "x-entity": {"control": ["turn_on", "turn_off"]}},
                        "show": {"type": "string", "x-entity": True},
                        "shows": {"type": "array", "items": {"type": "string"}, "x-entity": {"domains": ["sensor"]}},
                        "items": {"type": "array", "items": ITEM},
                        "secret": {"type": "string", "x-server-only": True},
                        "inner": {
                            "type": "array",
                            "items": obj(
                                {"label": {"type": "string"}, "token": {"type": "string", "x-server-only": True}}
                            ),
                        },
                    }
                ),
            }
        },
        "features": {
            "watch": {
                "schema": obj(
                    {
                        "target": {"type": "string", "x-entity": {"control": True}},
                        "key": {"type": "string", "x-server-only": True},
                    }
                )
            }
        },
    }
)
REGISTRY = CardRegistry.builtin().merged_with(PACKAGE)


def dashboard(cards, *, head="", views=None):
    """A dashboard document with ``cards`` (YAML lines) in one view; ``views`` replaces the whole list."""
    body = views or "views:\n  - id: v\n    title: V\n    cards:\n" + textwrap.indent(textwrap.dedent(cards), "      ")
    return f"id: d\ntitle: D\ndefaults: {{connector: ha}}\n{head}{body}"


def model(text):
    result = validate_dashboard_text(text, REGISTRY)
    assert result.ok, [str(e) for e in result.errors]
    return result.model


def rule(m, entity="ha/switch.a"):
    return m.entity_rules().get(entity)


# ── control ──────────────────────────────────────────────────────────────────


def test_display_only_is_the_default():
    m = model(dashboard("- {type: box, show: sensor.a, shows: [sensor.b]}\n- {type: sensor, entity: sensor.c}\n"))
    assert m.entity_rules() == {}
    assert m.allowed_entities() == {"ha/sensor.a", "ha/sensor.b", "ha/sensor.c"}  # visible, never switchable


def test_a_schema_without_control_yields_no_rule():
    package = CardRegistry.from_data(
        {"cards": {"plain": {"schema": obj({"e": {"type": "string", "x-entity": {"domains": ["switch"]}}})}}}
    )
    m = validate_dashboard_text(dashboard("- {type: plain, e: switch.a}\n"), package).model
    assert m.entity_rules() == {}


def test_control_true_means_whatever_the_connector_declares():
    r = rule(model(dashboard("- {type: box, all: switch.a}\n")))
    assert (r.actions, r.readonly, r.confirm, r.views, r.cards) == (None, False, False, {"v"}, ("v/box-1",))


def test_a_control_list_names_at_most_these_actions():
    assert rule(model(dashboard("- {type: box, pick: switch.a}\n"))).actions == {"turn_on", "turn_off"}


def test_sibling_actions_narrow_and_never_widen():
    def actions(sibling):
        text = dashboard(f"- type: box\n  items: [{{entity: switch.a, actions: {sibling}}}]\n")
        return rule(model(text)).actions

    assert actions("[turn_on]") == {"turn_on"}  # narrows "everything"
    assert actions("[]") == frozenset()
    # a list in the schema plus a sibling: the intersection, so a sibling can't add actions
    package = CardRegistry.from_data(
        {
            "cards": {
                "n": {
                    "schema": obj(
                        {
                            "rows": {
                                "type": "array",
                                "items": obj(
                                    {
                                        "entity": {"type": "string", "x-entity": {"control": ["turn_on", "turn_off"]}},
                                        "actions": strings(),
                                    }
                                ),
                            }
                        }
                    )
                }
            }
        }
    )
    m = validate_dashboard_text(
        dashboard("- {type: n, rows: [{entity: switch.a, actions: [turn_off, toggle]}]}\n"), package
    ).model
    assert m.entity_rules()["ha/switch.a"].actions == {"turn_off"}


def test_the_sibling_must_be_beside_the_reference_not_elsewhere():
    # `actions` of another object does not narrow this one
    text = dashboard("- type: box\n  all: switch.a\n  items: [{entity: switch.b, actions: [toggle]}]\n")
    m = model(text)
    assert m.entity_rules()["ha/switch.a"].actions is None
    assert m.entity_rules()["ha/switch.b"].actions == {"toggle"}


def test_restrictions_intersect_across_every_controllable_occurrence():
    text = dashboard("""\
        - type: box
          items: [{entity: switch.a, actions: [turn_on, turn_off, toggle]}]
        - type: box
          items: [{entity: switch.a, actions: [turn_off, toggle, open]}]
        - type: box
          all: switch.a
        """)
    r = rule(model(text))
    assert r.actions == {"turn_off", "toggle"}  # the third, unrestricted occurrence widens nothing
    assert r.cards == ("v/box-1", "v/box-2", "v/box-3")


def test_one_unrestricted_occurrence_alone_leaves_the_actions_open():
    assert rule(model(dashboard("- {type: box, all: switch.a}\n- {type: box, all: switch.a}\n"))).actions is None


def test_display_only_occurrences_restrict_nothing():
    text = dashboard("""\
        - {type: box, show: switch.a, readonly: true, confirm: true}
        - {type: box, all: switch.a}
        """)
    r = rule(model(text))
    assert (r.readonly, r.confirm, r.views, r.cards) == (False, False, {"v"}, ("v/box-2",))


def test_readonly_and_confirm_come_from_card_view_and_dashboard():
    views = """\
views:
  - id: a
    title: A
    cards: [{type: box, all: switch.a}]
  - id: b
    title: B
    readonly: true
    cards: [{type: box, pick: switch.b}]
  - id: c
    title: C
    cards: [{type: box, all: switch.c, confirm: true}, {type: box, all: switch.d}]
"""
    m = model(dashboard("", views=views))
    flags = {e.split(".")[1]: (r.readonly, r.confirm) for e, r in m.entity_rules().items()}
    assert flags == {"a": (False, False), "b": (True, False), "c": (False, True), "d": (False, False)}
    m = model(dashboard("", views=views, head="confirm: true\n"))
    assert {r.confirm for r in m.entity_rules().values()} == {True}
    m = model(dashboard("", views=views, head="readonly: true\n"))
    assert {r.readonly for r in m.entity_rules().values()} == {True}


def test_a_restriction_anywhere_applies_even_to_views_the_user_cannot_see():
    views = """\
views:
  - id: open
    title: O
    cards: [{type: box, all: switch.a}]
  - id: locked
    title: L
    access: {view: dash.locked}
    readonly: true
    cards: [{type: box, all: switch.a}]
"""
    r = rule(model(dashboard("", views=views)))
    assert r.readonly and r.views == {"open", "locked"}  # the host intersects `views` with what the user may control


def test_features_are_never_controllable():
    m = model(dashboard("- {type: sensor, entity: sensor.a}\n", head="features: {watch: {target: switch.a}}\n"))
    assert m.entity_rules() == {}
    assert "ha/switch.a" in m.allowed_entities() and m.features["watch"].uses[0].control is False
    # also for the built-ins: the away sequence is run by the host, not chosen by the browser
    away = model(
        dashboard(
            "- {type: sensor, entity: sensor.a}\n",
            head="features: {away: {steps: [{entity: light.x, action: turn_off}]}}\n",
        )
    )
    assert away.entity_rules() == {}


# ── the built-in schemas reproduce the old rules ─────────────────────────────


def unqualified(entity):
    return entity.split("/", 1)[1]


def compare_with_old(legacy_text):
    """Counts of differences between the old rules and the new ones, nothing else."""
    old = parse_config(legacy_text)
    m = validate_dashboard_text(convert_legacy(legacy_text)[0]).model
    rules = {unqualified(e): r for e, r in m.entity_rules().items()}
    old_rules = old.action_rules()
    problems = {}
    if set(rules) != set(old_rules):
        problems["entity set"] = len(set(rules) ^ set(old_rules))
    wrong = {"actions": 0, "readonly": 0, "confirm": 0}
    for entity in set(rules) & set(old_rules):
        new, was = rules[entity], old_rules[entity]
        available = frozenset(DOMAIN_ACTIONS[domain_of(entity)])
        if was.actions != (available if new.actions is None else new.actions & available):
            wrong["actions"] += 1
        wrong["readonly"] += was.readonly != new.readonly
        wrong["confirm"] += was.confirm != new.confirm
    problems.update({k: v for k, v in wrong.items() if v})
    extra = {unqualified(e): a for e, a in m.entity_attributes(include_card_attributes=False).items()}
    if extra != old.extra_attributes():
        problems["extra attributes"] = len(set(extra.items()) ^ set(old.extra_attributes().items()))
    return problems, len(rules)


def test_example_rules_equal_the_old_action_rules(example_yaml):
    problems, count = compare_with_old(example_yaml)
    assert problems == {} and count > 30


def test_example_rules_in_detail(example_yaml):
    rules = validate_dashboard_text(convert_legacy(example_yaml)[0]).model.entity_rules()
    assert rules["ha/input_select.house_mode"].actions == {"select_option"}
    assert rules["ha/input_boolean.livingroom_auto_light"].actions == {"turn_on", "turn_off"}
    assert rules["ha/light.bedroom_bedside"].actions == {"turn_on", "turn_off"}  # the old per-entity `actions`
    assert rules["ha/light.bedroom_ceiling"].confirm and not rules["ha/light.bedroom_ceiling"].readonly
    assert rules["ha/light.nursery_night_light"].readonly
    display_only = (
        "sensor.livingroom_temperature",
        "binary_sensor.front_door",
        "weather.musterhaus",
        "person.alex",
        "image.guest_wifi_qr",
        "alarm_control_panel.musterhaus",
        "todo.family",
        "calendar.family",
    )
    for name in display_only:
        assert f"ha/{name}" not in rules
    # the away steps run from the configuration; light.tv_backlight is on the strip as a device
    assert "ha/media_player.office_pc" in rules  # a media player of the Medien popup


def test_extra_attributes_of_the_old_model_are_carried(example_yaml):
    text = example_yaml.replace(
        "{ entity: light.livingroom_ceiling, name: Deckenlampe, icon: lightbulb }",
        "{ entity: light.livingroom_ceiling, name: Deckenlampe, icon: lightbulb, attributes: [effect] }",
    ).replace(
        "{ entity: binary_sensor.front_door, name: Haustür }",
        "{ entity: binary_sensor.front_door, name: Haustür, attributes: [battery] }",
    )
    assert "attributes: [effect]" in text
    old = parse_config(text)
    m = validate_dashboard_text(convert_legacy(text)[0]).model
    assert m.entity_attributes(include_card_attributes=False)["ha/light.livingroom_ceiling"] == ("effect",)
    assert {
        unqualified(e): a for e, a in m.entity_attributes(include_card_attributes=False).items()
    } == old.extra_attributes()
    assert compare_with_old(text)[0] == {}
    # with the card types' attributes (cards.json) the room's lights also get the light attributes
    full = m.entity_attributes()["ha/light.livingroom_ceiling"]
    assert set(full) >= {"effect", "brightness", "rgb_color"}


@pytest.mark.skipif(not os.environ.get("EDASH_PRIVATE_YAML"), reason="EDASH_PRIVATE_YAML not set")
def test_private_file_rules_equal_the_old_rules():
    problems, count = compare_with_old(Path(os.environ["EDASH_PRIVATE_YAML"]).read_text(encoding="utf-8"))
    assert problems == {} and count > 0, (problems, count)  # counts only


# ── attributes ───────────────────────────────────────────────────────────────


def test_entity_attributes_union_card_type_and_sibling_lists_minus_forbidden():
    text = dashboard("""\
        - type: box
          show: sensor.a
          items: [{entity: switch.a, attributes: [effect]}]
        - {type: box, all: switch.a}
        """)
    m = model(text)
    assert m.entity_attributes() == {
        "ha/sensor.a": ("battery_level",),
        "ha/switch.a": ("battery_level", "effect"),  # the validator already refuses forbidden names (token)
    }
    assert m.entity_attributes(include_card_attributes=False) == {"ha/switch.a": ("effect",)}


def test_entity_attributes_follow_the_views_and_include_features():
    views = """\
views:
  - id: a
    title: A
    cards: [{type: box, show: sensor.a}]
  - id: b
    title: B
    cards: [{type: box, show: sensor.b}]
"""
    m = model(dashboard("", views=views))
    assert set(m.entity_attributes(["a"])) == {"ha/sensor.a"}
    assert m.entity_attributes([]) == {}
    package = CardRegistry.from_data(
        {"features": {"f": {"schema": obj({"list": {"type": "array", "items": ITEM}})}}, "cards": PACKAGE.cards and {}}
    )
    reg = REGISTRY.merged_with(package)
    result = validate_dashboard_text(
        dashboard("", views=views, head="features: {f: {list: [{entity: sensor.f, attributes: [x]}]}}\n"), reg
    )
    assert result.model.entity_attributes([]) == {"ha/sensor.f": ("x",)}


# ── x-server-only ────────────────────────────────────────────────────────────


def test_server_only_fields_are_validated_but_not_sent():
    text = dashboard(
        "- type: box\n  secret: hush\n  inner: [{label: a, token: t1}, {label: b}]\n",
        head="features: {watch: {target: switch.a, key: k}}\n",
    )
    m = model(text)
    card = m.cards[0]
    assert card.config["secret"] == "hush" and card.config["inner"][0]["token"] == "t1"  # the host keeps them
    sent = m.client_document()
    assert sent["views"][0]["cards"][0]["inner"] == [{"label": "a"}, {"label": "b"}]
    assert "secret" not in sent["views"][0]["cards"][0] and sent["features"]["watch"] == {"target": "ha/switch.a"}
    assert "hush" not in json.dumps(sent) and "t1" not in json.dumps(sent) and '"k"' not in json.dumps(sent)
    bad = validate_dashboard_text(dashboard("- {type: box, secret: [1]}\n"), REGISTRY)
    assert [e.path for e in bad.errors] == ["views[0].cards[0].secret"]  # still validated


def test_builtin_server_only_fields_match_what_the_old_client_view_hid(example_yaml):
    sent = json.dumps(validate_dashboard_text(convert_legacy(example_yaml)[0]).model.client_document())
    old_hidden = ["https://node1.example", "https://ha.example", "jarvis:wartet", '"project"', '"review"']
    assert not any(h in sent for h in old_hidden)
    assert "Node 1" in sent  # names stay


def test_server_only_can_sit_on_a_referenced_definition():
    package = CardRegistry.from_data(
        {
            "cards": {
                "d": {
                    "schema": {
                        **obj({"a": {"$ref": "#/$defs/hidden"}, "b": {"$ref": "#/$defs/shown"}}),
                        "$defs": {"hidden": {"type": "string", "x-server-only": True}, "shown": {"type": "string"}},
                    }
                }
            }
        }
    )
    m = validate_dashboard_text(dashboard("- {type: d, a: x, b: y}\n"), package).model
    assert m.client_document()["views"][0]["cards"][0]["b"] == "y"
    assert "a" not in m.client_document()["views"][0]["cards"][0]


# ── the dialect checks ───────────────────────────────────────────────────────


def test_dialect_accepts_control_server_only_and_min_items():
    schema = obj(
        {
            "e": {"type": "string", "x-entity": {"domains": ["light"], "control": ["turn_on"]}},
            "f": {"type": "string", "x-entity": {"control": True}},
            "l": {"type": "array", "minItems": 1, "maxItems": 3, "items": {"type": "string"}},
            "s": {"type": "string", "x-server-only": True},
        }
    )
    assert vet_schema(schema, "s") == []


@pytest.mark.parametrize(
    ("node", "fragment"),
    [
        ({"type": "string", "x-entity": {"control": False}}, "control must be"),
        ({"type": "string", "x-entity": {"control": []}}, "control must be"),
        ({"type": "string", "x-entity": {"control": ["Turn On"]}}, "control must be"),
        ({"type": "string", "x-entity": {"control": [f"a{i}" for i in range(33)]}}, "control must be"),
        ({"type": "string", "x-entity": {"control": "turn_on"}}, "control must be"),
        ({"type": "string", "x-entity": {}}, "x-entity"),
        ({"type": "string", "x-entity": {"scope": 1}}, "x-entity"),
        ({"type": "string", "x-entity": True, "x-server-only": True}, "cannot be an x-entity field"),
        ({"type": "string", "x-server-only": False}, "must be true"),
        ({"type": "array", "minItems": 5, "maxItems": 2, "items": {"type": "string"}}, "larger than maxItems"),
        ({"type": "array", "minItems": -1, "items": {"type": "string"}}, "non-negative"),
    ],
)
def test_dialect_rejects_bad_markers(node, fragment):
    schema = obj({"p": node})
    errors = vet_schema(schema, "s")
    assert any(fragment in e for e in errors), errors


def test_server_only_is_for_properties_not_items_or_roots():
    assert any("only valid on a property" in e for e in vet_schema({**obj({}), "x-server-only": True}, "s"))
    items = obj({"l": {"type": "array", "items": {"type": "string", "x-server-only": True}}})
    assert any("only valid on a property" in e for e in vet_schema(items, "s"))


@pytest.mark.parametrize("name", ["actions", "attributes"])
@pytest.mark.parametrize(
    "bad",
    [
        {"type": "string"},
        {"type": "array", "items": {"type": "integer"}},
        {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
    ],
)
def test_sibling_actions_and_attributes_must_be_arrays_of_strings(name, bad):
    schema = obj({"entity": {"type": "string", "x-entity": {"control": True}}, name: bad})
    assert any("must be an array of strings" in e for e in vet_schema(schema, "s")), name
    ok = obj({"entity": {"type": "string", "x-entity": {"control": True}}, name: strings()})
    assert vet_schema(ok, "s") == []
    # without an entity field next to them the names mean nothing special
    assert vet_schema(obj({name: bad}), "s") == []


def test_min_items_is_validated():
    schema = {"type": "array", "minItems": 2, "items": {"type": "string"}}
    issues = Issues()
    validate_against_schema(schema, ["a"], issues)
    assert [(i.code, i.path) for i in issues.result()] == [("min_items", "")]
    issues = Issues()
    validate_against_schema(schema, ["a", "b"], issues)
    assert not issues


def test_builtin_min_items_rules_are_back():
    base = "- type: mode-select\n  entity: input_select.m\n  options: []\n"
    found = validate_dashboard_text(dashboard(base)).errors
    assert [(e.path, e.code) for e in found] == [("views[0].cards[0].options", "min_items")]
    away = validate_dashboard_text(dashboard("- {type: clock}\n", head="features: {away: {steps: []}}\n")).errors
    assert [e.code for e in away] == ["min_items"]
    pipe = validate_dashboard_text(dashboard("- {type: pipeline, projects: []}\n")).errors
    assert [e.code for e in pipe] == ["min_items"]
    # and the legacy validator rejects the same documents, so conversion never meets them


def test_strip_fails_closed_when_the_value_is_nested_too_deep_to_inspect():
    """A recursive schema can describe values deeper than the walker follows;
    below that point nothing is forwarded rather than forwarded unchecked."""
    from app.model.card_schema import MAX_SCHEMA_DEPTH, strip_server_only

    schema = {
        "type": "object",
        "properties": {"secret": {"type": "string", "x-server-only": True}, "child": {"$ref": "#/$defs/node"}},
        "additionalProperties": False,
        "$defs": {
            "node": {
                "type": "object",
                "properties": {
                    "secret": {"type": "string", "x-server-only": True},
                    "child": {"$ref": "#/$defs/node"},
                },
                "additionalProperties": False,
            }
        },
    }
    value: dict = {"secret": "s"}
    for _ in range(4 * MAX_SCHEMA_DEPTH + 8):
        value = {"secret": "s", "child": value}

    assert '"secret"' not in json.dumps(strip_server_only(schema, value))
