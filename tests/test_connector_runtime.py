"""Connector runtime end to end on the in-memory bus.

Cast: the ``demo`` connector with three accounts — a shared default
(``house``), a shared account assigned to the group ``family`` (``grp-7``)
and alice's personal account (``p-x91``). alice is in ``family``; bob is
not; carol is in ``family``. Ids differ from labels so a leaked id is
detectable in serialized output.
"""

import asyncio
import json

import pytest

from app.logic.connectors import ConnectorError, ConnectorRuntime, ConnectorUse, ControlRule
from app.logic.connectors.demo import DemoConnector
from app.logic.connectors.protocol import (
    ACCOUNTS,
    BYE,
    CALL,
    CALL_RESULT,
    DISCOVER,
    HELLO,
    QUERY,
    QUERY_RESULT,
    STATE,
    WANT,
)
from app.logic.connectors.sessions import make_scope, split_ref
from app.testing.bus import MemoryBus

NOW = 1_765_000_000.0
HOUSE = {"id": "house", "label": "House", "scope": "shared", "groups": [], "default": True}
FAMILY = {"id": "grp-7", "label": "Family", "scope": "shared", "groups": ["family"], "default": False}
ALICE = {"id": "p-x91", "label": "Alice privat", "scope": "personal", "owner": "alice", "groups": [], "default": False}
ACCOUNTS_ALL = [HOUSE, FAMILY, ALICE]
SECRET_IDS = ("p-x91", "grp-7")


class Sink:
    def __init__(self):
        self.frames = []
        self.statuses = []
        self.resyncs = 0

    def states(self, changes):
        self.frames.append(changes)

    def status(self, connectors):
        self.statuses.append(connectors)

    def resync(self):
        self.resyncs += 1

    def merged(self):
        out = {}
        for frame in self.frames:
            out.update(frame)
        return out


async def until(predicate, timeout=1.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.005)


class World:
    def __init__(self, accounts=ACCOUNTS_ALL, debounce=0.01, timeout=0.3):
        self.bus = MemoryBus()
        self.rt = ConnectorRuntime(self.bus.context("host"), want_debounce=debounce, call_timeout=timeout)
        self.demo = DemoConnector(
            self.bus.context("demo"), accounts=accounts, clock=lambda: NOW, batch_interval=0.01, idle_seconds=0.05
        )

    async def start(self):
        self.rt.start()
        self.demo.start()
        await self.bus.settle()
        return self

    def open(self, user, groups=(), entities=("light.kitchen",), control=None, personal_required=False):
        use = ConnectorUse(entities=frozenset(entities), control=control or {}, personal_required=personal_required)
        sink = Sink()
        session = self.rt.open_session(make_scope(user, groups, {"demo": use}), sink)
        return session, sink

    def wants(self, account=None):
        return [w for w in self.bus.topics(WANT) if account is None or w["account"] == account]

    def last_want(self, account):
        sent = self.wants(account)
        return sent[-1]["entities"] if sent else None


def run(coro):
    return asyncio.run(coro)


CONTROL = {"light.kitchen": ControlRule()}


# ── End to end ───────────────────────────────────────────────────────────────


