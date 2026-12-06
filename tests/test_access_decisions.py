"""Rights per dashboard: the decisions (rules 1–8 of docs/rechte.md)."""

import dataclasses
import itertools
import json
import textwrap
from types import SimpleNamespace

import pytest

from app.logic.access import (
    ERROR_CODES,
    AccessDenied,
    decide,
    require_control,
    require_entity,
    require_feature_control,
    require_view,
    require_visible,
    restrict_document,
    split_entity,
    visible_dashboards,
)
from app.model.card_schema import CardRegistry
from app.model.dashboard import REGIONS, validate_dashboard_text

PREFIX = "plugin:lyndrix.plugin.extended_dashboards:"
READ, WRITE, MANAGE = "api:read", "api:write", "config:manage"


def obj(props):
    return {"type": "object", "properties": props, "additionalProperties": False}


PACKAGE = CardRegistry.from_data(
    {
        "cards": {
            "box": {
                "schema": obj(
                    {
                        "all": {"type": "string", "x-entity": {"control": True}},
                        "pick": {"type": "string", "x-entity": {"control": ["turn_on", "turn_off"]}},
                        "show": {"type": "string", "x-entity": True},
                        "attributes": {"type": "array", "items": {"type": "string"}},
                    }
                )
            }
        },
        "features": {"watch": {"schema": obj({"target": {"type": "string", "x-entity": {"control": True}}})}},
    }
)
REGISTRY = CardRegistry.builtin().merged_with(PACKAGE)


def model(text):
    result = validate_dashboard_text(textwrap.dedent(text), REGISTRY)
    assert result.ok, [str(e) for e in result.errors]
    return result.model


def checker(*held):
    full = {PREFIX + p for p in held}
    return lambda permission: permission in full


def access(view=None, control=None):
    parts = [f"{k}: {v}" for k, v in (("view", view), ("control", control)) if v]
    return f"access: {{{', '.join(parts)}}}" if parts else ""


# ── Rules 1–3: entry ticket, dashboard and view visibility ───────────────────


def two_views(dash_view):
    return model(f"""
        id: d
        title: D
        {access(dash_view)}
        defaults: {{connector: ha}}
        views:
          - id: pub
            title: Pub
            cards: [{{type: box, show: sensor.pub}}]
          - id: sec
            title: Sec
            access: {{view: v.sec}}
            cards: [{{type: box, show: sensor.sec}}]
        """)


@pytest.mark.parametrize(
    ("dash_view", "held", "expected"),
    [
        (None, (), None),
        (None, (READ,), ("pub",)),
        (None, (READ, "v.sec"), ("pub", "sec")),
        (None, (READ, MANAGE), ("pub", "sec")),
        (None, ("v.sec",), None),  # rule 1: no entry ticket
        (None, (MANAGE,), None),  # manage does not replace the entry ticket
        (None, (WRITE,), None),
        ("d.view", (READ,), None),
        ("d.view", (READ, "d.view"), ("pub",)),
        ("d.view", (READ, "d.view", "v.sec"), ("pub", "sec")),
        ("d.view", (READ, "v.sec"), None),  # a view right does not open the dashboard
        ("d.view", (READ, MANAGE), ("pub", "sec")),
        ("d.view", ("d.view", "v.sec"), None),
    ],
)
def test_visibility_table(dash_view, held, expected):
    grant = decide(two_views(dash_view), checker(*held))
    if expected is None:
        assert not grant.visible
        assert (grant.view_ids, grant.entities, grant.client_document(), grant.etag) == ((), frozenset(), None, "")
    else:
        assert grant.visible
        assert grant.view_ids == expected
        assert grant.entities == {f"ha/sensor.{v}" for v in expected}
        assert [v["id"] for v in grant.client_document()["views"]] == list(expected)


