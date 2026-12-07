"""H2d: a call or query is demand of its own (CONTRACTS §3).

Behind a load balancer without session affinity the stream lands on instance A
and the action on A or B. These tests pin down the host side (what the gate
does per known phase of the account, how long it waits, how a connector's
``not_connected`` surfaces), that nothing leaks when states arrive for an
account or entity nobody here wants, that personal accounts are only ever
called for their owner, and the two-instance case in one process.
"""

import asyncio

import pytest

from app.logic.connectors import ConnectorError, ConnectorRuntime, ConnectorUse, ControlRule, limits
from app.logic.connectors.demo import ACCOUNT_SCHEMA, DemoConnector
from app.logic.connectors.protocol import CALL, QUERY, STATE, WANT
from app.logic.connectors.sessions import make_scope
from app.testing.bus import MemoryBus
from tests.test_connector_runtime import ACCOUNTS_ALL, NOW, FakeConnector, Sink, World, fake_world, run, until

CONTROL = {"light.kitchen": ControlRule()}


def bare(user, entities=("light.kitchen",), control=None, groups=(), personal_required=False):
    use = ConnectorUse(frozenset(entities), control or CONTROL, personal_required=personal_required)
    return make_scope(user, groups, {"demo": use})


class RecordingPort:
    """A bus port that remembers the timeout of every request."""

    def __init__(self, ctx):
        self._ctx = ctx
        self.timeouts = []

    def subscribe(self, topic):
        return self._ctx.subscribe(topic)

    def emit(self, topic, payload=None, **kwargs):
        self._ctx.emit(topic, payload, **kwargs)

    async def request(self, topic, payload=None, *, reply_topic, timeout=10.0):
        self.timeouts.append(timeout)
        return await self._ctx.request(topic, payload, reply_topic=reply_topic, timeout=timeout)


# ── Host: status → behaviour, timeouts ───────────────────────────────────────


def ok_reply(payload):
    return {"request_id": payload["request_id"], "ok": True, "result": [] if "kind" in payload else None}


async def recording_world(hold=60.0, **hello):
    bus = MemoryBus()
    port = RecordingPort(bus.context("host"))
    rt = ConnectorRuntime(port, want_debounce=0.0, call_timeout=0.2, connect_timeout=0.7, auth_failed_hold=hold)
    rt.start()
    fake = FakeConnector(bus, reply=ok_reply)
    fake.hello(**hello)
    scope = make_scope(
        "bob", [], {"fake": ConnectorUse(frozenset({"light.a", "sensor.t"}), {"light.a": ControlRule()})}
    )
    return bus, port, rt, fake, scope


@pytest.mark.parametrize(
    ("phase", "timeout"),
    [(None, 0.7), ("idle", 0.7), ("connecting", 0.7), ("error", 0.7), ("connected", 0.2)],
)
def test_phase_decides_only_the_wait(phase, timeout):
    async def scenario():
        bus, port, rt, fake, scope = await recording_world()
        if phase is not None:
            fake.status(phase)
        await rt.call(scope, "fake", "light.a", "toggle")
        await rt.query(scope, "fake", "history", {"entity_id": "sensor.t", "from": 0, "to": 5})
        assert port.timeouts == [timeout, timeout]
        assert len(bus.topics(CALL)) == 1 and len(bus.topics(QUERY)) == 1

    run(scenario())


def test_default_timeouts_leave_room_for_a_connect():
    assert limits.CALL_TIMEOUT_SECONDS == 10.0, "unchanged for a connected account"
    assert limits.CONNECT_CALL_TIMEOUT_SECONDS == limits.CONNECT_BUDGET_SECONDS + limits.CALL_TIMEOUT_SECONDS