def test_end_to_end_isolation_between_accounts_and_sessions():
    async def scenario():
        w = await World().start()
        alice, alice_sink = w.open("alice", ["family"], ["light.kitchen", "sensor.power"], CONTROL)
        bob, bob_sink = w.open("bob", [], ["light.kitchen"], CONTROL)
        carol, carol_sink = w.open("carol", ["family"], ["light.kitchen"])
        await until(lambda: alice_sink.frames and bob_sink.frames and carol_sink.frames)

        assert w.last_want("p-x91") == ["light.kitchen", "sensor.power"]
        assert w.last_want("house") == ["light.kitchen"]
        assert w.last_want("grp-7") == ["light.kitchen"]
        # Same entity, three accounts, three different states.
        names = {
            "alice": alice_sink.merged()["demo/light.kitchen"]["a"]["friendly_name"],
            "bob": bob_sink.merged()["demo/light.kitchen"]["a"]["friendly_name"],
            "carol": carol_sink.merged()["demo/light.kitchen"]["a"]["friendly_name"],
        }
        assert names == {"alice": "kitchen (Alice privat)", "bob": "kitchen (House)", "carol": "kitchen (Family)"}
        assert "demo/sensor.power" not in bob_sink.merged()

        # alice switches her lamp: only alice sees it.
        before = {s: len(k.frames) for s, k in (("bob", bob_sink), ("carol", carol_sink))}
        state = w.rt.snapshot(alice)["states"]["demo/light.kitchen"]["s"]
        await w.rt.call(alice, "demo", "light.kitchen", "toggle", {})
        await until(lambda: alice_sink.merged()["demo/light.kitchen"]["s"] != state)
        await asyncio.sleep(0.05)
        assert {s: len(k.frames) for s, k in (("bob", bob_sink), ("carol", carol_sink))} == before

        # Nothing that leaves toward a browser carries an account id.
        for session in (alice, bob, carol):
            dumped = json.dumps(w.rt.snapshot(session))
            assert not any(i in dumped for i in SECRET_IDS)
        dumped = json.dumps([alice_sink.frames, alice_sink.statuses, w.rt.describe(alice.scope)])
        assert not any(i in dumped for i in SECRET_IDS)
        assert w.rt.views(alice) == [
            {"connector": "demo", "access": "ok", "account_kind": "personal", "phase": "connected"}
        ]
        assert w.bus.errors == []

    run(scenario())


def test_personal_account_is_wanted_only_while_its_owner_has_a_session():
    async def scenario():
        w = await World().start()
        first, _ = w.open("alice", ["family"], ["light.kitchen"])
        second, _ = w.open("alice", ["family"], ["light.hall"])
        bob, _ = w.open("bob", [], ["light.kitchen"])
        await until(lambda: w.last_want("p-x91") == ["light.hall", "light.kitchen"])
        w.rt.close_session(first)
        await until(lambda: w.last_want("p-x91") == ["light.hall"])
        w.rt.close_session(second)
        await until(lambda: w.last_want("p-x91") == [])
        assert w.last_want("house") == ["light.kitchen"]  # bob untouched
        # The connector disconnects after its idle time.
        await until(lambda: any(s.get("phase") == "idle" for s in w.bus.topics("dash:status")))
        w.rt.close_session(bob)
        await until(lambda: w.last_want("house") == [])
        # No want for a personal account was ever sent while bob alone was open.
        assert all(want["entities"] == [] for want in w.wants("p-x91")[-1:])

    run(scenario())


def test_personal_required_and_missing_access():
    async def scenario():
        w = await World().start()
        bob, _sink = w.open("bob", [], ["light.kitchen"], personal_required=True)
        await asyncio.sleep(0.05)
        assert w.rt.views(bob) == [{"connector": "demo", "access": "personal_required", "phase": "idle"}]
        assert w.wants() == []
        assert w.rt.snapshot(bob)["states"] == {}
        with pytest.raises(ConnectorError) as err:
            await w.rt.call(bob, "demo", "light.kitchen", "toggle")
        assert err.value.code == "no_access"

        w2 = await World(accounts=[FAMILY]).start()
        dave, _ = w2.open("dave", ["other"])
        assert w2.rt.views(dave)[0]["access"] == "missing"

    run(scenario())


def test_re_resolution_when_accounts_change():
    async def scenario():
        w = await World().start()
        alice, sink = w.open("alice", ["family"], ["light.kitchen"])
        await until(lambda: sink.frames)
        assert w.rt.views(alice)[0]["account_kind"] == "personal"

        # alice's personal account is removed while in use → she moves to her group's account.
        w.demo.set_accounts([HOUSE, FAMILY])
        await w.bus.settle()
        assert sink.resyncs == 1
        assert w.rt.views(alice)[0]["account_kind"] == "shared"
        await until(lambda: w.last_want("p-x91") == [] and w.last_want("grp-7") == ["light.kitchen"])
        await until(lambda: "Family" in json.dumps(w.rt.snapshot(alice)))

        # The group assignment goes away too → default.
        w.demo.set_accounts([HOUSE, {**FAMILY, "groups": []}])
        await w.bus.settle()
        assert sink.resyncs == 2
        await until(lambda: w.last_want("house") == ["light.kitchen"] and w.last_want("grp-7") == [])

        # An account change that does not touch alice's binding only refreshes status.
        w.demo.set_accounts([HOUSE, {**FAMILY, "groups": [], "label": "Renamed"}])
        await w.bus.settle()
        assert sink.resyncs == 2 and sink.statuses

    run(scenario())


