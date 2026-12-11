"""The schema dialect, its checker, entity collection and the card registry."""

import copy

import pytest

from app.model.card_schema import (
    CardRegistry,
    CardsFileError,
    EntityRefError,
    apply_defaults,
    collect_entity_refs,
    parse_entity_ref,
    qualify_entities,
    validate_against_schema,
    vet_schema,
)
from app.model.issues import Issues
from app.model.yaml_source import parse_yaml


def check(schema, value, positions=None):
    issues = Issues(positions)
    validate_against_schema(schema, value, issues)
    return issues.result()


def messages(schema, value):
    return [(i.path, i.code) for i in check(schema, value)]


OBJ = {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": False}

# ── The dialect itself ───────────────────────────────────────────────────────


def test_a_schema_using_every_keyword_is_accepted():
    schema = {
        "title": "t",
        "description": "d",
        "type": "object",
        "properties": {
            "s": {"type": "string", "minLength": 1, "maxLength": 9, "pattern": "^a", "default": "ab"},
            "n": {"type": "number", "minimum": 0, "maximum": 5, "default": 1},
            "i": {"type": "integer", "enum": [1, 2]},
            "b": {"type": "boolean", "const": True},
            "l": {"type": "array", "maxItems": 3, "items": {"$ref": "#/$defs/x"}},
            "e": {"type": "string", "x-entity": {"domains": ["light"]}},
            "es": {"type": "array", "items": {"type": "string"}, "x-entity": True},
            "o": {"oneOf": [{"type": "string"}, {"type": "integer"}]},
        },
        "required": ["s"],
        "additionalProperties": False,
        "$defs": {"x": {"type": "string"}},
    }
    assert vet_schema(schema, "s") == []


@pytest.mark.parametrize(
    ("schema", "fragment"),
    [
        ({"type": "string", "format": "email"}, "keyword 'format'"),
        ({"type": "string", "minItems": 1}, "minItems: only valid with type array"),
        ({"type": "array", "items": {"type": "string"}, "uniqueItems": True}, "keyword 'uniqueItems'"),
        ({"type": "object", "properties": {}, "additionalProperties": True}, "additionalProperties"),
        ({"type": "object", "properties": {}}, "additionalProperties"),
        ({"type": "object", "additionalProperties": False}, "list its 'properties'"),
        ({"type": ["string", "null"]}, "type"),
        ({"type": "float"}, "type"),
        ({"description": "no type"}, "'type' is required"),
        ({"type": "string", "pattern": "("}, "regular expression"),
        ({"type": "string", "pattern": "a" * 300}, "at most"),
        ({"type": "integer", "minLength": 1}, "only valid with type string"),
        ({"type": "string", "minimum": 1}, "only valid with type"),
        ({"type": "string", "maxLength": -1}, "non-negative"),
        ({"type": "string", "enum": []}, "enum"),
        ({"type": "string", "enum": [{"a": 1}]}, "enum"),
        ({"type": "string", "const": [1]}, "const"),
        ({"type": "array"}, "declare its 'items'"),
        ({"type": "string", "x-entity": {"domains": []}}, "x-entity"),
        ({"type": "string", "x-entity": {"domains": ["Light"]}}, "x-entity"),
        ({"type": "string", "x-entity": {"extra": 1}}, "x-entity"),
        ({"type": "string", "x-entity": False}, "x-entity"),
        ({"type": "integer", "x-entity": True}, "x-entity: only valid"),
        ({"type": "array", "items": {"type": "integer"}, "x-entity": True}, "x-entity: only valid"),
        ({"oneOf": [{"type": "string"}]}, "at least two"),
        (
            {
                "type": "object",
                "properties": {"a": {"type": "string"}},
                "additionalProperties": False,
                "required": ["b"],
            },
            "'b' is not a declared",
        ),
        ({"type": "object", "properties": {"a": {"$ref": "http://x/y"}}, "additionalProperties": False}, "$ref"),
        ({"type": "object", "properties": {"a": {"$ref": "#/$defs/none"}}, "additionalProperties": False}, "$ref"),
        (
            {
                "type": "object",
                "properties": {"a": {"$ref": "#/$defs/x", "type": "string"}},
                "additionalProperties": False,
                "$defs": {"x": {"type": "string"}},
            },
            "cannot be combined",
        ),
        (
            {
                "type": "object",
                "properties": {"a": {"type": "object", "properties": {}, "additionalProperties": False, "$defs": {}}},
                "additionalProperties": False,
            },
            "only allowed at the top",
        ),
        ({"type": "string", "default": 5}, "default"),
        ({"type": "integer", "minimum": 3, "default": 1}, "default"),
        ({"type": "string", "unknown": 1, "description": 5}, "keyword 'unknown'"),
        ("string", "must be an object"),
        (
            {"type": "object", "properties": {"bad name!": {"type": "string"}}, "additionalProperties": False},
            "property name",
        ),
    ],
)
def test_the_checker_rejects_anything_outside_the_dialect(schema, fragment):
    errors = vet_schema(schema, "s")
    assert errors and any(fragment in e for e in errors), errors


def test_refs_that_only_point_at_each_other_are_rejected():
    loop = {
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/x"}},
        "additionalProperties": False,
        "$defs": {"x": {"$ref": "#/$defs/y"}, "y": {"oneOf": [{"$ref": "#/$defs/x"}, {"type": "string"}]}},
    }
    assert any("refers to itself" in e for e in vet_schema(loop, "s"))


def test_a_recursive_structure_that_consumes_data_is_fine():
    tree = {
        "type": "object",
        "properties": {"kids": {"type": "array", "items": {"$ref": "#/$defs/node"}}},
        "additionalProperties": False,
        "$defs": {
            "node": {
                "type": "object",
                "properties": {"kids": {"type": "array", "items": {"$ref": "#/$defs/node"}}},
                "additionalProperties": False,
            }
        },
    }
    assert vet_schema(tree, "s") == []
    assert check(tree, {"kids": [{"kids": [{"kids": []}]}]}) == []
    assert messages(tree, {"kids": [{"kids": [{"x": 1}]}]}) == [("kids[0].kids[0].x", "unknown_key")]


def test_schema_size_is_capped():
    wide = {
        "type": "object",
        "properties": {f"p{i}": {"type": "string"} for i in range(2100)},
        "additionalProperties": False,
    }
    assert any("larger than" in e for e in vet_schema(wide, "s"))


# ── Validation semantics ─────────────────────────────────────────────────────


def test_unknown_key_is_reported_at_the_key_with_a_suggestion():
    parsed = parse_yaml("a: x\nbb: 1\n")
    schema = {
        "type": "object",
        "properties": {"a": {"type": "string"}, "bbb": {"type": "string"}},
        "additionalProperties": False,
    }
    (issue,) = check(schema, parsed.data, parsed.positions)
    assert (issue.path, issue.code, issue.line, issue.column) == ("bb", "unknown_key", 2, 1)
    assert "did you mean 'bbb'" in issue.message


def test_required_and_type_errors_carry_value_positions():
    parsed = parse_yaml("o:\n  n: [1]\n")
    schema = {
        "type": "object",
        "properties": {
            "o": {
                "type": "object",
                "properties": {"n": {"type": "string"}, "m": {"type": "string"}},
                "required": ["m"],
                "additionalProperties": False,
            }
        },
        "additionalProperties": False,
    }
    issues = check(schema, parsed.data, parsed.positions)
    assert [(i.path, i.code, i.line) for i in issues] == [("o", "required", 2), ("o.n", "type", 2)]


def test_scalars_constraints():
    s = {"type": "string", "minLength": 2, "maxLength": 3, "pattern": "^[a-z]+$"}
    assert messages(s, "ab") == []
    assert messages(s, "a") == [("", "length")]
    assert messages(s, "abcd") == [("", "length")]
    assert messages(s, "AB") == [("", "pattern")]
    n = {"type": "integer", "minimum": 1, "maximum": 3}
    assert messages(n, 2) == []
    assert messages(n, 0) == [("", "range")]
    assert messages(n, 4) == [("", "range")]
    assert messages(n, 1.5) == [("", "type")]
    assert messages(n, True) == [("", "type")]  # a boolean is not a number
    assert messages({"type": "number"}, 1.5) == []
    assert messages({"type": "number"}, 2) == []
    assert messages({"type": "string"}, 5) == [("", "type")]
    assert messages({"type": "boolean"}, "true") == [("", "type")]
    assert messages({"type": "null"}, None) == []


def test_enum_and_const_do_not_confuse_true_with_one():
    assert messages({"type": "integer", "enum": [1, 2]}, 2) == []
    assert messages({"type": "integer", "enum": [1, 2]}, 3) == [("", "enum")]
    assert messages({"type": "boolean", "const": True}, False) == [("", "const")]
    assert messages({"type": "boolean", "enum": [True]}, True) == []
    assert messages({"type": "string", "const": "x"}, "y") == [("", "const")]


def test_arrays():
    s = {"type": "array", "maxItems": 2, "items": {"type": "integer"}}
    assert messages(s, [1, 2]) == []
    assert messages(s, [1, 2, 3]) == [("", "max_items")]
    assert messages(s, [1, "x"]) == [("[1]", "type")]


def test_one_of_picks_exactly_one_form():
    s = {
        "oneOf": [
            {"type": "string"},
            {
                "type": "object",
                "properties": {"x": {"type": "integer"}},
                "required": ["x"],
                "additionalProperties": False,
            },
        ]
    }
    assert messages(s, "a") == []
    assert messages(s, {"x": 1}) == []
    # one form fits the kind of value: its problems are reported precisely
    assert messages(s, {"x": "no"}) == [("x", "type")]
    assert messages(s, {}) == [("", "required")]
    # no form fits the kind at all
    assert messages(s, 5) == [("", "one_of")]
    both = {"oneOf": [{"type": "integer"}, {"type": "number"}]}
    assert messages(both, 1) == [("", "one_of")]  # matches both → ambiguous
    assert messages(both, 1.5) == []


def test_refs_resolve_inside_the_document():
    s = {
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/n"}},
        "additionalProperties": False,
        "$defs": {"n": {"type": "integer", "minimum": 5}},
    }
    assert messages(s, {"a": 6}) == []
    assert messages(s, {"a": 1}) == [("a", "range")]


def test_problem_collection_is_capped():
    s = {"type": "array", "items": {"type": "integer"}}
    issues = Issues(limit=5)
    validate_against_schema(s, ["x"] * 50, issues)
    result = issues.result()
    assert len(result) == 6 and result[-1].code == "too_many_errors"


# ── Entities ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "default", "domains", "expected"),
    [
        ("light.kitchen", "ha", None, ("ha", "light.kitchen")),
        ("checks/binary_sensor.node1_online", "ha", None, ("checks", "binary_sensor.node1_online")),
        ("ha/light.kitchen", None, ["light", "switch"], ("ha", "light.kitchen")),
        ("switch.a1", "x", ["light", "switch"], ("x", "switch.a1")),
    ],
)
def test_entity_reference_syntax(raw, default, domains, expected):
    assert parse_entity_ref(raw, default, domains) == expected


