"""H2e: the host-internal ``states`` query at the gate (CONTRACTS §3).

Every named entity is checked like the one entity of a single-entity query,
the reply is filtered to the requested ids and shape-checked, the 50-id limit
holds, and a connector without the capability ``state`` never gets a request.
``query`` refuses the kind like any unknown one: only ``states`` sends it.
"""

import pytest

from app.logic.connectors import ConnectorError, ConnectorRuntime, ConnectorUse
from app.logic.connectors.protocol import ALL_QUERY_KINDS, HOST_QUERY_KINDS, QUERY, QUERY_KINDS
from app.logic.connectors.sessions import make_scope
from app.testing.bus import MemoryBus
from tests.test_connector_runtime import FakeConnector, run

ENTITIES = frozenset({"binary_sensor.window_a", "binary_sensor.door_b", "light.a"})


def states_reply(states):
    def reply(payload):
        return {"request_id": payload["request_id"], "ok": True, "result": {"states": states}}

    return reply


async def world(reply, capabilities=("state", "actions", "history")):
    bus = MemoryBus()
    rt = ConnectorRuntime(bus.context("host"), want_debounce=0.0, call_timeout=0.2, connect_timeout=0.2)
    rt.start()
    fake = FakeConnector(bus, reply=reply, capabilities=capabilities)
    fake.hello(domains=["light", "binary_sensor"])
    fake.status()
    await bus.settle()
    scope = make_scope("bob", [], {"fake": ConnectorUse(ENTITIES)})
    return bus, rt, scope


def test_kinds_reachable_over_http_exclude_states():
    assert "states" in HOST_QUERY_KINDS and "states" in ALL_QUERY_KINDS
    assert "states" not in QUERY_KINDS


def test_states_happy_path_sends_only_checked_values():
    async def scenario():
        reply = states_reply({"binary_sensor.window_a": {"s": "on", "lc": 5}, "binary_sensor.door_b": {"s": "off"}})
        bus, rt, scope = await world(reply)
        result = await rt.states(scope, "fake", ["binary_sensor.window_a", "binary_sensor.door_b"])
        assert result == {"binary_sensor.window_a": {"s": "on", "lc": 5}, "binary_sensor.door_b": {"s": "off"}}
        sent = bus.topics(QUERY)[-1]
        assert sent == {
            "connector": "fake",
            "account": "default",
            "request_id": sent["request_id"],
            "kind": "states",
            "params": {"entity_ids": ["binary_sensor.window_a", "binary_sensor.door_b"]},
            "user": "bob",
        }

    run(scenario())


@pytest.mark.parametrize(
    ("ids", "code"),
    [
        (["binary_sensor.window_a", "binary_sensor.foreign"], "entity_not_in_dashboard"),
        (["binary_sensor.foreign"], "entity_not_in_dashboard"),
        (["binary_sensor.window_a", "Bad Id"], "bad_entity"),
        (["binary_sensor.window_a", "binary_sensor.window_a"], "bad_parameter"),
        ([], "bad_parameter"),
        ("binary_sensor.window_a", "bad_parameter"),
        ([f"binary_sensor.w{i}" for i in range(51)], "bad_parameter"),
    ],
)
def test_every_entity_is_checked_and_one_bad_id_refuses_all(ids, code):
    async def scenario():
        bus, rt, scope = await world(states_reply({}))
        with pytest.raises(ConnectorError) as err:
            await rt.states(scope, "fake", ids)
        assert err.value.code == code
        assert bus.topics(QUERY) == [], "refused before anything was sent"

    run(scenario())


def test_the_same_code_as_a_single_foreign_entity_today():
    async def scenario():
        _bus, rt, scope = await world(states_reply({}))
        with pytest.raises(ConnectorError) as single:
            await rt.query(scope, "fake", "history", {"entity_id": "binary_sensor.foreign", "from": 0, "to": 5})
        with pytest.raises(ConnectorError) as many:
            await rt.states(scope, "fake", ["binary_sensor.window_a", "binary_sensor.foreign"])
        assert (many.value.code, many.value.status) == (single.value.code, single.value.status)

    run(scenario())