def test_a_dashboard_whose_views_are_all_hidden_is_not_visible():
    m = model("""
        id: d
        title: D
        views:
          - {id: a, title: A, access: {view: v.a}}
          - {id: b, title: B, access: {view: v.b}}
        """)
    assert not decide(m, checker(READ)).visible
    assert visible_dashboards([m], checker(READ)) == []
    assert decide(m, checker(READ, "v.b")).view_ids == ("b",)
    assert decide(m, checker(READ, MANAGE)).view_ids == ("a", "b")


def test_manage_flag_needs_the_entry_ticket():
    m = two_views(None)
    assert decide(m, checker(READ, MANAGE)).manage
    assert not decide(m, checker(READ)).manage
    assert not decide(m, checker(MANAGE)).manage


# ── Rule 4: control per view ─────────────────────────────────────────────────


def control_views(dash_control):
    return model(f"""
        id: d
        title: D
        {access(control=dash_control)}
        defaults: {{connector: ha}}
        views:
          - id: a
            title: A
            cards: [{{type: box, all: switch.a}}]
          - id: b
            title: B
            access: {{control: v.ctl}}
            cards: [{{type: box, all: switch.b}}]
          - id: h
            title: H
            access: {{view: v.h}}
            cards: [{{type: box, all: switch.h}}]
        """)


@pytest.mark.parametrize(
    ("dash_control", "held", "control", "feature"),
    [
        (None, (READ,), (), False),
        (None, (READ, WRITE), ("a",), True),  # api:write is the fallback
        (None, (READ, "v.ctl"), ("b",), False),
        (None, (READ, WRITE, "v.ctl"), ("a", "b"), True),
        (None, (READ, MANAGE), (), False),  # manage never grants control
        (None, (READ, MANAGE, WRITE), ("a", "h"), True),  # manage shows h, write switches it
        (None, (READ, WRITE, "v.h"), ("a", "h"), True),
        ("d.ctl", (READ, WRITE), (), False),  # an explicit control right replaces api:write
        ("d.ctl", (READ, "d.ctl"), ("a",), True),
        ("d.ctl", (READ, "d.ctl", "v.ctl"), ("a", "b"), True),
        ("d.ctl", (READ, "v.ctl"), ("b",), False),
        ("d.ctl", ("d.ctl", "v.ctl"), (), False),  # no entry ticket
    ],
)
def test_control_table(dash_control, held, control, feature):
    grant = decide(control_views(dash_control), checker(*held))
    assert grant.control_view_ids == control
    assert grant.feature_control is feature
    switchable = {f"switch.{v}" for v in control}
    assert set(grant.connectors["ha"].control if "ha" in grant.connectors else {}) == switchable


def test_a_hidden_view_is_never_controlled():
    grant = decide(control_views(None), checker(READ, WRITE))
    assert "h" not in grant.view_ids and "h" not in grant.control_view_ids
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.h")
    assert (info.value.status, info.value.code) == (404, "entity_not_found")


# ── Rule 5: control of an entity ─────────────────────────────────────────────

MIXED = """
id: d
title: D
defaults: {connector: ha}
views:
  - id: pub
    title: Pub
    cards:
      - {type: box, all: switch.x}
      - {type: box, show: switch.z}
      - {type: box, all: switch.n}
      - {type: box, show: sensor.q}
  - id: sec
    title: Sec
    access: {view: v.sec}
    cards:
      - {type: box, all: switch.x, readonly: true}
      - {type: box, all: switch.y}
      - {type: box, all: switch.z}
      - {type: box, pick: switch.n, confirm: true}
"""


def test_a_restriction_from_a_hidden_view_still_applies():
    grant = decide(model(MIXED), checker(READ, WRITE))
    assert grant.view_ids == ("pub",)
    rule = grant.control_for("ha/switch.x")
    assert rule is not None and rule.readonly  # the readonly card sits in "sec"
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.x", "turn_on")
    assert (info.value.status, info.value.code) == (403, "readonly")
    # narrowing and confirm from the hidden view apply too
    rule_n = require_control(grant, "ha/switch.n", "turn_on")
    assert rule_n.actions == {"turn_on", "turn_off"} and rule_n.confirm
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.n", "toggle")
    assert info.value.code == "action_not_allowed"