@pytest.mark.parametrize(
    ("raw", "default", "domains", "fragment"),
    [
        ("Light.Kitchen", "ha", None, "not an entity id"),
        ("light.", "ha", None, "not an entity id"),
        ("light", "ha", None, "not an entity id"),
        ("a/b/light.x", "ha", None, "not an entity id"),
        ("ha/light.kitchen main", "ha", None, "not an entity id"),
        ("HA/light.x", "ha", None, "not a connector name"),
        ("/light.x", "ha", None, "not a connector name"),
        ("light.kitchen", None, None, "no connector"),
        ("sensor.x", "ha", ["light"], "must be a light"),
        ("sensor.x", "ha", ["light", "switch"], "light or switch"),
        (5, "ha", None, "must be text"),
        ("light." + "x" * 300, "ha", None, "longer than"),
    ],
)
def test_entity_reference_errors(raw, default, domains, fragment):
    with pytest.raises(EntityRefError, match=fragment):
        parse_entity_ref(raw, default, domains)


ENTITY_SCHEMA = {
    "type": "object",
    "properties": {
        "one": {"type": "string", "x-entity": {"domains": ["light"]}},
        "many": {"type": "array", "items": {"type": "string"}, "x-entity": True},
        "text": {"type": "string"},
        "rows": {"type": "array", "items": {"$ref": "#/$defs/row"}},
        "either": {
            "oneOf": [
                {"type": "string", "x-entity": True},
                {
                    "type": "object",
                    "properties": {"entity": {"type": "string", "x-entity": True}},
                    "additionalProperties": False,
                },
            ]
        },
    },
    "additionalProperties": False,
    "$defs": {
        "row": {
            "type": "object",
            "properties": {"entity": {"type": "string", "x-entity": {"domains": ["sensor"]}}},
            "additionalProperties": False,
        }
    },
}


