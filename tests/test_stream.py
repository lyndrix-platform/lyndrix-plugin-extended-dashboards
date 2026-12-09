"""Fan-out: one frame per window, a later state replaces the earlier one."""

import asyncio

from app.logic.stream import StreamHub, Subscriber


def drain(subscriber):
    events = []
    while not subscriber.queue.empty():
        events.append(subscriber.queue.get_nowait())
    return events


def test_changes_inside_the_window_become_one_frame():
    async def scenario():
        hub = StreamHub(window=0.05)
        tablet = hub.add(Subscriber())
        hub.replace(tablet, {"light.a": {"s": "on", "a": {"brightness": 10}}})
        hub.replace(tablet, {"light.a": {"s": "on", "a": {"brightness": 120}}, "light.b": {"s": "off", "a": {}}})
        assert drain(tablet) == [], "nothing leaves before the window closes"
        await asyncio.sleep(0.12)
        return drain(tablet)

    assert asyncio.run(scenario()) == [
        ("state", {"light.a": {"s": "on", "a": {"brightness": 120}}, "light.b": {"s": "off", "a": {}}})
    ]


def test_a_later_change_opens_a_new_window():
    async def scenario():
        hub = StreamHub(window=0.03)
        tablet = hub.add(Subscriber())
        hub.replace(tablet, {"light.a": {"s": "on", "a": {}}})
        await asyncio.sleep(0.08)
        hub.replace(tablet, {"light.a": {"s": "off", "a": {}}})
        await asyncio.sleep(0.08)
        return drain(tablet)

    assert [frame["light.a"]["s"] for _event, frame in asyncio.run(scenario())] == ["on", "off"]


def test_each_subscriber_gets_only_its_own_changes_under_its_frame_name():
    async def scenario():
        hub = StreamHub(window=0.02)
        one, two = hub.add(Subscriber()), hub.add(Subscriber(frame_event="other"))
        hub.replace(one, {"light.a": {"s": "on", "a": {}}})
        hub.replace(two, {"light.b": {"s": "on", "a": {}}})
        await asyncio.sleep(0.06)
        return drain(one), drain(two)

    one, two = asyncio.run(scenario())
    assert one == [("state", {"light.a": {"s": "on", "a": {}}})]
    assert two == [("other", {"light.b": {"s": "on", "a": {}}})]


def test_nothing_is_queued_for_a_subscriber_that_has_not_joined_or_for_no_change():
    async def scenario():
        hub = StreamHub(window=0.02)
        outside = Subscriber()
        hub.replace(outside, {"light.a": {"s": "on", "a": {}}})
        inside = hub.add(Subscriber())
        hub.replace(inside, {})
        opened = hub._timer is not None
        await asyncio.sleep(0.06)
        return opened, drain(outside), drain(inside)

    assert asyncio.run(scenario()) == (False, [], [])


def test_a_removed_entity_is_null_and_replaces_earlier_changes():
    async def scenario():
        hub = StreamHub(window=0.02)
        tablet = hub.add(Subscriber())
        hub.replace(tablet, {"light.a": {"s": "on", "a": {}}})
        hub.replace(tablet, {"light.a": None})
        await asyncio.sleep(0.06)
        return drain(tablet)

    assert asyncio.run(scenario()) == [("state", {"light.a": None})]


def test_a_stalled_tablet_is_resynced_instead_of_buffered():
    async def scenario():
        hub = StreamHub(window=0.01)
        tablet = hub.add(Subscriber(max_queue=3))
        for index in range(6):
            hub.replace(tablet, {"light.a": {"s": str(index), "a": {}}})
            hub.flush()
        return drain(tablet)

    events = asyncio.run(scenario())
    assert ("resync", None) in events and len(events) <= 3


def test_unsubscribe_stops_delivery_and_the_timer():
    async def scenario():
        hub = StreamHub(window=0.02)
        tablet = hub.add(Subscriber())
        assert hub.add(tablet) is tablet and len(hub) == 1, "joining twice counts once"
        hub.replace(tablet, {"light.a": {"s": "on", "a": {}}})
        hub.unsubscribe(tablet)
        assert len(hub) == 0 and hub._timer is None
        await asyncio.sleep(0.06)
        return drain(tablet)

    assert asyncio.run(scenario()) == []


def test_reset_drops_queue_and_pending():
    async def scenario():
        hub = StreamHub(window=0.02)
        tablet = hub.add(Subscriber())
        tablet.offer(("status", {}))
        hub.replace(tablet, {"light.a": {"s": "on", "a": {}}})
        tablet.reset()
        await asyncio.sleep(0.06)
        return drain(tablet)

    assert asyncio.run(scenario()) == []