def test_a_hidden_view_contributes_no_visibility_and_no_hint():
    grant = decide(model(MIXED), checker(READ, WRITE))
    assert "ha/switch.y" not in grant.entities
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.y")
    assert (info.value.status, info.value.code) == (404, "entity_not_found")
    # z is display-only where the caller looks; that it is switchable in "sec" must not show
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.z")
    assert (info.value.status, info.value.code) == (403, "not_controllable")


def test_control_forbidden_only_where_the_caller_sees_a_switch():
    grant = decide(model(MIXED), checker(READ))  # sees pub, may not switch
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.n")
    assert (info.value.status, info.value.code) == (403, "control_forbidden")
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/sensor.q")
    assert info.value.code == "not_controllable"


def test_with_the_hidden_view_the_entity_is_controllable_through_it():
    grant = decide(model(MIXED), checker(READ, WRITE, "v.sec"))
    assert require_control(grant, "ha/switch.z", "turn_on").readonly is False
    assert require_control(grant, "ha/switch.y").actions is None


def test_control_in_one_of_the_rule_views_is_enough():
    text = """
    id: d
    title: D
    defaults: {connector: ha}
    views:
      - {id: a, title: A, access: {control: c.a}, cards: [{type: box, all: switch.s}]}
      - {id: b, title: B, access: {control: c.b}, cards: [{type: box, all: switch.s}]}
    """
    assert decide(model(text), checker(READ, "c.b")).control_for("ha/switch.s") is not None
    assert decide(model(text), checker(READ)).control_for("ha/switch.s") is None


# ── Rule 6: features ─────────────────────────────────────────────────────────

FEATURES = """
id: d
title: D
access: {control: d.ctl}
defaults: {connector: ha}
features:
  watch: {target: switch.f}
views:
  - id: a
    title: A
    access: {control: v.a}
    cards: [{type: box, all: switch.c}]
  - id: hidden
    title: Hidden
    access: {view: v.h}
    cards: [{type: box, show: sensor.h}]
"""


def test_feature_entities_are_readable_but_never_switchable():
    grant = decide(model(FEATURES), checker(READ, "d.ctl", "v.a"))
    assert "ha/switch.f" in grant.entities
    assert grant.control_for("ha/switch.f") is None
    with pytest.raises(AccessDenied) as info:
        require_control(grant, "ha/switch.f", "turn_on")
    assert info.value.code == "not_controllable"
    assert "ha/sensor.h" not in grant.entities


def test_feature_control_is_dashboard_level_control():
    m = model(FEATURES)
    require_feature_control(decide(m, checker(READ, "d.ctl")))
    for held in [(READ,), (READ, "v.a"), (READ, WRITE), (READ, MANAGE)]:
        with pytest.raises(AccessDenied) as info:
            require_feature_control(decide(m, checker(*held)))
        assert (info.value.status, info.value.code) == (403, "feature_control_forbidden")
    with pytest.raises(AccessDenied) as info:
        require_feature_control(decide(m, checker("d.ctl")))
    assert info.value.status == 404


def test_feature_entities_count_for_a_viewer_who_sees_any_view():
    grant = decide(model(FEATURES), checker(READ))
    assert grant.entities == {"ha/switch.f", "ha/switch.c"}


# ── Rule 7: personal accounts ────────────────────────────────────────────────


