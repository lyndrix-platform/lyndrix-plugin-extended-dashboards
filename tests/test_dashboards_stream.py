"""The dashboard stream end to end on the in-memory bus with the demo connector:
snapshot, state frames, the attribute filter, view scoping, status, reload on
rights and catalog changes, release of the runtime session on every way out,
limits and ticket binding."""

from __future__ import annotations

import asyncio

import pytest

from app.logic import repository
from app.logic.connectors.demo import DemoConnector
from app.logic.tickets import TicketSigner
from tests import test_dashboards_api as http
from tests.core_stub import FakeIdentity
from tests.host_support import HOUSE, FakeRequest, Reader, perm, settle_host
from tests.test_dashboards_api import connect, error_of, stream_route, ticket

# The HTTP suite's fixture (host, bus, demo connector, three users).
api = http.api

pytestmark = pytest.mark.skipif(
    __import__("tests.conftest", fromlist=["HAVE_CORE"]).HAVE_CORE, reason="uses the stand-in for core.api auth"
)


def open_sessions(api) -> int:
    return len(api.host.runtime._sessions)


def assert_released(api) -> None:
    assert open_sessions(api) == 0, "the runtime session must be closed"
    assert len(api.host.book) == 0 and len(api.host.hub) == 0


async def state_with(reader: Reader, key: str, timeout: float = 3.0) -> dict:
    """The next ``state`` frame (or ``snapshot`` states) that carries ``key``."""
    while True:
        name, data = await reader.next(timeout)
        if name == "snapshot":
            data = data["states"]
        if name in ("state", "snapshot") and key in data:
            return data


# ── Content ──────────────────────────────────────────────────────────────────


def test_snapshot_states_and_the_attribute_filter(api):
    value = ticket(api, "controller")
    etag = api.login("controller").get("/dashboards/house").json()["etag"]

    async def run():
        reader = await connect(api, value)
        snapshot = await reader.until("snapshot")
        first = await state_with(reader, "demo/light.kitchen")
        api.host.demo.change(
            "default", "light.kitchen", "on", access_token="t0k", brightness=99, secret_attr="x", friendly_name="K"
        )
        changed = await state_with(reader, "demo/light.kitchen")
        api.host.book.all()[0].resync()  # what the runtime asks for after an account change
        again = await reader.until("snapshot")
        await reader.close()
        return snapshot, first, changed, again, reader.seen

    snapshot, first, changed, again, seen = api.run(run)
    assert first["demo/light.kitchen"]["s"] in ("on", "off")
    assert (snapshot["dashboard"], snapshot["view"], snapshot["etag"]) == ("house", "main", etag)
    assert snapshot["connectors"][0]["connector"] == "demo" and "account" not in snapshot["connectors"][0]
    kitchen = changed["demo/light.kitchen"]
    assert kitchen["s"] == "on" and kitchen["a"]["brightness"] == 99 and kitchen["a"]["friendly_name"] == "K"
    assert "access_token" not in kitchen["a"] and "secret_attr" not in kitchen["a"]
    assert set(kitchen) <= {"s", "a", "lc", "lu", "registry_id"}
    stored = again["states"]["demo/light.kitchen"]
    assert stored["a"]["brightness"] == 99 and "access_token" not in stored["a"] and "secret_attr" not in stored["a"]
    keys = {k for name, data in seen if name == "state" for k in data} | set(again["states"])
    allowed = {
        "demo/light.kitchen",
        "demo/light.porch",
        "demo/light.garage",
        "demo/sensor.power",
        "demo/vacuum.robo",
        "demo/switch.coffee",
        "demo/light.hall",
        "demo/image.guest_wifi",
    }
    assert keys <= allowed and "demo/light.kitchen" in keys
    assert "access_token" not in str(seen)
    assert_released(api)


def test_a_stream_carries_only_its_own_view(api):
    main_ticket = ticket(api, "manager")
    admin_ticket = ticket(api, "manager", view="admin")

    async def run():
        main = await connect(api, main_ticket)
        admin = await connect(api, admin_ticket)
        await state_with(main, "demo/sensor.power")
        await state_with(admin, "demo/light.server_room")
        api.host.demo.change("default", "light.server_room", "on", brightness=7)
        api.host.demo.change("default", "sensor.power", "123")
        await state_with(main, "demo/sensor.power")
        await state_with(admin, "demo/light.server_room")
        await main.close()
        await admin.close()
        return main.seen, admin.seen

    main_seen, admin_seen = api.run(run)

    def keys(seen):
        return {k for name, data in seen if name in ("state", "snapshot") for k in data.get("states", data)}

    main_keys, admin_keys = keys(main_seen), keys(admin_seen)
    assert not {"demo/light.server_room", "demo/sensor.secret_temp"} & main_keys
    assert "demo/light.kitchen" not in admin_keys, "a stream for the admin view carries no main-view entity"
    assert "demo/switch.coffee" in admin_keys, "features belong to every view"
    assert_released(api)