def test_accounts_change_during_debounce_sends_only_the_final_want():
    async def scenario():
        w = await World(debounce=10).start()
        w.open("alice", ["family"], ["light.kitchen"])
        w.demo.set_accounts([HOUSE, FAMILY])  # before the debounce window closed
        await w.bus.settle()
        assert w.wants() == []
        w.rt.flush_wants()
        assert [(x["account"], x["entities"]) for x in w.wants()] == [("grp-7", ["light.kitchen"])]

    run(scenario())


def test_invalid_account_list_fails_closed():
    async def scenario():
        w = await World().start()
        alice, sink = w.open("alice", ["family"])
        await until(lambda: sink.frames)
        w.bus.emit(ACCOUNTS, {"connector": "demo", "accounts": [HOUSE, HOUSE]})  # duplicate ids
        await w.bus.settle()
        assert w.rt.views(alice)[0]["access"] == "missing"
        assert sink.resyncs == 1
        await until(lambda: w.last_want("p-x91") == [])
        assert w.bus.errors == []

    run(scenario())


def test_status_reaches_only_bound_sessions():
    async def scenario():
        w = await World().start()
        _alice, alice_sink = w.open("alice", ["family"])
        _bob, bob_sink = w.open("bob")
        await until(lambda: alice_sink.frames and bob_sink.frames)
        bob_before = len(bob_sink.statuses)
        w.bus.emit("dash:status", {"connector": "demo", "account": "p-x91", "phase": "auth_failed", "error": "401"})
        assert alice_sink.statuses[-1][0]["phase"] == "auth_failed" and alice_sink.statuses[-1][0]["error"] == "401"
        assert len(bob_sink.statuses) == bob_before
        assert w.rt.health() == ("degraded", ["demo: auth_failed"])
        # Status for an account the connector never listed is dropped.
        w.bus.emit("dash:status", {"connector": "demo", "account": "ghost", "phase": "error"})
        assert w.rt.registry.status("demo", "ghost") is None

    run(scenario())


def test_health_without_connectors_is_ok():
    async def scenario():
        bus = MemoryBus()
        rt = ConnectorRuntime(bus.context("host"))
        rt.start()
        assert rt.health() == ("ok", ["no connectors"])

    run(scenario())


# ── Calls ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("connector", "entity", "action", "data", "kwargs", "code"),
    [
        ("other", "light.kitchen", "toggle", {}, {}, "connector_not_in_dashboard"),
        ("demo", "Light.Kitchen", "toggle", {}, {}, "bad_entity"),
        ("demo", "light.cellar", "toggle", {}, {}, "entity_not_in_dashboard"),
        ("demo", "sensor.power", "toggle", {}, {}, "not_controllable"),
        ("demo", "light.hall", "toggle", {}, {}, "readonly"),
        ("demo", "light.desk", "toggle", {}, {}, "action_not_allowed"),
        ("demo", "cover.blind", "open_cover", {}, {}, "confirmation_required"),
        ("demo", "light.kitchen", "explode", {}, {}, "action_not_declared"),
        ("demo", "light.kitchen", "turn_on", {"brightness_pct": 400}, {}, "bad_parameter"),
        ("demo", "light.kitchen", "turn_on", {"entity_id": "light.other"}, {}, "bad_parameter"),
        ("demo", "light.kitchen", "turn_on", "loud", {}, "bad_parameter"),
    ],
)
def test_call_rejections(connector, entity, action, data, kwargs, code):
    async def scenario():
        w = await World().start()
        control = {
            "light.kitchen": ControlRule(),
            "light.hall": ControlRule(readonly=True),
            "light.desk": ControlRule(actions=frozenset({"turn_on"})),
            "cover.blind": ControlRule(confirm=True),
        }
        entities = ["light.kitchen", "light.hall", "light.desk", "cover.blind", "sensor.power"]
        session, sink = w.open("bob", [], entities, control)
        await until(lambda: sink.frames)
        calls_before = len(w.bus.topics(CALL))
        with pytest.raises(ConnectorError) as err:
            await w.rt.call(session, connector, entity, action, data, **kwargs)
        assert err.value.code == code
        assert len(w.bus.topics(CALL)) == calls_before  # refused before anything reached the bus

    run(scenario())