def test_fresh_auth_failed_is_refused_without_a_request_and_expires():
    async def scenario():
        bus, port, rt, fake, scope = await recording_world(hold=0.1)
        fake.status("auth_failed")
        for attempt in (
            rt.call(scope, "fake", "light.a", "toggle"),
            rt.query(
                scope,
                "fake",
                "history",
                {
                    "entity_id": "sensor.t",
                    "from": 0,
                    "to": 5,
                },
            ),
        ):
            with pytest.raises(ConnectorError) as err:
                await attempt
            assert (err.value.code, err.value.status, err.value.detail) == ("not_connected", 503, "auth_failed")
        assert bus.topics(CALL) == [] and bus.topics(QUERY) == []
        await asyncio.sleep(0.12)
        await rt.call(scope, "fake", "light.a", "toggle")  # stale: one retry goes out
        assert len(bus.topics(CALL)) == 1 and port.timeouts == [0.7]
        fake.status("auth_failed")  # failed again: the same report renews the hold
        with pytest.raises(ConnectorError):
            await rt.call(scope, "fake", "light.a", "toggle")
        assert len(bus.topics(CALL)) == 1

    run(scenario())


@pytest.mark.parametrize("clear", ["status", "restart", "account_removed"])
def test_auth_failed_clears_on_new_status_restart_and_account_change(clear):
    async def scenario():
        bus, _port, rt, fake, scope = await recording_world(account_schema=ACCOUNT_SCHEMA)
        account = {"id": "home", "label": "Home", "scope": "shared", "groups": [], "default": True}
        fake.ctx.emit("dash:accounts", {"connector": "fake", "accounts": [account]})
        fake.status("auth_failed", account="home")
        with pytest.raises(ConnectorError):
            await rt.call(scope, "fake", "light.a", "toggle")
        if clear == "status":
            fake.status("idle", account="home")  # e.g. the connector stored new credentials
        elif clear == "restart":
            fake.hello(account_schema=ACCOUNT_SCHEMA)  # same declaration: a restart forgets every phase
        else:
            fake.ctx.emit("dash:accounts", {"connector": "fake", "accounts": [{**account, "id": "home2"}]})
        await rt.call(scope, "fake", "light.a", "toggle")
        assert bus.topics(CALL)[-1]["account"] == ("home2" if clear == "account_removed" else "home")

    run(scenario())


@pytest.mark.parametrize("topic", ["call", "query"])
def test_connector_not_connected_is_503_not_rejected(topic):
    def reply(payload):
        return {"request_id": payload["request_id"], "ok": False, "error": {"code": "not_connected", "message": "x"}}

    async def scenario():
        _bus, rt, _fake, scope = await fake_world(reply)
        with pytest.raises(ConnectorError) as err:
            if topic == "call":
                await rt.call(scope, "fake", "light.a", "toggle")
            else:
                await rt.query(scope, "fake", "history", {"entity_id": "sensor.t", "from": 0, "to": 5})
        assert (err.value.code, err.value.status, err.value.detail) == ("not_connected", 503, None)

    run(scenario())


@pytest.mark.parametrize("code", ["unknown_entity", "forbidden", "bad_parameter", "not_connected_x"])
def test_other_connector_codes_stay_rejected(code):
    def reply(payload):
        return {"request_id": payload["request_id"], "ok": False, "error": {"code": code}}

    async def scenario():
        _bus, rt, _fake, scope = await fake_world(reply)
        with pytest.raises(ConnectorError) as err:
            await rt.call(scope, "fake", "light.a", "toggle")
        assert (err.value.code, err.value.status, err.value.detail) == ("rejected", 502, code)

    run(scenario())


def test_demo_at_its_cap_answers_not_connected():
    async def scenario():
        w = World()
        w.demo._max_connections = 0
        await w.start()
        for attempt in (
            w.rt.call(bare("bob"), "demo", "light.kitchen", "toggle"),
            w.rt.query(bare("bob"), "demo", "history", {"entity_id": "light.kitchen", "from": 0, "to": 5}),
        ):
            with pytest.raises(ConnectorError) as err:
                await attempt
            assert (err.value.code, err.value.status) == ("not_connected", 503)
        assert w.rt.registry.status("demo", "house").phase == "error"

    run(scenario())


# ── Calls and queries without a session ──────────────────────────────────────