def test_personal_required_passes_through_per_connector():
    m = model("""
        id: d
        title: D
        defaults: {connector: ha}
        connectors:
          ha: {account: personal}
          other: {account: personal}
        views:
          - id: a
            title: A
            cards: [{type: box, all: switch.a}, {type: box, show: checks/binary_sensor.n}]
        """)
    grant = decide(m, checker(READ, WRITE))
    assert grant.connectors["ha"].personal_required is True
    assert grant.connectors["checks"].personal_required is False
    assert "other" not in grant.connectors  # no entity of it is readable: nothing to connect
    assert grant.connector_input() == {
        "checks": {"entities": {"binary_sensor.n"}, "control": {}, "personal_required": False},
        "ha": {
            "entities": {"switch.a"},
            "control": {"switch.a": {"actions": None, "readonly": False, "confirm": False}},
            "personal_required": True,
        },
    }


# ── Rule 8: fail closed ──────────────────────────────────────────────────────


def raising(bad):
    def check(permission):
        if permission == PREFIX + bad:
            raise RuntimeError("authz backend down")
        return True

    return check


def test_a_raising_checker_means_no():
    m = control_views(None)
    assert not decide(m, raising(READ)).visible
    grant = decide(m, raising(WRITE))
    assert grant.control_view_ids == ("b",)  # v.ctl still held
    assert not grant.feature_control
    assert decide(m, raising("v.h")).view_ids == ("a", "b", "h")  # manage (True) still shows it


@pytest.mark.parametrize("answer", [1, "yes", object(), None])
def test_only_true_is_yes(answer):
    assert not decide(two_views(None), lambda _p: answer).visible


def test_unknown_inputs_are_closed():
    m = two_views(None)
    assert not decide(None, checker(READ)).visible
    assert not decide(m, None).visible
    assert not decide(SimpleNamespace(id="d", views=()), checker(READ)).visible
    doubled = dataclasses.replace(m, views=(m.views[0], m.views[0]))
    assert not decide(doubled, checker(READ)).visible
    odd = dataclasses.replace(m, access_view="Not:An:Id")
    # a malformed id is never asked for: everything but manage held, still closed
    assert not decide(odd, lambda p: p != PREFIX + MANAGE).visible
    assert decide(odd, checker(READ, MANAGE)).visible  # rule 2: manage sees every dashboard


def test_a_model_that_breaks_while_building_opens_nothing():
    class Broken:
        def __getattr__(self, name):
            raise RuntimeError(name)

    assert not decide(Broken(), checker(READ)).visible
    assert visible_dashboards([Broken(), None], checker(READ)) == []


def test_unknown_and_hidden_dashboards_are_indistinguishable():
    hidden = decide(two_views("d.view"), checker(READ))
    unknown = decide(None, checker(READ))
    assert hidden == unknown
    errors = []
    for grant in (hidden, unknown):
        with pytest.raises(AccessDenied) as info:
            require_view(grant, "pub")
        errors.append((info.value.status, info.value.code, info.value.message))
    assert errors[0] == errors[1] == (404, "dashboard_not_found", "dashboard not found")


def test_hidden_and_missing_views_are_indistinguishable():
    grant = decide(two_views(None), checker(READ))
    outcomes = []
    for view in ("sec", "nope"):
        with pytest.raises(AccessDenied) as info:
            require_view(grant, view)
        outcomes.append(info.value.as_dict())
    assert outcomes[0] == outcomes[1]
    assert require_view(grant, None) == "pub" == grant.default_view
    assert require_view(grant, "pub") == "pub"


def test_without_runtime_permissions_only_manage_opens_a_restricted_dashboard():
    """A core older than plugin API 1.15 registers nothing, so no role can
    carry ``d.view``: the decision code needs no special case."""
    m = two_views("d.view")
    assert not decide(m, checker(READ, WRITE)).visible
    assert decide(m, checker(READ, MANAGE)).view_ids == ("pub", "sec")


def test_require_entity():
    grant = decide(model(MIXED), checker(READ))
    assert require_entity(grant, "ha/sensor.q") == ("ha", "sensor.q")
    for bad in ("ha/switch.y", "sensor.q", "ha/", "/sensor.q", "HA/sensor.q", "ha/sensor.q\n", 5):
        with pytest.raises(AccessDenied) as info:
            require_entity(grant, bad)
        assert info.value.status == 404
    with pytest.raises(AccessDenied):
        require_visible(None)