def test_call_succeeds_with_rebuilt_payload_and_confirmation():
    async def scenario():
        w = await World().start()
        control = {"cover.blind": ControlRule(confirm=True), "light.kitchen": ControlRule()}
        session, sink = w.open("bob", [], ["cover.blind", "light.kitchen"], control)
        await until(lambda: sink.frames)
        await w.rt.call(session, "demo", "cover.blind", "set_cover_position", {"position": 0.0}, confirmed=True)
        sent = w.bus.topics(CALL)[-1]
        assert sent["data"] == {"position": 0} and isinstance(sent["data"]["position"], int)
        assert sent["user"] == "bob" and sent["account"] == "house"
        await until(lambda: sink.merged().get("demo/cover.blind", {}).get("s") == "closed")

    run(scenario())


def test_call_default_deny_without_control_rules():
    async def scenario():
        w = await World().start()
        session, sink = w.open("bob", [], ["light.kitchen"])
        await until(lambda: sink.frames)
        with pytest.raises(ConnectorError) as err:
            await w.rt.call(session, "demo", "light.kitchen", "toggle")
        assert err.value.code == "not_controllable"

    run(scenario())


def test_call_not_connected_and_connector_unavailable_and_closed_session():
    async def scenario():
        w = await World().start()
        scope = make_scope("bob", [], {"demo": ConnectorUse(frozenset({"light.kitchen"}), CONTROL)})
        with pytest.raises(ConnectorError) as err:  # no stream → the account is not connected
            await w.rt.call(scope, "demo", "light.kitchen", "toggle")
        assert err.value.code == "not_connected"

        session, sink = w.open("bob", [], ["light.kitchen"], CONTROL)
        await until(lambda: sink.frames)
        w.demo.stop()  # bye
        await w.bus.settle()
        with pytest.raises(ConnectorError) as err:
            await w.rt.call(session, "demo", "light.kitchen", "toggle")
        assert err.value.code == "no_access"  # no accounts any more
        assert w.rt.views(session)[0] == {
            "connector": "demo",
            "access": "missing",
            "phase": "error",
            "error": "connector_unavailable",
        }
        w.rt.close_session(session)
        with pytest.raises(ConnectorError) as err:
            await w.rt.call(session, "demo", "light.kitchen", "toggle")
        assert err.value.code == "session_closed"

    run(scenario())


class FakeConnector:
    """A raw connector on the bus whose replies the test controls."""

    def __init__(self, bus, *, name="fake", capabilities=("state", "actions", "image", "history"), reply=None):
        self.ctx = bus.context(name)
        self.name = name
        self.reply = reply  # callable(payload) -> reply payload | None
        self.capabilities = list(capabilities)
        self.ctx.subscribe(CALL)(self._on_request(CALL_RESULT))
        self.ctx.subscribe(QUERY)(self._on_request(QUERY_RESULT))

    def hello(self, **overrides):
        payload = {
            "connector": self.name,
            "name": "Fake",
            "version": "0.1.0",
            "domains": ["light", "image", "sensor"],
            "capabilities": self.capabilities,
            "actions": {"light": {"toggle": {}}},
        }
        payload.update(overrides)
        self.ctx.emit(HELLO, payload)

    def status(self, phase="connected", account="default"):
        self.ctx.emit("dash:status", {"connector": self.name, "account": account, "phase": phase})

    def state(self, changes, full=False, account="default", **extra):
        self.ctx.emit(STATE, {"connector": self.name, "account": account, "full": full, "changes": changes, **extra})

    def _on_request(self, reply_topic):
        async def handler(payload):
            if payload.get("connector") != self.name or self.reply is None:
                return
            answer = self.reply(payload)
            if asyncio.iscoroutine(answer):
                answer = await answer
            if answer is not None:
                self.ctx.emit(reply_topic, answer)

        return handler