def test_call_and_query_without_session_connect_on_demand_and_release():
    async def scenario():
        w = await World().start()
        scope = bare("bob", ["light.kitchen", "sensor.power"])
        await w.rt.call(scope, "demo", "light.kitchen", "toggle")
        history = await w.rt.query(scope, "demo", "history", {"entity_id": "sensor.power", "from": 0, "to": 60})
        assert len(history) == 4
        assert w.rt.registry.status("demo", "house").phase == "connected"
        assert w.wants() == [], "no want: the host asked for nothing"
        await until(lambda: w.rt.registry.status("demo", "house").phase == "idle")  # demo linger 0.05 s

    run(scenario())


def test_no_state_leak_without_sessions():
    async def scenario():
        w = await World().start()
        await w.rt.call(bare("bob"), "demo", "light.kitchen", "toggle")
        await asyncio.sleep(0.05)
        assert w.bus.topics(STATE) == [], "the demo sends nothing nobody wants"
        # A connector that sends anyway: nothing is kept, nothing reaches anyone.
        for i in range(50):
            w.bus.emit(
                STATE,
                {
                    "connector": "demo",
                    "account": "house",
                    "full": False,
                    "changes": {f"light.x{i}": {"s": "on", "a": {}, "lc": 1}},
                },
            )
        assert w.rt._stores.keys() == []
        assert w.bus.errors == []

    run(scenario())


def test_state_after_a_call_reaches_only_sessions_that_show_the_entity():
    async def scenario():
        w = await World().start()
        # dave and erin resolve to the same shared account as bob ("house").
        _dave, dave_sink = w.open("dave", [], ["sensor.power"])
        _erin, erin_sink = w.open("erin", [], ["light.kitchen"])
        # alice (personal account) shows the kitchen too, on another account.
        _alice, alice_sink = w.open("alice", ["family"], ["light.kitchen"])
        await until(lambda: dave_sink.frames and erin_sink.frames and alice_sink.frames)
        before = erin_sink.merged()["demo/light.kitchen"]["s"]
        dave_frames, alice_frames = len(dave_sink.frames), len(alice_sink.frames)

        await w.rt.call(
            bare("bob", ["light.kitchen", "light.cellar"], {"light.cellar": ControlRule(), **CONTROL}),
            "demo",
            "light.cellar",
            "toggle",
        )
        await w.rt.call(bare("bob"), "demo", "light.kitchen", "toggle")
        await until(lambda: erin_sink.merged()["demo/light.kitchen"]["s"] != before)  # as today
        await asyncio.sleep(0.05)
        assert len(dave_sink.frames) == dave_frames, "dave does not show the kitchen or the cellar"
        assert len(alice_sink.frames) == alice_frames, "another account"
        assert all("demo/light.cellar" not in frame for frame in erin_sink.frames)
        # A forged state for the cellar (nobody here wants it) is not stored either.
        w.bus.emit(
            STATE,
            {
                "connector": "demo",
                "account": "house",
                "full": False,
                "changes": {"light.cellar": {"s": "on", "a": {}, "lc": 1}},
            },
        )
        stores = {key.account: len(w.rt._stores.get(key)) for key in w.rt._stores.keys()}
        assert stores["house"] == 2  # sensor.power + light.kitchen, no cellar

    run(scenario())


# ── Personal accounts ────────────────────────────────────────────────────────


def test_personal_accounts_are_only_ever_called_for_their_owner():
    async def scenario():
        bob_own = {
            "id": "p-b07",
            "label": "Bob privat",
            "scope": "personal",
            "owner": "bob",
            "groups": [],
            "default": False,
        }
        w = await World().start()
        personal = bare("bob", personal_required=True)
        with pytest.raises(ConnectorError) as err:  # bob has no personal account
            await w.rt.call(personal, "demo", "light.kitchen", "toggle")
        assert err.value.code == "no_access"
        await w.rt.call(bare("bob"), "demo", "light.kitchen", "toggle")  # not required: shared
        w.demo.set_accounts([*ACCOUNTS_ALL, bob_own])
        await w.bus.settle()
        await w.rt.call(personal, "demo", "light.kitchen", "toggle")
        await w.rt.query(personal, "demo", "history", {"entity_id": "light.kitchen", "from": 0, "to": 5})
        await w.rt.call(bare("alice", groups=["family"], personal_required=True), "demo", "light.kitchen", "toggle")
        sent = [(m["account"], m["user"]) for m in w.bus.topics(CALL) + w.bus.topics(QUERY)]
        assert sorted(set(sent)) == [("house", "bob"), ("p-b07", "bob"), ("p-x91", "alice")]
        # The system key (personal=False) never resolves a personal account, even named "alice".
        system = make_scope("alice", [], {"demo": ConnectorUse(frozenset({"light.kitchen"}), CONTROL)}, personal=False)
        await w.rt.call(system, "demo", "light.kitchen", "toggle")
        assert w.bus.topics(CALL)[-1]["account"] == "house"
        assert w.bus.errors == []

    run(scenario())


