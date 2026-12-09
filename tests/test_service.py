"""The plugin-wide service: settings, timers and notices, and how changes travel."""

import asyncio

import pytest

from app.logic import repository
from app.logic.service import NOTICES_CHANGED_TOPIC, TIMERS_CHANGED_TOPIC, DashboardsService
from tests.conftest import FakeCtx


class FakeHost:
    """The part of the dashboard host the service talks to."""

    def __init__(self, rooms=(), feeds=("timers", "notices")):
        self.rooms, self.feeds, self.published = set(rooms), set(feeds), []

    def has_room_card(self, room):
        return room in self.rooms

    def wants_feed(self, event):
        return event in self.feeds

    def publish_feed(self, event, body):
        self.published.append((event, body))


async def make_service(ctx=None, host=None):
    service = DashboardsService()
    if ctx is not None:
        service.set_context(ctx)
    if host is not None:
        service.bind_host(host)
    await service.init_db("test")
    await service.apply_settings()
    return service


def test_settings_are_read_trimmed_and_secrets_stay_out_of_repr(db):
    async def scenario():
        ctx = FakeCtx(
            {
                "vikunja_url": " https://tasks.example/ ",
                "vikunja_token": " not-a-real-vikunja-token ",
                "notify_token": "not-a-real-notify-token",
                "jarvis_tokens": "tablet-a=not-a-real-jarvis-token",
            }
        )
        return await make_service(ctx)

    service = asyncio.run(scenario())
    assert service.settings.vikunja_url == "https://tasks.example"
    assert service.settings.vikunja_token == "not-a-real-vikunja-token"
    for secret in ("not-a-real-vikunja-token", "not-a-real-notify-token", "not-a-real-jarvis-token"):
        assert secret not in repr(service.settings)


def test_status_view_reveals_no_secret(db):
    async def scenario():
        ctx = FakeCtx(
            {
                "vikunja_url": "https://tasks.example",
                "vikunja_token": "not-a-real-vikunja-token",
                "notify_token": "not-a-real-notify-token",
                "jarvis_url": "wss://voice.example/{client}",
                "jarvis_tokens": "tablet-a=not-a-real-jarvis-token",
            }
        )
        return (await make_service(ctx)).status_view()

    view = asyncio.run(scenario())
    assert view["ready"] is True
    assert view["settings"] == {"vikunja_set": True, "notify_token_set": True}
    assert view["jarvis"]["enabled"] is True
    text = repr(view)
    for secret in ("not-a-real", "tasks.example", "voice.example"):
        assert secret not in text


def test_unreadable_settings_keep_the_previous_ones(db):
    class Broken(FakeCtx):
        def get_all_settings(self):
            raise RuntimeError("vault sealed")

    async def scenario():
        service = await make_service(FakeCtx({"notify_token": "not-a-real-notify-token"}))
        service.set_context(Broken())
        await service.apply_settings()
        return service.settings.notify_token

    assert asyncio.run(scenario()) == "not-a-real-notify-token"


def test_timers_are_announced_cluster_wide(db, fake_ctx):
    async def scenario():
        host = FakeHost()
        service = await make_service(fake_ctx, host)
        timer = await service.start_timer(label="Tee", seconds=60, client_id=None, room=None, username="t")
        await service.cancel_timer(timer["id"])
        return timer, host.published

    timer, published = asyncio.run(scenario())
    assert [(topic, payload, cluster) for topic, payload, cluster in fake_ctx.events] == [
        (TIMERS_CHANGED_TOPIC, {"reason": "created", "id": timer["id"]}, True),
        (TIMERS_CHANGED_TOPIC, {"reason": "deleted", "id": timer["id"]}, True),
    ]
    # With a bus the broadcast is the bus handler's job (entrypoint), not the caller's.
    assert published == []


def test_without_a_bus_a_change_is_broadcast_directly_to_the_streams(db):
    async def scenario():
        host = FakeHost()
        service = await make_service(None, host)
        timer = await service.start_timer(label="Tee", seconds=60, client_id=None, room=None, username="t")
        await service.put_notice(text="Trockner fertig", key="dryer")
        return timer, host.published

    timer, published = asyncio.run(scenario())
    assert [event for event, _body in published] == ["timers", "notices"]
    assert [t["id"] for t in published[0][1]["timers"]] == [timer["id"]] and "now" in published[0][1]
    assert [n["text"] for n in published[1][1]["notices"]] == ["Trockner fertig"]


def test_nothing_is_read_when_no_stream_shows_the_feed(db, monkeypatch):
    async def scenario():
        host = FakeHost(feeds=())
        service = await make_service(None, host)
        monkeypatch.setattr(repository, "list_timers", lambda: pytest.fail("read although nobody listens"))
        await service.broadcast_timers()
        return host.published

    assert asyncio.run(scenario()) == []


def test_a_room_is_the_id_of_a_room_card(db, fake_ctx):
    async def scenario():
        service = await make_service(fake_ctx, FakeHost(rooms={"kitchen"}))
        ok = await service.start_timer(label="Nudeln", seconds=60, client_id=None, room="kitchen", username="t")
        with pytest.raises(repository.Invalid):
            await service.start_timer(label="x", seconds=60, client_id=None, room="attic", username="t")
        with pytest.raises(repository.Invalid):
            await service.put_notice(text="x", room="attic")
        notice = await service.put_notice(text="Fenster offen", room="kitchen")
        return ok, notice

    timer, notice = asyncio.run(scenario())
    assert timer["room"] == "kitchen" and notice["room"] == "kitchen"


def test_without_a_host_no_room_is_known(db, fake_ctx):
    async def scenario():
        service = await make_service(fake_ctx)
        with pytest.raises(repository.Invalid):
            await service.start_timer(label="x", seconds=60, client_id=None, room="kitchen", username="t")

    asyncio.run(scenario())


def test_notices_are_announced_cluster_wide(db, fake_ctx):
    async def scenario():
        service = await make_service(fake_ctx, FakeHost())
        notice = await service.put_notice(text="Waschmaschine fertig", key="washer")
        await service.delete_notice(notice_id=notice["id"])
        with pytest.raises(repository.NotFound):
            await service.delete_notice(key="washer")

    asyncio.run(scenario())
    assert fake_ctx.topics() == [NOTICES_CHANGED_TOPIC, NOTICES_CHANGED_TOPIC]
    assert all(cluster for _topic, _payload, cluster in fake_ctx.events)