async def fake_world(reply=None, hello=None, **kwargs):
    bus = MemoryBus()
    rt = ConnectorRuntime(bus.context("host"), want_debounce=0.0, call_timeout=0.2)
    rt.start()
    fake = FakeConnector(bus, reply=reply, **kwargs)
    fake.hello(**(hello or {}))
    fake.status()
    entities = frozenset({"light.a", "image.qr", "sensor.t"})
    scope = make_scope("bob", [], {"fake": ConnectorUse(entities, {"light.a": ControlRule()})})
    return bus, rt, fake, scope


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (None, "timeout"),
        (lambda p: {"request_id": "not-yours", "ok": True}, "timeout"),
        (lambda p: {"request_id": p["request_id"], "ok": "maybe"}, "bad_reply"),
        (lambda p: {"request_id": p["request_id"], "ok": True, "result": "x" * 600_000}, "bad_reply"),
        (lambda p: {"request_id": p["request_id"], "ok": False, "error": {"code": "forbidden"}}, "rejected"),
    ],
)
def test_call_reply_handling(reply, code):
    async def scenario():
        bus, rt, _fake, scope = await fake_world(reply)
        with pytest.raises(ConnectorError) as err:
            await rt.call(scope, "fake", "light.a", "toggle")
        assert err.value.code == code
        if code == "rejected":
            assert err.value.detail == "forbidden"
        assert bus.errors == []

    run(scenario())


def test_capability_missing():
    async def scenario():
        _bus, rt, _fake, scope = await fake_world(capabilities=("state",))
        with pytest.raises(ConnectorError) as err:
            await rt.call(scope, "fake", "light.a", "toggle")
        assert err.value.code == "capability_missing"
        with pytest.raises(ConnectorError) as err:
            await rt.query(scope, "fake", "image", {"entity_id": "image.qr"})
        assert err.value.code == "capability_missing"

    run(scenario())


def test_session_closed_while_call_in_flight():
    async def scenario():
        release = asyncio.Event()

        async def slow(payload):
            await release.wait()
            return {"request_id": payload["request_id"], "ok": True, "result": {"done": True}}

        bus, rt, _fake, _scope = await fake_world(slow)
        session = rt.open_session(
            make_scope("bob", [], {"fake": ConnectorUse(frozenset({"light.a"}), {"light.a": ControlRule()})}), Sink()
        )
        task = asyncio.create_task(rt.call(session, "fake", "light.a", "toggle"))
        await bus.settle()
        rt.close_session(session)
        release.set()
        assert await task == {"done": True}  # the action ran; the caller learns it
        with pytest.raises(ConnectorError) as err:
            await rt.call(session, "fake", "light.a", "toggle")
        assert err.value.code == "session_closed"
        assert bus.errors == []

    run(scenario())


def test_call_pinned_to_account_when_accounts_change_in_flight():
    async def scenario():
        release = asyncio.Event()

        async def slow(payload):
            await release.wait()
            return {"request_id": payload["request_id"], "ok": True, "result": None}

        schema = {"fields": [], "personal": True, "test": False}
        bus, rt, fake, _scope = await fake_world(slow, hello={"account_schema": schema})
        fake.ctx.emit(ACCOUNTS, {"connector": "fake", "accounts": [HOUSE, ALICE]})
        fake.status(account="p-x91")
        fake.status(account="house")
        use = ConnectorUse(frozenset({"light.a"}), {"light.a": ControlRule()})
        session = rt.open_session(make_scope("alice", [], {"fake": use}), Sink())
        task = asyncio.create_task(rt.call(session, "fake", "light.a", "toggle"))
        await bus.settle()
        fake.ctx.emit(ACCOUNTS, {"connector": "fake", "accounts": [HOUSE]})  # alice's account goes away
        release.set()
        assert await task is None
        assert bus.topics(CALL)[-1]["account"] == "p-x91"  # sent where it was resolved
        await rt.call(session, "fake", "light.a", "toggle")
        assert bus.topics(CALL)[-1]["account"] == "house"  # the next one follows the new resolution

    run(scenario())