def test_split_entity():
    assert split_entity("ha/light.kitchen") == ("ha", "light.kitchen")
    for bad in ("light.kitchen", "ha/light", "ha/light.kitchen/x", "ha/Light.k", None):
        assert split_entity(bad) == (None, None)


def test_error_codes_are_stable():
    assert ERROR_CODES == {
        "dashboard_not_found",
        "view_not_found",
        "entity_not_found",
        "not_controllable",
        "control_forbidden",
        "readonly",
        "action_not_allowed",
        "feature_control_forbidden",
    }


# ── The list ─────────────────────────────────────────────────────────────────


def test_visible_dashboards_lists_only_what_the_caller_sees():
    restricted = two_views("d.view")
    other = model("""
        id: alpha
        title: zeta
        icon: home
        nav: false
        views: [{id: m, title: M, icon: star}]
        """)
    first = model("id: beta\ntitle: Alpha\nviews: [{id: m, title: M}]\n")
    duplicate = model("id: beta\ntitle: Other\nviews: [{id: x, title: X}]\n")
    entries = visible_dashboards([restricted, other, first, duplicate, None], checker(READ, "v.sec"))
    assert [e["id"] for e in entries] == ["beta", "alpha"]  # by title, case-insensitive; first beta wins
    assert entries[1] == {
        "id": "alpha",
        "title": "zeta",
        "icon": "home",
        "nav": False,
        "views": [{"id": "m", "title": "M", "icon": "star"}],
        "default_view": "m",
        "can_control": False,
        "feature_control": False,
    }
    with_dash = visible_dashboards([restricted], checker(READ, "d.view", WRITE))
    assert with_dash[0]["views"] == [{"id": "pub", "title": "Pub"}]
    assert with_dash[0]["can_control"] is True


# ── The client document ──────────────────────────────────────────────────────


def readonly_flags(document):
    flags = {(): document["readonly"]}
    for view in document["views"]:
        flags[(view["id"],)] = view["readonly"]
        for region in REGIONS:
            for card in view[region]:
                flags[(view["id"], card["id"])] = card["readonly"]
    return flags


def test_cards_the_caller_cannot_switch_arrive_readonly():
    grant = decide(control_views(None), checker(READ, "v.ctl", MANAGE))
    flags = readonly_flags(grant.client_document())
    assert flags[("a",)] and flags[("a", "box-1")]
    assert not flags[("b",)] and not flags[("b", "box-1")]
    assert flags[("h",)] and flags[("h", "box-1")]
    assert flags[()] is False
    nothing = readonly_flags(decide(control_views(None), checker(READ)).client_document())
    assert all(nothing.values())


def test_feature_control_alone_keeps_the_dashboard_switchable():
    grant = decide(model(FEATURES), checker(READ, "d.ctl"))
    assert grant.control_view_ids == () and grant.feature_control
    assert grant.client_document()["readonly"] is False
    assert grant.client_document()["views"][0]["readonly"] is True


@pytest.mark.parametrize("control", [(), ("pub",), ("sec",), ("pub", "sec"), ("x",)])
def test_restricting_the_document_never_removes_a_readonly(control):
    m = model(MIXED.replace("title: D", "title: D\nreadonly: false"))
    base = m.client_document()
    for flag_doc in (base, json.loads(json.dumps(base).replace('"readonly": false', '"readonly": true'))):
        restricted = restrict_document(flag_doc, control)
        before, after = readonly_flags(flag_doc), readonly_flags(restricted)
        assert all(after[k] for k, v in before.items() if v)
    assert m.client_document() == base  # the input is not mutated


