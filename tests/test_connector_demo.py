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
    {"id": "p-1", "label": "Mine", "scope": "personal", "owner": "alice", "groups": [], "default": False},
]


def conformance(**demo_kwargs):
    async def scenario():
        bus = MemoryBus()
        demo = DemoConnector(bus.context("demo"), clock=lambda: 1_765_000_000.0, batch_interval=0.01, **demo_kwargs)
        demo.start()
        report = await ConnectorConformance(
            bus, "demo", stop=demo.stop, remove_entity=demo.remove_entity, quiet_period=0.05
        ).run()
        return report, bus

    return asyncio.run(scenario())


def test_demo_with_accounts_is_conformant():
    report, bus = conformance(accounts=ACCOUNTS_ALL)
    report.assert_ok()
    assert all(check.passed is True for check in report.checks), report.checks
    assert bus.errors == []


def test_demo_without_schema_is_conformant():
    report, _bus = conformance()
    report.assert_ok()
    skipped = {c.name for c in report.checks if c.passed is None}
    assert skipped == {"call: foreign personal account refused"}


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