# ── Queries ──────────────────────────────────────────────────────────────────


def test_queries_against_demo():
    async def scenario():
        w = await World().start()
        entities = ["calendar.family", "todo.shopping", "image.qr", "sensor.power"]
        session, sink = w.open("bob", [], entities)
        await until(lambda: sink.frames)
        history = await w.rt.query(session, "demo", "history", {"entity_id": "sensor.power", "from": 0, "to": 3600})
        assert len(history) == 4
        cal = await w.rt.query(
            session, "demo", "calendar", {"entity_id": "calendar.family", "from": NOW, "to": NOW + 86400}
        )
        assert cal[0]["summary"] == "Beispieltermin"
        assert len(await w.rt.query(session, "demo", "todo", {"entity_id": "todo.shopping"})) == 2
        image = await w.rt.query(session, "demo", "image", {"entity_id": "image.qr"})
        assert image["content_type"] == "image/png"
        with pytest.raises(ConnectorError) as refused:
            await w.rt.query(session, "demo", "registries", {})
        assert refused.value.code == "manage_required"
        editor = make_scope("bob", [], {"demo": ConnectorUse(frozenset(entities))}, manage=True)
        assert "areas" in await w.rt.query(editor, "demo", "registries", {})

    run(scenario())


@pytest.mark.parametrize(
    ("kind", "params", "code"),
    [
        ("shell", {}, "bad_query"),
        ("history", [], "bad_parameter"),
        ("history", {"entity_id": "sensor.power"}, "bad_parameter"),
        ("history", {"entity_id": "sensor.power", "from": 10, "to": 5}, "bad_parameter"),
        ("history", {"entity_id": "sensor.power", "from": 0, "to": 8 * 86400}, "bad_parameter"),
        ("history", {"entity_id": "sensor.power", "from": "a", "to": 5}, "bad_parameter"),
        ("history", {"entity_id": "sensor.secret", "from": 0, "to": 5}, "entity_not_in_dashboard"),
        ("calendar", {"entity_id": "sensor.power", "from": 0, "to": 5}, "bad_parameter"),
        ("todo", {"entity_id": "todo.shopping", "extra": 1}, "bad_parameter"),
        ("image", {"entity_id": "sensor.power"}, "bad_parameter"),
        ("registries", {"filter": "x"}, "manage_required"),
    ],
)
def test_query_rejections(kind, params, code):
    async def scenario():
        w = await World().start()
        session, sink = w.open("bob", [], ["sensor.power", "todo.shopping"])
        await until(lambda: sink.frames)
        with pytest.raises(ConnectorError) as err:
            await w.rt.query(session, "demo", kind, params)
        assert err.value.code == code

    run(scenario())


@pytest.mark.parametrize(
    "result",
    [
        {"content_type": "image/svg+xml", "data": "PHN2Zz4="},
        {"content_type": "image/png", "data": "not base64!"},
        {"content_type": "image/png", "data": ""},
        {"content_type": "image/png", "data": "aGk=", "url": "http://x"},
        ["not", "an", "image"],
    ],
)
def test_image_results_are_checked(result):
    async def scenario():
        _bus, rt, _fake, scope = await fake_world(
            lambda p: {"request_id": p["request_id"], "ok": True, "result": result}
        )
        with pytest.raises(ConnectorError) as err:
            await rt.query(scope, "fake", "image", {"entity_id": "image.qr"})
        assert err.value.code == "bad_reply"

    run(scenario())


def test_history_result_shape_checked():
    async def scenario():
        _bus, rt, _fake, scope = await fake_world(lambda p: {"request_id": p["request_id"], "ok": True, "result": {}})
        with pytest.raises(ConnectorError) as err:
            await rt.query(scope, "fake", "history", {"entity_id": "sensor.t", "from": 0, "to": 1})
        assert err.value.code == "bad_reply"

    run(scenario())


