"""Validation of everything the connector runtime receives from the bus."""

import copy
import logging

import pytest

from app.logic.connectors import limits
from app.logic.connectors.actionspec import ParamError, parse_param_spec, validate_call
from app.logic.connectors.protocol import (
    parse_accounts,
    parse_bye,
    parse_hello,
    parse_reply,
    parse_state_batch,
    parse_status,
)
from app.logic.connectors.sanitize import ProtocolError, RateLimitedLog, copy_json


def hello(**overrides):
    payload = {
        "connector": "demo",
        "name": "Demo",
        "version": "1.0.0",
        "domains": ["light", "sensor"],
        "capabilities": ["state", "actions"],
        "actions": {"light": {"turn_on": {"brightness_pct": {"type": "int", "min": 1, "max": 100}}}},
    }
    payload.update(overrides)
    return payload


def account(**overrides):
    item = {"id": "house", "label": "House", "scope": "shared", "groups": [], "default": False}
    item.update(overrides)
    return item


# ── hello ────────────────────────────────────────────────────────────────────


def test_hello_valid_and_unknown_capability_is_dropped_not_granted():
    parsed = parse_hello(hello(capabilities=["state", "actions", "teleport"]))
    assert parsed.connector == "demo"
    assert parsed.capabilities == frozenset({"state", "actions"})
    assert parsed.ignored_capabilities == ("teleport",)
    assert parsed.actions["light"]["turn_on"]["brightness_pct"].max == 100


@pytest.mark.parametrize(
    "overrides",
    [
        {"connector": "Demo"},
        {"connector": "1demo"},  # must start with a letter (shared with H3)
        {"connector": "a" * 33},
        {"connector": "de/mo"},
        {"version": "1 0"},
        {"domains": "light"},
        {"domains": ["Light"]},
        {"domains": ["light", "light"]},
        {"actions": {"switch": {"turn_on": {}}}},  # domain not listed in domains
        {"actions": {"light": {}}},
        {"actions": {"light": {"Turn-On": {}}}},
        {"actions": {"light": {"turn_on": {"x": {"type": "int", "min": 0}}}}},  # unbounded number
        {"actions": {"light": {"turn_on": {"x": {"type": "dict"}}}}},
        {"actions": {"light": {"turn_on": {"x": {"type": "bool", "eval": True}}}}},
        {"i18n_namespace": "Bad Space"},
        {"account_schema": {"fields": [], "personal": "yes", "test": False}},
        {
            "account_schema": {
                "fields": [{"key": "url", "label": "URL", "type": "select", "required": True}],
                "personal": False,
                "test": False,
            }
        },
        {"extra": 1},
        {"name": "x" * 200},
        {"name": "line\nbreak"},
    ],
)
def test_hello_rejects_malformed(overrides):
    with pytest.raises(ProtocolError):
        parse_hello(hello(**overrides))


def test_hello_rejects_relayed_and_non_objects():
    with pytest.raises(ProtocolError):
        parse_hello({**hello(), "_origin": "peer-1"})
    for payload in (None, [], "hello", 3):
        with pytest.raises(ProtocolError):
            parse_hello(payload)


def test_account_schema_parsed():
    schema = {
        "fields": [
            {"key": "url", "label": "URL", "type": "url", "required": True, "help": "Adresse"},
            {"key": "token", "label": "Token", "label_key": "fields.token", "type": "secret", "required": True},
            {"key": "mode", "label": "Mode", "type": "select", "required": False, "options": ["a", "b"]},
        ],
        "personal": True,
        "test": True,
    }
    parsed = parse_hello(hello(account_schema=schema)).account_schema
    assert parsed is not None and parsed.personal and parsed.test
    assert [f.key for f in parsed.fields] == ["url", "token", "mode"]
    assert parsed.fields[2].options == ("a", "b")


def test_bye():
    assert parse_bye({"connector": "demo"}) == "demo"
    with pytest.raises(ProtocolError):
        parse_bye({"connector": "demo", "x": 1})


