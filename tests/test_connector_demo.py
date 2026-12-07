"""The demo connector passes the conformance suite, and the suite catches
a broken connector."""

import asyncio

from app.logic.connectors.actionspec import parse_actions
from app.logic.connectors.demo import DemoConnector, catalog_actions
from app.logic.connectors.protocol import ACCOUNTS, DISCOVER, HELLO, STATE, WANT
from app.testing.bus import MemoryBus
from app.testing.connector_conformance import ConnectorConformance

ACCOUNTS_ALL = [
    {"id": "house", "label": "House", "scope": "shared", "groups": [], "default": True},
    {"id": "office", "label": "Office", "scope": "shared", "groups": ["staff"], "default": False},
    {"id": "p-1", "label": "Mine", "scope": "personal", "owner": "alice", "groups": [], "default": False},
]
LINGER = 0.05


def conformance(suite_kwargs=None, **demo_kwargs):
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(
            bus.context("demo"),
            clock=lambda: 1_765_000_000.0,
            batch_interval=0.01,
            idle_seconds=LINGER,
            **demo_kwargs,
        )
        demo.start()
        report = await ConnectorConformance(
            bus,
            "demo",
            stop=demo.stop,
            remove_entity=demo.remove_entity,
            quiet_period=0.05,
            linger=LINGER,
            **(suite_kwargs or {}),
        ).run()
        return report, bus

    return asyncio.run(scenario())


def test_demo_with_accounts_is_conformant():
    report, bus = conformance({"connection_cap": 1}, accounts=ACCOUNTS_ALL, max_connections=1)
    report.assert_ok()
    assert all(check.passed is True for check in report.checks), report.checks
    names = {check.name for check in report.checks}
    assert {
        "call without want connects on demand",
        "query without want succeeds",
        "no state without want",
        "disconnects after the linger without want",
        "foreign personal account not connected",
        "call at the connection cap answers not_connected",
        "states without want succeeds",
        "states names only requested ids",
        "states: over 50 ids refused",
        "states: malformed id refused",
        "states: foreign personal account refused",
    } <= names
    assert bus.errors == []


def test_demo_without_schema_is_conformant():
    report, _bus = conformance()
    report.assert_ok()
    skipped = {c.name for c in report.checks if c.passed is None}
    assert skipped == {
        "call: foreign personal account refused",
        "query: foreign personal account refused",
        "states: foreign personal account refused",
        "call at the connection cap answers not_connected",
    }


def test_suite_catches_a_connector_that_still_needs_a_want():
    """The rule before H2d: calls only for wanted entities of a connected account."""

    class WantOnly(DemoConnector):
        def _on_call(self, payload):
            checked = self._check_request(payload)
            if checked and payload.get("entity_id") not in self._wants.get(payload.get("account"), ()):
                self._reply("dash:call_result", checked[0], error=("unknown_entity", "entity is not available"))
                return
            super()._on_call(payload)

        def _on_query(self, payload):
            checked = self._check_request(payload)
            if checked and payload.get("account") not in self._connected:
                self._reply("dash:query_result", checked[0], error=("not_connected", "not connected"))
                return
            super()._on_query(payload)

    async def scenario():
        bus = MemoryBus()
        demo = WantOnly(bus.context("demo"), batch_interval=0.01, idle_seconds=LINGER)
        demo.start()
        report = await ConnectorConformance(bus, "demo", stop=demo.stop, quiet_period=0.02, linger=LINGER).run()
        return {c.name for c in report.failures()}

    failed = asyncio.run(scenario())
    assert {"call without want connects on demand", "query without want succeeds"} <= failed


def test_suite_catches_a_connector_that_never_lets_go():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), batch_interval=0.01, idle_seconds=60.0)
        demo.start()
        report = await ConnectorConformance(
            bus, "demo", stop=demo.stop, quiet_period=0.02, linger=0.05, timeout=0.2
        ).run()
        return {c.name for c in report.failures()}

    assert asyncio.run(scenario()) == {"disconnects after the linger without want"}


def test_suite_catches_a_connector_that_connects_eagerly_and_accepts_everything():
    async def scenario():
        bus = MemoryBus()
        ctx = bus.context("bad")
        hello = {
            "connector": "bad",
            "name": "Bad",
            "version": "1",
            "domains": ["light"],
            "capabilities": ["state", "actions"],
            "actions": {"light": {"toggle": {}}},
        }

        @ctx.subscribe(DISCOVER)
        def _discover(_payload):
            ctx.emit(HELLO, hello)
            ctx.emit(
                ACCOUNTS,
                {
                    "connector": "bad",
                    "accounts": [{"id": "default", "label": "x", "scope": "shared", "groups": [], "default": True}],
                },
            )
            ctx.emit(STATE, {"connector": "bad", "account": "default", "full": True, "changes": {}})

        @ctx.subscribe("dash:call")
        def _call(payload):
            ctx.emit("dash:call_result", {"request_id": payload["request_id"], "ok": True})

        @ctx.subscribe(WANT)
        def _want(payload):
            ctx.emit(
                STATE,
                {
                    "connector": "bad",
                    "account": "default",
                    "full": True,
                    "changes": {"light.unasked": {"s": "on", "a": {}, "lc": 1}},
                },
            )

        report = await ConnectorConformance(bus, "bad", timeout=0.2, quiet_period=0.02).run()
        return {c.name for c in report.failures()}

    failed = asyncio.run(scenario())
    assert "accounts after hello" not in failed
    assert {
        "connects only on demand",
        "full state after first want",
        "status connected after want",
        "call: undeclared action refused",
        "call: bad parameters refused",
    } <= failed