# ── Two instances, one process ───────────────────────────────────────────────


def test_twenty_actions_alternating_between_two_instances():
    """Instance A has the stream, the actions land on A and B in turns. Each
    instance has its own bus, runtime and demo connector (as in the core: the
    bus is per process). The two demos invent their states independently —
    expected, see the demo's docstring; a real connector reads the device."""

    async def scenario():
        instances = []
        for _ in range(2):
            bus = MemoryBus()
            rt = ConnectorRuntime(bus.context("host"), want_debounce=0.01, call_timeout=0.5)
            demo = DemoConnector(bus.context("demo"), accounts=ACCOUNTS_ALL, clock=lambda: NOW, batch_interval=0.01)
            rt.start()
            demo.start()
            await bus.settle()
            instances.append((bus, rt))
        (bus_a, rt_a), (bus_b, rt_b) = instances
        sink = Sink()
        session = rt_a.open_session(bare("bob"), sink)
        await until(lambda: sink.frames)

        results = []
        for i in range(20):
            rt = rt_a if i % 2 == 0 else rt_b
            results.append(await rt.call(bare("bob"), "demo", "light.kitchen", "toggle"))
        assert results == [None] * 20
        await until(lambda: len(sink.frames) >= 2)  # the stream on A sees A's switches
        assert len(bus_a.topics(CALL)) == len(bus_b.topics(CALL)) == 10
        assert bus_b.topics(WANT) == [], "instance B never had a stream"
        assert rt_b.registry.status("demo", "house").phase == "connected"
        rt_a.close_session(session)
        assert bus_a.errors == [] and bus_b.errors == []

    run(scenario())


def test_window_check_on_the_instance_without_any_stream():
    """H2e: the stream lives on A, the away request lands on B. B has no
    session and wants nothing, yet its ``states`` query connects on demand
    and gets the states."""
    from app.logic.host.openings import Opening, check_openings

    async def scenario():
        instances = []
        for _ in range(2):
            bus = MemoryBus()
            rt = ConnectorRuntime(bus.context("host"), want_debounce=0.01, call_timeout=0.5)
            demo = DemoConnector(bus.context("demo"), accounts=ACCOUNTS_ALL, clock=lambda: NOW, batch_interval=0.01)
            rt.start()
            demo.start()
            await bus.settle()
            instances.append((bus, rt, demo))
        (bus_a, rt_a, _demo_a), (bus_b, rt_b, demo_b) = instances
        ids = ["binary_sensor.window_example", "binary_sensor.door_example"]
        reading = make_scope("bob", [], {"demo": ConnectorUse(frozenset(ids))})
        sink = Sink()
        session = rt_a.open_session(reading, sink)
        await until(lambda: sink.frames)

        demo_b.override_states({ids[0]: "on", ids[1]: "off"})
        openings = [Opening(f"demo/{ids[0]}", "Fenster"), Opening(f"demo/{ids[1]}", None)]
        report = await check_openings(rt_b, reading, openings)
        assert report == [{"entity": f"demo/{ids[0]}", "name": "Fenster", "state": "open"}]
        assert [q["kind"] for q in bus_b.topics(QUERY)] == ["states"]
        assert bus_b.topics(WANT) == [], "instance B never had a stream"
        assert rt_b.registry.status("demo", "house").phase == "connected"
        assert bus_a.topics(QUERY) == []
        rt_a.close_session(session)
        assert bus_a.errors == [] and bus_b.errors == []

    run(scenario())