def collect(config, default="ha"):
    issues = Issues()
    refs = collect_entity_refs(ENTITY_SCHEMA, config, issues=issues, default_connector=default)
    return refs, issues.result()


def test_entities_are_collected_from_every_place_and_qualified():
    config = {
        "one": "light.a",
        "many": ["switch.b", "x/switch.c"],
        "text": "light.not_an_entity_field",
        "rows": [{"entity": "sensor.d"}, {"entity": "y/sensor.e"}],
        "either": {"entity": "fan.f"},
    }
    refs, problems = collect(config)
    assert problems == []
    assert [r.qualified for r in refs] == [
        "ha/light.a",
        "ha/switch.b",
        "x/switch.c",
        "ha/sensor.d",
        "y/sensor.e",
        "ha/fan.f",
    ]
    assert [r.domain for r in refs][:2] == ["light", "switch"]
    assert [r.path for r in refs][1] == ("many", 0)
    assert [r.path for r in refs][3] == ("rows", 0, "entity")
    assert collect({"either": "fan.g"})[0][0].qualified == "ha/fan.g"


def test_entity_problems_are_reported_where_they_are_written():
    config = {"one": "sensor.a", "many": ["light.ok", "Light.Bad"], "rows": [{"entity": "light.x"}]}
    _, problems = collect(config)
    assert [(p.path, p.code) for p in problems] == [
        ("one", "entity"),
        ("many[1]", "entity"),
        ("rows[0].entity", "entity"),
    ]
    assert "must be a light" in problems[0].message