def test_demo_connection_limit_and_idle_disconnect():
    async def scenario():
        bus = MemoryBus()
        accounts = [
            {"id": f"a{i}", "label": f"A{i}", "scope": "shared", "groups": [], "default": i == 0} for i in range(3)
        ]
        demo = DemoConnector(
            bus.context("demo"), accounts=accounts, max_connections=2, idle_seconds=0.02, batch_interval=0.01
        )
        demo.start()
        host = bus.context("host")
        for i in range(3):
            host.emit(WANT, {"connector": "demo", "account": f"a{i}", "entities": ["light.x"]})
        statuses = [(s["account"], s["phase"]) for s in bus.topics("dash:status")]
        assert ("a2", "error") in statuses and ("a1", "connected") in statuses
        host.emit(WANT, {"connector": "demo", "account": "a0", "entities": []})
        await asyncio.sleep(0.05)
        assert ("a0", "idle") in [(s["account"], s["phase"]) for s in bus.topics("dash:status")]
        demo.stop()

    asyncio.run(scenario())


def test_demo_ticker_and_batching():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), tick=0.01, batch_interval=0.03)
        demo.start()
        bus.context("host").emit(WANT, {"connector": "demo", "account": "default", "entities": ["sensor.power"]})
        await asyncio.sleep(0.2)
        states = bus.topics(STATE)
        assert states[0]["full"] is True and len(states) >= 2
        assert len(states) <= 0.2 / 0.03 + 2  # batched, not one message per tick
        await demo.aclose()

    asyncio.run(scenario())


def test_catalog_positive_list_is_expressible():
    table = catalog_actions()
    parsed = parse_actions(table, frozenset(table))
    assert set(parsed["light"]["turn_on"]) == {"brightness_pct", "color_temp_kelvin", "rgb_color", "transition"}
    assert parsed["cover"]["set_cover_position"]["position"].required
    assert parsed["select"]["select_option"]["option"].type == "string"


# ── A call is demand (H2d) ───────────────────────────────────────────────────


def _call(host, account="default", entity="light.anything", action="toggle", user="u-test", data=None):
    host.emit(
        "dash:call",
        {
            "connector": "demo",
            "account": account,
            "request_id": f"r-{entity}-{action}",
            "entity_id": entity,
            "action": action,
            "data": data or {},
            "user": user,
        },
    )


def _phases(bus, account="default"):
    return [s["phase"] for s in bus.topics("dash:status") if s["account"] == account]


def test_demo_call_connects_on_demand_sends_no_state_and_lingers():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), idle_seconds=0.3, batch_interval=0.01)
        demo.start()
        host = bus.context("host")
        _call(host, entity="light.never_wanted")
        assert bus.topics("dash:call_result")[-1]["ok"] is True
        assert _phases(bus) == ["connecting", "connected"]
        await asyncio.sleep(0.2)
        _call(host, entity="light.never_wanted", action="turn_on")  # restarts the linger
        await asyncio.sleep(0.2)
        assert _phases(bus) == ["connecting", "connected"], "linger counts from the last call"
        await asyncio.sleep(0.25)
        assert _phases(bus)[-1] == "idle"
        assert bus.topics(STATE) == [], "no state for an account nobody wants"
        demo.stop()

    asyncio.run(scenario())


def test_demo_want_after_a_call_gets_full_state_and_holds_the_connection():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), idle_seconds=0.05, batch_interval=0.01)
        demo.start()
        host = bus.context("host")
        _call(host, entity="light.kitchen")
        host.emit(WANT, {"connector": "demo", "account": "default", "entities": ["light.kitchen"]})
        await asyncio.sleep(0.02)
        assert bus.topics(STATE)[0]["full"] is True and "light.kitchen" in bus.topics(STATE)[0]["changes"]
        _call(host, entity="light.kitchen", action="turn_off")
        await asyncio.sleep(0.15)
        assert _phases(bus) == ["connecting", "connected"], "a non-empty want keeps the connection"
        host.emit(WANT, {"connector": "demo", "account": "default", "entities": []})
        await asyncio.sleep(0.15)
        assert _phases(bus)[-1] == "idle"
        demo.stop()

    asyncio.run(scenario())