# ── Hostile and broken connectors ────────────────────────────────────────────


def test_hostile_state_payloads_are_dropped_without_errors():
    async def scenario():
        bus, rt, fake, _scope = await fake_world()
        sink = Sink()
        session = rt.open_session(make_scope("bob", [], {"fake": ConnectorUse(frozenset({"light.a"}))}), sink)
        await bus.settle()
        good = {"s": "on", "a": {}, "lc": 1}
        fake.state({"light.a": {"s": "on", "a": {"x": "y" * 20_000}, "lc": 1}})  # oversized
        fake.state({"light.a": {"s": 1, "a": {}, "lc": 1}})  # wrong type
        fake.state({"light.a": good}, account="ghost")  # unknown account
        fake.ctx.emit(STATE, {"connector": "nobody", "account": "default", "full": False, "changes": {"light.a": good}})
        fake.state({"light.a": good}, _origin="peer-2")  # relayed from another instance
        fake.ctx.emit(STATE, "garbage")
        fake.ctx.emit(STATE, None)
        assert sink.frames == []
        fake.state({"light.a": good, "lock.front": {"s": "unlocked", "a": {}, "lc": 1}})  # one unrequested
        assert sink.frames == [{"fake/light.a": good}]
        assert "fake/lock.front" not in rt.snapshot(session)["states"]
        assert bus.errors == []

    run(scenario())


def test_shared_payload_mutation_after_delivery_does_not_leak_in():
    async def scenario():
        _bus, rt, fake, _scope = await fake_world()
        sink = Sink()
        session = rt.open_session(make_scope("bob", [], {"fake": ConnectorUse(frozenset({"light.a"}))}), sink)
        payload = {
            "connector": "fake",
            "account": "default",
            "full": True,
            "changes": {"light.a": {"s": "on", "a": {"l": [1]}, "lc": 1}},
        }
        fake.ctx.emit(STATE, payload)
        payload["changes"]["light.a"]["a"]["l"].append(2)
        sink.frames[0]["fake/light.a"]["s"] = "tampered"
        assert rt.snapshot(session)["states"]["fake/light.a"] == {"s": "on", "a": {"l": [1]}, "lc": 1}

    run(scenario())


def test_states_for_an_account_nobody_here_wants_are_dropped():
    async def scenario():
        w = await World().start()
        _bob, sink = w.open("bob")
        await until(lambda: sink.frames)
        # Someone pushes states for alice's personal account although alice has no session.
        w.bus.emit(
            STATE,
            {
                "connector": "demo",
                "account": "p-x91",
                "full": True,
                "changes": {"light.kitchen": {"s": "on", "a": {}, "lc": 1}},
            },
        )
        assert "p-x91" not in json.dumps([k.account for k in w.rt._stores.keys()])
        assert w.bus.errors == []

    run(scenario())


def test_conflicting_hello_disables_the_name_until_bye():
    async def scenario():
        bus, rt, fake, _scope = await fake_world()
        sink = Sink()
        session = rt.open_session(make_scope("bob", [], {"fake": ConnectorUse(frozenset({"light.a"}))}), sink)
        await bus.settle()
        assert bus.topics(WANT)[-1]["entities"] == ["light.a"]
        impostor = FakeConnector(bus, name="fake")
        impostor.hello(version="9.9.9", domains=["light", "lock"])  # same name, different declaration
        assert rt.registry.is_conflicted("fake")
        assert bus.topics(WANT)[-1] == {"connector": "fake", "account": "default", "entities": []}
        assert rt.views(session)[0]["error"] == "connector_conflict"
        fake.state({"light.a": {"s": "on", "a": {}, "lc": 1}})
        assert sink.frames == []
        fake.hello()  # the original's identical hello does not lift it either
        assert rt.registry.is_conflicted("fake")
        discovers = len(bus.topics(DISCOVER))
        fake.ctx.emit(BYE, {"connector": "fake"})
        # The name is free again: the host asks everyone to introduce themselves.
        assert len(bus.topics(DISCOVER)) == discovers + 1
        fake.hello()
        fake.status()
        await bus.settle()
        assert rt.views(session)[0]["phase"] == "connected"
        assert bus.topics(WANT)[-1]["entities"] == ["light.a"]
        assert bus.errors == []

    run(scenario())