def test_status_on_connector_and_account_changes(api):
    value = ticket(api, "controller")

    async def run():
        reader = await connect(api, value)
        await state_with(reader, "demo/light.kitchen")
        api.bus.emit("dash:status", {"connector": "demo", "account": "default", "phase": "error", "error": "boom"})
        failing = await reader.until("status")
        # The demo goes away and comes back with an account list of its own.
        api.host.demo.stop()
        gone = await reader.until("snapshot")
        accounts = [{"id": "home", "label": "Home", "scope": "shared", "groups": [], "default": True}]
        demo = DemoConnector(api.ctx, accounts=accounts)
        demo.start()
        back = await reader.until("snapshot")
        demo.set_accounts([{**accounts[0], "label": "Zuhause"}])  # same account, new label
        relabelled = await reader.until("status")
        demo.set_accounts([])  # revoked
        revoked = await reader.until("snapshot")
        await reader.close()
        demo.stop()
        return failing, gone, back, relabelled, revoked

    failing, gone, back, relabelled, revoked = api.run(run)
    assert failing["connectors"] == [
        {"connector": "demo", "access": "ok", "phase": "error", "account_kind": "shared", "error": "boom"}
    ]
    assert gone["connectors"][0]["access"] == "unavailable" and gone["states"] == {}
    assert back["connectors"][0]["access"] == "ok"
    assert relabelled["connectors"][0]["access"] == "ok"
    assert revoked["connectors"][0]["access"] == "missing" and revoked["states"] == {}
    for event in (failing, gone, back, relabelled, revoked):
        assert "home" not in str(event["connectors"]), "no account id towards the browser"
    assert_released(api)


# ── Reload ───────────────────────────────────────────────────────────────────


def test_reload_when_rights_change(api):
    value = ticket(api, "controller")

    async def run():
        reader = await connect(api, value)
        await reader.until("snapshot")
        assert await api.host.recheck() == 0, "nothing changed yet"
        api.users["controller"].discard(perm("api:write"))
        assert await api.host.recheck() == 1
        assert open_sessions(api) == 0, "released at once, before the browser reads"
        reload = await reader.until("reload")
        with pytest.raises(StopAsyncIteration):
            await reader.next()
        return reload

    assert api.run(run) == {"reason": "access_changed"}
    assert_released(api)


def test_a_resync_queued_before_the_end_sends_no_empty_snapshot(api):
    value = ticket(api, "controller")

    async def run():
        reader = await connect(api, value)
        await reader.until("snapshot")
        stream = api.host.book.all()[0]
        waiting = asyncio.ensure_future(reader.next())
        for _ in range(5):
            await asyncio.sleep(0)  # the generator now waits on its queue
        stream.resync()  # the event the generator wakes up with ...
        stream.end("access_changed")  # ... but the stream ended before it ran
        api.host.release(stream)
        return await waiting

    assert api.run(run) == ("reload", {"reason": "access_changed"})
    assert_released(api)


def test_reload_when_groups_change(api, monkeypatch):
    value = ticket(api, "controller")

    async def run():
        reader = await connect(api, value)
        await reader.until("snapshot")
        api.host.group_loader = lambda user: asyncio.sleep(0, result=frozenset({"other"}))
        await api.host.recheck()
        return await reader.until("reload")

    assert api.run(run) == {"reason": "access_changed"}
    assert_released(api)


def test_reload_when_the_dashboard_changes(api):
    value = ticket(api, "viewer")

    async def run():
        reader = await connect(api, value)
        await reader.until("snapshot")
        repository.upsert_document(
            "local",
            "house.yaml",
            kind="dashboard",
            content=HOUSE.replace("title: Haus", "title: Haus 2"),
            updated_by="t",
            dashboard_id="house",
        )
        api.sources.catalog.request_rebuild()
        await settle_host(api.host)
        return await reader.until("reload")

    assert api.run(run) == {"reason": "dashboard_changed"}
    assert_released(api)


# ── Every way out releases the session ───────────────────────────────────────


def test_release_on_client_gone(api):
    value = ticket(api, "controller")

    async def run():
        reader = await connect(api, value)
        await reader.until("snapshot")
        assert open_sessions(api) == 1
        await reader.close()  # what Starlette does when the client disconnects

    api.run(run)
    assert_released(api)


def test_release_on_disconnect_noticed(api):
    value = ticket(api, "controller")

    async def run():
        request = FakeRequest()
        reader = await connect(api, value, request=request)
        await reader.until("snapshot")
        request.disconnected = True  # noticed at the next step of the loop
        with pytest.raises(StopAsyncIteration):
            await reader.next()

    api.run(run)
    assert_released(api)


def test_release_on_error(api, monkeypatch):
    value = ticket(api, "controller")

    def broken(stream):
        raise RuntimeError("snapshot failed")

    monkeypatch.setattr(api.host, "snapshot", broken)

    async def run():
        reader = await connect(api, value)
        with pytest.raises(RuntimeError):
            await reader.next()

    api.run(run)
    assert_released(api)