def test_unprefixed_reference_without_a_default_connector_is_an_error():
    refs, problems = collect({"one": "light.a", "many": ["ha/light.b"]}, default=None)
    assert [r.qualified for r in refs] == ["ha/light.b"]
    assert [(p.path, "no connector" in p.message) for p in problems] == [("one", True)]


def test_qualify_and_defaults_leave_invalid_values_alone():
    schema = {
        "type": "object",
        "properties": {
            "e": {"type": "string", "x-entity": True},
            "n": {"type": "integer", "default": 7},
            "o": {
                "type": "object",
                "properties": {"k": {"type": "string", "default": "v"}},
                "additionalProperties": False,
            },
        },
        "additionalProperties": False,
    }
    assert qualify_entities(schema, {"e": "light.a"}, default_connector="ha") == {"e": "ha/light.a"}
    assert qualify_entities(schema, {"e": "BAD"}, default_connector="ha") == {"e": "BAD"}
    out = apply_defaults(schema, {"o": {}})
    assert out == {"o": {"k": "v"}, "n": 7}
    original = {"o": {}}
    apply_defaults(schema, original)
    assert original == {"o": {}}  # a copy


# ── The registry ─────────────────────────────────────────────────────────────

GOOD_CARD = {
    "title": "Flow",
    "description": "d",
    "schema": {
        "type": "object",
        "properties": {"source": {"type": "string", "x-entity": {"domains": ["sensor"]}}},
        "required": ["source"],
        "additionalProperties": False,
    },
    "attributes": ["power"],
}