def test_demo_refusals_never_connect():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), accounts=ACCOUNTS_ALL, idle_seconds=0.05, batch_interval=0.01)
        demo.start()
        host = bus.context("host")
        _call(host, account="p-1", user="mallory")
        _call(host, account="nope")
        _call(host, account="house", entity="Light.Bad")
        _call(host, account="house", action="explode")
        _call(host, account="house", action="turn_on", data={"brightness_pct": 900})
        codes = [r["error"]["code"] for r in bus.topics("dash:call_result")]
        assert codes == ["forbidden", "unknown_account", "bad_entity", "action_not_declared", "bad_parameter"]
        assert bus.topics("dash:status") == []
        _call(host, account="p-1", user="alice")
        assert bus.topics("dash:call_result")[-1]["ok"] is True and _phases(bus, "p-1")[-1] == "connected"
        demo.stop()

    asyncio.run(scenario())


def test_demo_call_at_the_cap_and_removed_account():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(
            bus.context("demo"), accounts=ACCOUNTS_ALL[:2], max_connections=1, idle_seconds=5, batch_interval=0.01
        )
        demo.start()
        host = bus.context("host")
        _call(host, account="house")
        _call(host, account="office", entity="light.other")
        replies = bus.topics("dash:call_result")
        assert replies[0]["ok"] is True and replies[1]["error"]["code"] == "not_connected"
        assert _phases(bus, "office") == ["error"]
        demo.set_accounts(ACCOUNTS_ALL[1:2])  # house removed while connected by a call only
        assert _phases(bus, "house")[-1] == "idle"
        _call(host, account="office", entity="light.third")
        assert bus.topics("dash:call_result")[-1]["ok"] is True
        demo.stop()

    asyncio.run(scenario())


# ── states (H2e) ─────────────────────────────────────────────────────────────


def _states(host, entity_ids, account="default", user="u-test", request_id="r-states"):
    host.emit(
        "dash:query",
        {
            "connector": "demo",
            "account": account,
            "request_id": request_id,
            "kind": "states",
            "params": {"entity_ids": entity_ids},
            "user": user,
        },
    )


def test_demo_answers_states_without_want_and_honours_the_override_hook():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), clock=lambda: 1_765_000_000.0, idle_seconds=0.05)
        demo.start()
        host = bus.context("host")
        ids = ["binary_sensor.window_a", "binary_sensor.door_b", "binary_sensor.window_c"]
        _states(host, ids)
        reply = bus.topics("dash:query_result")[-1]
        assert reply["ok"] is True and set(reply["result"]) == {"states"}
        states = reply["result"]["states"]
        assert set(states) == set(ids)
        assert all(set(v) == {"s", "lc"} and v["s"] in ("on", "off") for v in states.values()), "no attributes"
        assert _phases(bus) == ["connecting", "connected"] and bus.topics(STATE) == []
        demo.override_states({"binary_sensor.window_a": "unavailable", "binary_sensor.door_b": None})
        _states(host, ids, request_id="r-2")
        states = bus.topics("dash:query_result")[-1]["result"]["states"]
        assert states["binary_sensor.window_a"]["s"] == "unavailable"
        assert "binary_sensor.door_b" not in states and "binary_sensor.window_c" in states
        await asyncio.sleep(0.1)
        assert _phases(bus)[-1] == "idle", "lingers and lets go like any query"
        demo.stop()

    asyncio.run(scenario())


def test_demo_states_refusals_never_connect():
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), accounts=ACCOUNTS_ALL, idle_seconds=0.05)
        demo.start()
        host = bus.context("host")
        _states(host, ["binary_sensor.x"], account="p-1", user="mallory", request_id="r-1")
        _states(host, [f"binary_sensor.x{i}" for i in range(51)], account="house", request_id="r-2")
        _states(host, ["Not.Valid"], account="house", request_id="r-3")
        _states(host, ["binary_sensor.x", "binary_sensor.x"], account="house", request_id="r-4")
        _states(host, [], account="house", request_id="r-5")
        codes = [r["error"]["code"] for r in bus.topics("dash:query_result")]
        assert codes == ["forbidden", "bad_parameter", "bad_parameter", "bad_parameter", "bad_parameter"]
        assert bus.topics("dash:status") == []
        demo.stop()

    asyncio.run(scenario())


def test_suite_catches_a_connector_with_a_sloppy_states_answer():
    """Names ids nobody asked for and takes any number of them."""

    class Sloppy(DemoConnector):
        def _on_query(self, payload):
            if isinstance(payload, dict) and payload.get("kind") == "states":
                checked = self._check_request(payload)
                if checked:
                    states = {"binary_sensor.unasked": {"s": "on"}}
                    self._reply("dash:query_result", checked[0], {"states": states})
                return
            super()._on_query(payload)

    async def scenario():
        bus = MemoryBus()
        demo = Sloppy(bus.context("demo"), batch_interval=0.01, idle_seconds=LINGER)
        demo.start()
        report = await ConnectorConformance(bus, "demo", stop=demo.stop, quiet_period=0.02, linger=LINGER).run()
        return {c.name for c in report.failures()}

    failed = asyncio.run(scenario())
    assert {
        "states names only requested ids",
        "states: over 50 ids refused",
        "states: malformed id refused",
    } <= failed
    assert "states without want succeeds" not in failed