def test_release_on_plugin_stop(api):
    value = ticket(api, "controller")

    async def run():
        reader = await connect(api, value)
        await state_with(reader, "demo/light.kitchen")  # the account is connected
        await api.host.stop()
        return await reader.until("reload")

    assert api.run(run) == {"reason": "stopping"}
    assert_released(api)
    assert api.bus.topics("dash:want")[-1]["entities"] == [], "connections are given back"


def test_a_response_never_iterated_holds_nothing(api):
    value = ticket(api, "controller")

    async def run():
        await stream_route(api).endpoint(dashboard_id="house", request=FakeRequest(), ticket=value, view=None)

    api.run(run)
    assert_released(api)


# ── Limits and tickets ───────────────────────────────────────────────────────


def test_stream_limits(api):
    api.host.book.per_user = 1
    first, second = ticket(api, "controller"), ticket(api, "controller")
    other = ticket(api, "viewer")

    async def run():
        reader = await connect(api, first)
        await reader.until("snapshot")
        per_user = await stream_route(api).endpoint(
            dashboard_id="house", request=FakeRequest(), ticket=second, view=None
        )
        api.host.book.total = 1
        total = await stream_route(api).endpoint(dashboard_id="house", request=FakeRequest(), ticket=other, view=None)
        await reader.close()
        return per_user, total

    per_user, total = api.run(run)
    assert (per_user.status_code, error_of(per_user)["code"]) == (429, "too_many_streams")
    assert (total.status_code, error_of(total)["code"]) == (503, "stream_capacity")
    assert_released(api)


def test_ticket_binding(api):
    main = ticket(api, "controller")
    route = stream_route(api)

    async def status(value, dashboard="house", view=None):
        response = await route.endpoint(dashboard_id=dashboard, request=FakeRequest(), ticket=value, view=view)
        return response.status_code, error_of(response)["code"]

    assert api.run(status, main, "house", "admin") == (401, "invalid_ticket")
    assert api.run(status, main, "tech") == (401, "invalid_ticket")
    assert api.run(status, main + "x") == (401, "invalid_ticket")
    assert api.run(status, None) == (401, "invalid_ticket")
    assert api.run(status, api.host.tickets.issue("controller")) == (401, "invalid_ticket"), "a ticket without claims"
    stale = api.host.tickets.issue("controller", now=0, claims={"p": "dash-stream", "d": "house", "v": "main"})
    assert api.run(status, stale) == (401, "invalid_ticket")
    # Rights changed between ticket and connect: no stream on the old grant.
    api.users["controller"].discard(perm("api:write"))
    assert api.run(status, main) == (409, "grant_changed")
    assert_released(api)


def test_ticket_refusals(api):
    viewer = api.login("viewer")
    hidden = viewer.post("/dashboards/house/stream/ticket", params={"view": "admin"})
    assert (hidden.status_code, error_of(hidden)["code"]) == (404, "view_not_found")
    # A credential narrower than its owner (a scoped key) gets no ticket.
    api.app.state.identity = FakeIdentity("controller", {perm("api:read")})
    narrow = api.client.post("/dashboards/house/stream/ticket")
    assert (narrow.status_code, error_of(narrow)["code"]) == (403, "stream_not_available")

    class SystemKey(FakeIdentity):
        is_system = True

    api.app.state.identity = SystemKey("system", {perm("api:read")})
    system = api.client.post("/dashboards/house/stream/ticket")
    assert (system.status_code, error_of(system)["code"]) == (403, "stream_needs_user")


def test_plain_and_dashboard_tickets_never_validate_as_each_other():
    signer = TicketSigner(key=b"k" * 32)
    bound = signer.issue("u", claims={"p": "dash-stream", "d": "house", "v": "main", "g": "e"})
    plain = signer.issue("u")
    assert signer.verify(bound) is None and signer.verify_claims(plain) is None
    assert signer.verify(plain) == "u" and signer.verify_claims(bound) == (
        "u",
        {"d": "house", "g": "e", "p": "dash-stream", "v": "main"},
    )
    long_user = "x" * 128
    assert signer.verify_claims(
        signer.issue(long_user, claims={"p": "dash-stream", "d": "a" * 48, "v": "b" * 48, "g": "c" * 32})
    )


def test_system_key_never_gets_a_personal_account(api):
    """A personal account owned by a user called 'system' must not serve the system key."""

    class SystemKey(FakeIdentity):
        is_system = True

    api.host.demo.stop()
    accounts = [{"id": "p-1", "label": "Mine", "scope": "personal", "groups": [], "default": False, "owner": "system"}]

    async def start():
        demo = DemoConnector(api.ctx, accounts=accounts)
        demo.start()
        await asyncio.sleep(0)
        return demo

    demo = api.run(start)
    api.app.state.identity = SystemKey("system", {perm("api:read"), perm("api:write")})
    response = api.client.post("/dashboards/mine/action", json={"entity": "demo/light.desk", "action": "turn_on"})
    assert (response.status_code, error_of(response)["code"]) == (403, "no_access")
    connectors = api.client.get("/connectors").json()["connectors"]
    assert connectors[0]["account"] is None and connectors[0]["access"]["access"] == "missing"
    api.run(asyncio.sleep, 0)
    demo.stop()