def test_registry_reads_a_card_file_and_merges_packages():
    base = CardRegistry.from_data({"cards": {"flow": GOOD_CARD}})
    assert base.cards["flow"].attributes == ("power",)
    # the card's schema is merged with the common keys
    config_schema = base.cards["flow"].config_schema
    assert {"type", "id", "name", "readonly", "confirm", "hidden", "at", "source"} <= set(config_schema["properties"])
    assert config_schema["required"] == ["source"]
    merged = base.merged_with(
        CardRegistry.from_data({"cards": {"other": GOOD_CARD}, "features": {"f": {"schema": GOOD_CARD["schema"]}}})
    )
    assert sorted(merged.cards) == ["flow", "other"] and sorted(merged.features) == ["f"]
    with pytest.raises(CardsFileError, match="defined twice: flow"):
        base.merged_with(base)


def test_registry_lists_every_problem_of_a_bad_file():
    bad = {
        "cards": {
            "Bad Name": GOOD_CARD,
            "a": {"schema": {"type": "string"}},
            "b": {
                "schema": {
                    "type": "object",
                    "properties": {"readonly": {"type": "string"}},
                    "additionalProperties": False,
                }
            },
            "c": {"schema": {"type": "object", "properties": {}, "additionalProperties": False, "format": "x"}},
            "d": {"schema": GOOD_CARD["schema"], "attributes": ["Not-Valid"], "extra": 1},
            "e": {},
        },
        "stuff": {},
    }
    with pytest.raises(CardsFileError) as info:
        CardRegistry.from_data(bad)
    text = "\n".join(info.value.errors)
    for fragment in (
        "stuff",
        "type name",
        "cards.a.schema",
        "common card key",
        "format",
        "attributes",
        "cards.d.extra",
        "'schema' is missing",
    ):
        assert fragment in text, fragment


def test_a_card_may_tighten_id_and_name():
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string", "minLength": 3}},
        "required": ["id", "name"],
        "additionalProperties": False,
    }
    registry = CardRegistry.from_data({"cards": {"x": {"schema": schema}}})
    merged = registry.cards["x"].config_schema
    assert merged["properties"]["name"]["minLength"] == 3
    assert merged["properties"]["id"]["pattern"]


def test_a_feature_schema_is_a_plain_object_schema():
    with pytest.raises(CardsFileError, match="object schema"):
        CardRegistry.from_data({"features": {"f": {"schema": {"type": "string"}}}})


def test_builtin_registry_loads_and_is_cached():
    registry = CardRegistry.builtin()
    assert registry is CardRegistry.builtin()
    assert {
        "room",
        "all-lights",
        "covers",
        "quick",
        "light",
        "entities",
        "sensor",
        "media",
        "timer",
        "calendar",
        "tasks",
        "energy",
        "devices",
        "vacuum",
        "checks",
        "pipeline",
        "notices",
        "jarvis",
        "pin",
        "clock",
        "weather",
        "people",
        "mode-select",
    } <= set(registry.cards)
    assert set(registry.features) == {"night", "safety", "away", "guests"}


def test_builtin_schemas_are_closed_and_vetted_independently():
    registry = CardRegistry.builtin()
    for name, card in registry.cards.items():
        assert vet_schema(copy.deepcopy(card.schema), name, extra_properties=frozenset({"id", "name"})) == [], name
        assert card.config_schema["additionalProperties"] is False