# ── action spec ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("spec", "good", "bad"),
    [
        ({"type": "int", "min": 1, "max": 100}, [1, 100, 50.0], [0, 101, 2.5, True, "5", None]),
        ({"type": "float", "min": 0, "max": 1}, [0, 0.5, 1], [-0.1, 1.1, float("nan"), False, "0.5"]),
        ({"type": "bool"}, [True, False], [0, 1, "true", None]),
        ({"type": "string", "max_length": 5, "min_length": 1}, ["a", "abcde"], ["", "abcdef", 5, "a\nb"]),
        ({"type": "enum", "options": ["eco", "comfort"]}, ["eco"], ["ECO", "", 1]),
        ({"type": "rgb"}, [[0, 128, 255]], [[0, 0], [0, 0, 256], [0, 0, 1.5], [True, 0, 0], "red", (1, 2, 3)]),
    ],
)
def test_param_types(spec, good, bad):
    specs = {"p": parse_param_spec(spec, where="t")}
    for value in good:
        assert validate_call(specs, {"p": value}) == {"p": value}
    for value in bad:
        with pytest.raises(ParamError):
            validate_call(specs, {"p": value})


def test_validate_call_required_unknown_and_rebuild():
    specs = {"pos": parse_param_spec({"type": "int", "min": 0, "max": 100, "required": True}, where="t")}
    with pytest.raises(ParamError):
        validate_call(specs, {})
    with pytest.raises(ParamError):
        validate_call(specs, {"pos": 5, "entity_id": "light.other"})
    with pytest.raises(ParamError):
        validate_call(specs, ["pos"])
    data = {"pos": 5.0}
    clean = validate_call(specs, data)
    assert clean == {"pos": 5} and isinstance(clean["pos"], int) and clean is not data
    assert validate_call({}, None) == {}


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "int", "min": 5, "max": 1},
        {"type": "int", "min": 0.5, "max": 1},
        {"type": "float", "min": 0, "max": float("inf")},
        {"type": "string", "max_length": 0},
        {"type": "string", "max_length": limits.MAX_STRING_PARAM_LENGTH + 1},
        {"type": "enum", "options": []},
        {"type": "enum", "options": ["a", "a"]},
        {"type": "int", "min": 0, "max": 1, "required": "yes"},
        "int",
    ],
)
def test_param_spec_rejects(spec):
    with pytest.raises(ProtocolError):
        parse_param_spec(spec, where="t")


# ── accounts ─────────────────────────────────────────────────────────────────


def test_accounts_valid():
    parsed = parse_accounts(
        {
            "connector": "demo",
            "accounts": [
                account(default=True),
                account(id="grp", label="Family", groups=["family"]),
                account(id="P-x91", label="Mine", scope="personal", owner="alice"),
            ],
        },
        personal_allowed=True,
    )
    assert [a.id for a in parsed.accounts] == ["house", "grp", "P-x91"]
    assert parsed.accounts[2].owner == "alice"


@pytest.mark.parametrize(
    "items",
    [
        [account(), account()],  # duplicate id
        [account(default=True), account(id="b", default=True)],  # two defaults
        [account(id="me")],
        [account(id="default")],
        [account(id="Upper")],  # shared ids are lower case
        [account(owner="alice")],  # shared with owner
        [account(id="p", scope="personal")],  # personal without owner
        [account(id="p", scope="personal", owner="alice", groups=["x"])],
        [account(id="p", scope="personal", owner="alice", default=True)],
        [account(id="p1", scope="personal", owner="alice"), account(id="p2", scope="personal", owner="alice")],
        [account(scope="global")],
        [account(groups="family")],
        [account(default="yes")],
        [account(label="")],
        [{"id": "x"}],
        ["house"],
    ],
)
def test_accounts_rejected_as_a_whole(items):
    with pytest.raises(ProtocolError):
        parse_accounts({"connector": "demo", "accounts": items}, personal_allowed=True)


def test_personal_accounts_need_schema_permission():
    payload = {"connector": "demo", "accounts": [account(id="p", scope="personal", owner="alice")]}
    with pytest.raises(ProtocolError):
        parse_accounts(payload, personal_allowed=False)


def test_account_list_is_bounded():
    items = [account(id=f"a{i}") for i in range(limits.MAX_ACCOUNTS + 1)]
    with pytest.raises(ProtocolError):
        parse_accounts({"connector": "demo", "accounts": items}, personal_allowed=False)


# ── status, state, reply ─────────────────────────────────────────────────────


def test_status():
    parsed = parse_status({"connector": "demo", "account": "house", "phase": "error", "error": "bad\x00token " * 40})
    assert parsed.phase == "error" and "\x00" not in parsed.error and len(parsed.error) <= limits.MAX_ERROR_MESSAGE
    for bad in ({"connector": "demo", "account": "house", "phase": "sleeping"}, {"connector": "demo", "phase": "idle"}):
        with pytest.raises(ProtocolError):
            parse_status(bad)


def state(**overrides):
    value = {"s": "on", "a": {"brightness": 100}, "lc": 1_765_000_000}
    value.update(overrides)
    return value