def test_fifty_ids_are_fine():
    async def scenario():
        ids = [f"binary_sensor.w{i}" for i in range(50)]
        bus = MemoryBus()
        rt = ConnectorRuntime(bus.context("host"), want_debounce=0.0, call_timeout=0.2)
        rt.start()
        fake = FakeConnector(bus, reply=states_reply({i: {"s": "off"} for i in ids}))
        fake.hello(domains=["light", "binary_sensor"])
        fake.status()
        scope = make_scope("bob", [], {"fake": ConnectorUse(frozenset(ids))})
        assert len(await rt.states(scope, "fake", ids)) == 50

    run(scenario())


def test_reply_is_filtered_to_the_requested_ids():
    async def scenario():
        reply = states_reply(
            {
                "binary_sensor.window_a": {"s": "on"},
                "light.a": {"s": "on", "a": {"secret": 1}},  # not requested: dropped unread
                "sensor.elsewhere": "garbage",
                "Not An Id": None,
            }
        )
        _bus, rt, scope = await world(reply)
        result = await rt.states(scope, "fake", ["binary_sensor.window_a", "binary_sensor.door_b"])
        assert result == {"binary_sensor.window_a": {"s": "on"}}, "door_b missing = unknown to the caller"

    run(scenario())


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {"states": []},
        {"states": {}, "extra": 1},
        {"states": {"binary_sensor.window_a": "on"}},
        {"states": {"binary_sensor.window_a": {"s": 1}}},
        {"states": {"binary_sensor.window_a": {"s": "x" * 256}}},
        {"states": {"binary_sensor.window_a": {"s": "on", "lc": "yesterday"}}},
        {"states": {"binary_sensor.window_a": {"s": "on", "a": {}}}},
        {"states": {"binary_sensor.window_a": {}}},
        {"states": {f"binary_sensor.w{i}": {"s": "x" * 200} for i in range(400)}},  # over the size cap
    ],
)
def test_malformed_replies_are_bad_reply(result):
    def reply(payload):
        return {"request_id": payload["request_id"], "ok": True, "result": result}

    async def scenario():
        _bus, rt, scope = await world(reply)
        with pytest.raises(ConnectorError) as err:
            await rt.states(scope, "fake", ["binary_sensor.window_a"])
        assert (err.value.code, err.value.status) == ("bad_reply", 502)

    run(scenario())


def test_without_the_state_capability_nothing_is_sent():
    async def scenario():
        bus, rt, scope = await world(states_reply({}), capabilities=("actions", "history"))
        with pytest.raises(ConnectorError) as err:
            await rt.states(scope, "fake", ["binary_sensor.window_a"])
        assert err.value.code == "capability_missing"
        assert bus.topics(QUERY) == []

    run(scenario())


def test_query_refuses_states_like_an_unknown_kind():
    async def scenario():
        bus, rt, scope = await world(states_reply({}))
        with pytest.raises(ConnectorError) as err:
            await rt.query(scope, "fake", "states", {"entity_ids": ["binary_sensor.window_a"]})
        assert err.value.code == "bad_query"
        assert bus.topics(QUERY) == []

    run(scenario())


def test_connector_without_account_or_not_in_scope_is_refused_without_a_request():
    async def scenario():
        bus, rt, _scope = await world(states_reply({}))
        other = make_scope("bob", [], {"other": ConnectorUse(frozenset({"binary_sensor.window_a"}))})
        with pytest.raises(ConnectorError) as err:
            await rt.states(other, "fake", ["binary_sensor.window_a"])
        assert err.value.code == "connector_not_in_dashboard"
        personal = make_scope(
            "bob", [], {"fake": ConnectorUse(frozenset({"binary_sensor.window_a"}), personal_required=True)}
        )
        with pytest.raises(ConnectorError) as err:
            await rt.states(personal, "fake", ["binary_sensor.window_a"])
        assert err.value.code == "no_access"
        assert bus.topics(QUERY) == []

    run(scenario())