def test_etag_differs_by_grant_and_is_stable():
    m = control_views(None)
    a1, a2 = decide(m, checker(READ, WRITE)), decide(m, checker(READ, WRITE))
    b = decide(m, checker(READ))
    c = decide(m, checker(READ, "v.h"))
    assert a1.etag == a2.etag
    assert len({a1.etag, b.etag, c.etag}) == 3
    # same document, different flag: the tag still differs (the route may send the flags along)
    single = model("id: s\ntitle: S\nviews: [{id: m, title: M}]\n")
    d, e = decide(single, checker(READ, MANAGE)), decide(single, checker(READ))
    assert d.document_json == e.document_json and d.etag != e.etag


# ── Properties over every combination of rights ──────────────────────────────

PROPERTY_DOC = """
id: d
title: D
access: {view: d.view, control: d.ctl}
defaults: {connector: ha}
connectors: {ha: {account: personal}}
features:
  watch: {target: switch.f}
views:
  - id: open
    title: Open
    cards:
      - {type: box, all: switch.shared, attributes: [battery]}
      - {type: box, show: sensor.open}
      - {type: box, all: other/switch.remote}
  - id: secretview
    title: Geheimtitel
    access: {view: v.secret, control: v.secret_ctl}
    side:
      - {type: box, all: switch.shared, readonly: true}
      - {type: box, pick: switch.hidden_only, attributes: [hidden_attr]}
      - {id: hiddencard, type: box, show: sensor.hidden_too}
  - id: ctl
    title: Ctl
    access: {control: v.ctl}
    cards:
      - {type: box, pick: switch.ctl}
"""
UNIVERSE = (READ, WRITE, MANAGE, "d.view", "d.ctl", "v.secret", "v.secret_ctl", "v.ctl")


def all_grants():
    m = model(PROPERTY_DOC)
    for size in range(len(UNIVERSE) + 1):
        for held in itertools.combinations(UNIVERSE, size):
            yield m, held, decide(m, checker(*held))


def test_properties_hold_for_every_combination_of_rights():
    count = 0
    for m, held, grant in all_grants():
        count += 1
        if not grant.visible:
            assert grant.entities == frozenset() and grant.connectors == {} and grant.attributes == {}
            continue
        assert grant.entities <= m.allowed_entities(grant.view_ids)
        assert set(grant.control_view_ids) <= set(grant.view_ids)
        assert set(grant.attributes) <= grant.entities
        for use in grant.connectors.values():
            assert set(use.control) <= use.entities
        for qualified in grant.entities:
            rule = grant.control_for(qualified)
            if rule is not None:
                merged = m.entity_rules()[qualified]
                assert (rule.actions, rule.readonly, rule.confirm) == (merged.actions, merged.readonly, merged.confirm)
                assert merged.views & set(grant.control_view_ids)
        if MANAGE not in held and "v.secret" not in held:
            assert "secretview" not in grant.view_ids
            text = grant.document_json + json.dumps(grant.connector_input(), default=sorted) + repr(grant.attributes)
            for leak in ("secretview", "Geheimtitel", "hidden_only", "hidden_too", "hiddencard", "hidden_attr"):
                assert leak not in text, (held, leak)
            # the readonly from the hidden side still restricts switch.shared
            shared = grant.control_for("ha/switch.shared")
            assert shared is None or shared.readonly
    assert count == 2 ** len(UNIVERSE)


def test_the_property_document_has_what_the_test_looks_for():
    """Guard against a vacuous property test: with every right everything shows."""
    grant = decide(model(PROPERTY_DOC), lambda _p: True)
    text = grant.document_json + json.dumps(grant.connector_input(), default=sorted) + repr(grant.attributes)
    for needle in ("secretview", "Geheimtitel", "hidden_only", "hidden_too", "hiddencard", "hidden_attr"):
        assert needle in text
    assert grant.connectors["ha"].personal_required and not grant.connectors["other"].personal_required
    assert grant.control_view_ids == ("open", "secretview", "ctl")