def test_state_batch_valid_and_copied():
    original = {
        "connector": "demo",
        "account": "house",
        "full": False,
        "changes": {"light.a": state(), "light.b": None},
    }
    batch = parse_state_batch(original)
    original["changes"]["light.a"]["a"]["brightness"] = 1  # another subscriber mutates the shared payload
    assert batch.changes["light.a"]["a"]["brightness"] == 100
    assert batch.changes["light.b"] is None


@pytest.mark.parametrize(
    "value",
    [
        state(s=5),
        state(s="x" * 256),
        state(a=[]),
        state(lc="yesterday"),
        state(lc=-1),
        state(lc=True),
        state(lu=float("inf")),
        state(extra=1),
        {"s": "on", "a": {}},
        state(a={f"k{i}": 1 for i in range(limits.MAX_ATTRIBUTES + 1)}),
        state(a={"big": "x" * (limits.MAX_ATTRIBUTE_CHARS + 1)}),
        state(a={"deep": [[[[[["x"]]]]]]}),
        state(a={"obj": object()}),
        state(a={"k" * 65: 1}),
        "on",
    ],
)
def test_state_rejects_hostile_values(value):
    with pytest.raises(ProtocolError):
        parse_state_batch({"connector": "demo", "account": "house", "full": False, "changes": {"light.a": value}})


@pytest.mark.parametrize(
    "payload",
    [
        {"connector": "demo", "account": "house", "full": "yes", "changes": {}},
        {"connector": "demo", "account": "house", "full": False, "changes": {"Light.A": None}},
        {"connector": "demo", "account": "house", "full": False, "changes": {"light.a/b": None}},
        {"connector": "demo", "account": "house", "full": False, "changes": {"light." + "a" * 300: None}},
        {"connector": "demo", "account": "house", "full": False, "changes": []},
        {"connector": "demo", "account": "a b", "full": False, "changes": {}},
        {"connector": "demo", "account": "house", "full": False, "changes": {}, "_origin": "peer"},
        {
            "connector": "demo",
            "account": "house",
            "full": False,
            "changes": {f"sensor.s{i}": None for i in range(limits.MAX_CHANGES_PER_MESSAGE + 1)},
        },
    ],
)
def test_state_batch_rejects(payload):
    with pytest.raises(ProtocolError):
        parse_state_batch(payload)


def test_reply():
    assert parse_reply({"request_id": "r", "ok": True, "result": {"x": [1]}}).result == {"x": [1]}
    refused = parse_reply({"request_id": "r", "ok": False, "error": {"code": "Not Allowed!", "message": "m\n" * 300}})
    assert refused.error_code == "error" and len(refused.error_message) <= limits.MAX_ERROR_MESSAGE
    assert parse_reply({"request_id": "r", "ok": False, "error": {"code": "forbidden"}}).error_code == "forbidden"
    for bad in ({"request_id": "r", "ok": "yes"}, {"ok": True}, {"request_id": "r", "ok": True, "result": {1: 2}}):
        with pytest.raises(ProtocolError):
            parse_reply(bad)
    with pytest.raises(ProtocolError):
        parse_reply({"request_id": "r", "ok": True, "result": "x" * (limits.MAX_RESULT_CHARS + 1)})


# ── sanitize ─────────────────────────────────────────────────────────────────


def test_copy_json_is_a_deep_copy_within_budget():
    value = {"a": [1, 2.5, None, True, {"b": "c"}]}
    copied = copy_json(value, max_depth=4, max_nodes=20, max_chars=20)
    assert copied == value and copied["a"] is not value["a"]
    with pytest.raises(ProtocolError):
        copy_json(list(range(30)), max_depth=4, max_nodes=20, max_chars=20)
    with pytest.raises(ProtocolError):
        copy_json({"a": (1, 2)}, max_depth=4, max_nodes=20, max_chars=20)
    nested = copy.deepcopy(value)
    assert copy_json(nested, max_depth=4, max_nodes=20, max_chars=20) == value


def test_rate_limited_log(caplog):
    now = [0.0]
    log = RateLimitedLog(logging.getLogger("test.rl"), 60, clock=lambda: now[0], max_keys=2)
    with caplog.at_level(logging.WARNING, logger="test.rl"):
        for _ in range(5):
            log.warning("k", "dropped")
        now[0] = 61
        log.warning("k", "dropped")
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["dropped", "dropped (4 similar suppressed)"]
    for i in range(10):  # untrusted keys cannot grow the table
        log.warning(f"key{i}", "x")
    assert len(log._last) <= 2