def test_connector_restart_gets_its_wants_again():
    async def scenario():
        w = await World().start()
        alice, sink = w.open("alice", ["family"], ["light.kitchen"])
        await until(lambda: sink.frames)
        wants_before = len(w.wants("p-x91"))
        w.demo.crash_restart()  # hello again, no bye
        await until(lambda: len(w.wants("p-x91")) == wants_before + 1)
        assert w.last_want("p-x91") == ["light.kitchen"]
        await until(lambda: w.rt.views(alice)[0]["phase"] == "connected")

    run(scenario())


def test_bye_then_hello_restores_sessions():
    async def scenario():
        w = await World().start()
        alice, sink = w.open("alice", ["family"], ["light.kitchen"])
        await until(lambda: sink.frames)
        w.demo.stop()
        await w.bus.settle()
        assert w.rt.snapshot(alice)["states"] == {}
        assert sink.resyncs == 1
        w.demo.start()
        await until(lambda: w.rt.views(alice)[0].get("account_kind") == "personal")
        assert sink.resyncs == 2
        await until(lambda: "demo/light.kitchen" in w.rt.snapshot(alice)["states"])

    run(scenario())


def test_stop_releases_every_connection():
    async def scenario():
        w = await World().start()
        w.open("alice", ["family"])
        w.open("bob")
        await until(lambda: w.last_want("house") and w.last_want("p-x91"))
        w.rt.stop()
        assert w.last_want("house") == [] and w.last_want("p-x91") == []
        w.bus.emit(HELLO, w.demo.hello_payload())  # ignored after stop
        with pytest.raises(RuntimeError):
            w.open("bob")

    run(scenario())


def test_sink_exceptions_are_contained():
    class Broken(Sink):
        def states(self, changes):
            raise RuntimeError("sink broke")

    async def scenario():
        w = await World().start()
        scope = make_scope("bob", [], {"demo": ConnectorUse(frozenset({"light.kitchen"}))})
        w.rt.open_session(scope, Broken())
        _other, sink = w.open("bob")
        await until(lambda: sink.frames)
        assert w.bus.errors == []

    run(scenario())


def test_scope_and_ref_validation():
    with pytest.raises(ValueError):
        ConnectorUse(frozenset({"light.a"}), {"light.b": ControlRule()})
    with pytest.raises(ValueError):
        ConnectorUse(frozenset({"Light.A"}))
    with pytest.raises(ValueError):
        ConnectorUse(frozenset({"light.a"}), {"light.a": "yes"})
    with pytest.raises(ValueError):
        make_scope("", [], {})
    with pytest.raises(ValueError):
        make_scope("bob", [], {"9demo": ConnectorUse(frozenset())})
    assert split_ref("ha/light.kitchen") == ("ha", "light.kitchen")
    assert split_ref("light.kitchen", "ha") == ("ha", "light.kitchen")
    for bad in ("light.kitchen", "ha/light.kitchen/x", "HA/light.kitchen"):
        with pytest.raises(ValueError):
            split_ref(bad)


@pytest.mark.parametrize("action", [None, 7, ["turn_on"], {"a": 1}, "", "x" * 65])
def test_call_refuses_an_action_that_is_not_a_short_text(action):
    async def scenario():
        w = await World().start()
        session, sink = w.open("bob", [], ["light.kitchen"], control=CONTROL)
        await until(lambda: sink.frames)
        with pytest.raises(ConnectorError) as err:
            await w.rt.call(session, "demo", "light.kitchen", action, {})
        assert err.value.code == "bad_parameter"

    run(scenario())


def test_registries_with_parameters_are_refused_for_an_editor_too():
    async def scenario():
        w = await World().start()
        editor = make_scope("bob", [], {"demo": ConnectorUse(frozenset({"sensor.power"}))}, manage=True)
        with pytest.raises(ConnectorError) as err:
            await w.rt.query(editor, "demo", "registries", {"filter": "x"})
        assert err.value.code == "bad_parameter"

    run(scenario())
