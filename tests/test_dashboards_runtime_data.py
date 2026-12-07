"""Timers, notices and host-fetched card data on the new API (H2c): the stream
events per view, ``GET /dashboards/{id}/cards/{card_id}/data`` with the same
rights as the dashboard document, and the timer room check."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.logic import http, repository
from app.logic.service import Settings
from tests import test_dashboards_api as http_suite
from tests.core_stub import FakeIdentity  # noqa: F401  (keeps the stand-in installed)
from tests.host_support import settle_host
from tests.test_dashboards_api import connect, store, ticket

# The HTTP suite's fixture (host, bus, demo connector, users, service).
api = http_suite.api

pytestmark = pytest.mark.skipif(
    __import__("tests.conftest", fromlist=["HAVE_CORE"]).HAVE_CORE, reason="uses the stand-in for core.api auth"
)

OPS = """\
id: ops
title: Betrieb
defaults: {connector: demo}
views:
  - id: main
    title: Main
    cards:
      - {type: timer}
      - {type: notices}
      - {type: room, id: kitchen, name: Kueche}
  - id: plain
    title: Plain
    cards:
      - {type: sensor, entity: sensor.power}
  - id: admin
    title: Admin
    access: {view: dash.ops.admin}
    cards:
      - type: checks
        id: health
        nodes:
          - {name: Node A, url: "https://node-a.example.invalid:8006"}
        apps:
          - {name: App B, url: "https://app-b.example.invalid/health"}
      - type: pipeline
        id: jobs
        projects:
          - {name: Alpha, project: 4711, view: 4712, open: 4713, work: 4714, review: 4715}
        waiting_label: "dummy:wait-label-9f3"
"""

SECRETS = [
    "node-a.example.invalid",
    "app-b.example.invalid",
    "8006",
    "4711",
    "4712",
    "4714",
    "4715",
    "dummy:wait-label-9f3",
]


@pytest.fixture()
def ops(api, monkeypatch):
    store("ops", OPS)
    api.run(api.sources.catalog.rebuild)
    api.run(settle_host, api.host)
    assert api.host.catalog.get("ops") is not None
    calls = {"probe": 0, "get_json": []}

    async def fake_probe(url, timeout=4.0):
        calls["probe"] += 1
        return {"ok": "node-a" in url, "ms": 7, "detail": None}

    async def fake_get_json(url, *, token, **kwargs):
        calls["get_json"].append(url)
        return [
            {"id": 4714, "tasks": [{"title": "Running", "labels": [], "updated": "2026-01-01"}]},
            {"id": 4713, "tasks": [{"title": "Asks", "labels": [{"title": "dummy:wait-label-9f3"}]}]},
        ]

    monkeypatch.setattr(http, "probe", fake_probe)
    monkeypatch.setattr(http, "get_json", fake_get_json)
    api.host.legacy.settings = Settings(
        demo_mode=False, vikunja_url="https://tasks.example.invalid", vikunja_token="dummy-vikunja-token"
    )
    api.calls = calls
    return api


def data(api, user, dashboard="ops", card="health", view="admin"):
    params = {"view": view} if view else {}
    return api.login(user).get(f"/dashboards/{dashboard}/cards/{card}/data", params=params)


def timer_service(api):
    """The wall service. Its ``ctx`` is set, so a change is only emitted and the
    bus handler of the entrypoint broadcasts; the tests call the handler's job."""
    return api.host.legacy


def start_timer(api, label="Tee", room=None):
    return api.run(
        lambda: timer_service(api).start_timer(label=label, seconds=60, client_id=None, room=room, username="t")
    )


async def frames_until_quiet(reader, wait=0.4):
    names = []
    while True:
        try:
            names.append((await reader.next(wait))[0])
        except TimeoutError:
            return names


# ── Stream: timers and notices ───────────────────────────────────────────────


def test_timers_follow_the_timer_card(ops):
    value = ticket(ops, "viewer", "ops", "main")

    async def run():
        reader = await connect(ops, value, "ops")
        await reader.until("snapshot")
        first = await reader.until("timers")
        assert set(first) == {"now", "timers"} and first["timers"] == []
        created = await timer_service(ops).start_timer(label="Tee", seconds=60, client_id=None, room=None, username="t")
        await timer_service(ops).broadcast_timers()
        seen = await reader.until("timers")
        assert [t["id"] for t in seen["timers"]] == [created["id"]]
        await timer_service(ops).cancel_timer(created["id"])
        await timer_service(ops).broadcast_timers()
        gone = await reader.until("timers")
        await reader.close()
        return gone

    assert ops.run(run)["timers"] == []


def test_notices_follow_the_notices_card(ops):
    value = ticket(ops, "viewer", "ops", "main")

    async def run():
        reader = await connect(ops, value, "ops")
        await reader.until("snapshot")
        first = await reader.until("notices")
        assert first == {"notices": []}
        await timer_service(ops).put_notice(text="Waschmaschine fertig", key="washer")
        await timer_service(ops).broadcast_notices()
        seen = await reader.until("notices")
        await timer_service(ops).delete_notice(key="washer")
        await timer_service(ops).broadcast_notices()
        gone = await reader.until("notices")
        await reader.close()
        return seen, gone

    seen, gone = ops.run(run)
    assert [n["text"] for n in seen["notices"]] == ["Waschmaschine fertig"] and gone == {"notices": []}


def test_a_view_without_the_cards_gets_neither(ops):
    value = ticket(ops, "viewer", "ops", "plain")

    async def run():
        reader = await connect(ops, value, "ops")
        await reader.until("snapshot")
        await timer_service(ops).start_timer(label="Tee", seconds=60, client_id=None, room=None, username="t")
        await timer_service(ops).put_notice(text="Hinweis", key="k")
        await timer_service(ops).broadcast_timers()
        await timer_service(ops).broadcast_notices()
        names = await frames_until_quiet(reader)
        await reader.close()
        return names

    assert not {"timers", "notices"} & set(ops.run(run))


def test_both_events_again_after_a_resync(ops):
    value = ticket(ops, "viewer", "ops", "main")

    async def run():
        reader = await connect(ops, value, "ops")
        await reader.until("snapshot")
        await reader.until("notices")
        await reader.until("timers")
        ops.host.book.all()[0].resync()
        await reader.until("snapshot")
        again = [await reader.until("notices"), await reader.until("timers")]
        await reader.close()
        return again

    assert [set(body) for body in ops.run(run)] == [{"notices"}, {"now", "timers"}]


def test_nothing_is_offered_after_release_and_the_old_stream_still_works(ops):
    value = ticket(ops, "viewer", "ops", "main")

    async def run():
        old = timer_service(ops).hub.subscribe(frozenset())
        reader = await connect(ops, value, "ops")
        await reader.until("snapshot")
        await reader.until("timers")
        stream = ops.host.book.all()[0]
        ops.host.release(stream)
        stream.subscriber.reset()
        await timer_service(ops).start_timer(label="Tee", seconds=60, client_id=None, room=None, username="t")
        await timer_service(ops).broadcast_timers()
        assert ops.host.wants_feed("timers") is False
        assert stream.subscriber.queue.empty(), "released stream was offered an event"
        assert stream.feed("timers", {"now": 1, "timers": []}) is False
        event, body = old.queue.get_nowait()
        timer_service(ops).hub.unsubscribe(old)
        await reader.close()
        return event, body

    event, body = ops.run(run)
    assert event == "timers" and len(body["timers"]) == 1


def test_an_ended_stream_is_not_offered_events(ops):
    value = ticket(ops, "viewer", "ops", "main")

    async def run():
        reader = await connect(ops, value, "ops")
        await reader.until("snapshot")
        stream = ops.host.book.all()[0]
        stream.end("access_changed")
        stream.subscriber.reset()
        assert stream.feed("notices", {"notices": []}) is False
        await reader.close()

    ops.run(run)


# ── Card data ────────────────────────────────────────────────────────────────


def test_checks_data_has_the_admin_status_shape_and_no_configuration(ops):
    response = data(ops, "manager", card="health")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"type", "data", "fetched_at"} and body["type"] == "checks"
    assert set(body["data"]) == {"now", "nodes", "apps"}
    assert body["data"]["nodes"] == [{"name": "Node A", "ok": True, "ms": 7, "detail": None}]
    assert body["data"]["apps"] == [{"name": "App B", "ok": False, "ms": 7, "detail": None}]
    for secret in SECRETS:
        assert secret not in response.text


def test_pipeline_data_has_the_admin_pipeline_shape_and_no_configuration(ops):
    response = data(ops, "manager", card="jobs")
    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "pipeline"
    assert set(body["data"]) == {"configured", "tasks", "errors"}
    assert [(t["title"], t["status"], t["project"]) for t in body["data"]["tasks"]] == [
        ("Asks", "waiting", "Alpha"),
        ("Running", "work", "Alpha"),
    ]
    assert ops.calls["get_json"] == ["https://tasks.example.invalid/api/v1/projects/4711/views/4712/tasks"]
    for secret in SECRETS:
        assert secret not in response.text


def test_demo_mode_needs_no_network(ops):
    ops.host.legacy.settings = Settings(demo_mode=True)
    checks = data(ops, "manager", card="health").json()["data"]
    pipeline = data(ops, "manager", card="jobs").json()["data"]
    assert [n["name"] for n in checks["nodes"] + checks["apps"]] == ["Node A", "App B"]
    assert pipeline["configured"] is True and len(pipeline["tasks"]) == 3
    assert ops.calls["probe"] == 0 and ops.calls["get_json"] == []


def test_pipeline_without_vikunja_settings_says_so(ops):
    ops.host.legacy.settings = Settings(demo_mode=False)
    assert data(ops, "manager", card="jobs").json()["data"] == {
        "configured": False,
        "tasks": [],
        "error": "vikunja_not_set",
    }


def test_every_refusal_is_the_same_404(ops):
    cases = {
        "unknown dashboard": data(ops, "viewer", dashboard="nope", card="health"),
        "invisible dashboard": data(ops, "controller", dashboard="tech", card="health", view=None),
        "invisible view": data(ops, "viewer", card="health", view="admin"),
        "unknown view": data(ops, "viewer", card="health", view="nope"),
        "unknown card": data(ops, "viewer", card="nope", view="main"),
        "card without host data": data(ops, "viewer", card="kitchen", view="main"),
        "card of another view": data(ops, "viewer", card="health", view="main"),
        "default view, card elsewhere": data(ops, "viewer", card="health", view=None),
        "manager, wrong type": data(ops, "manager", card="kitchen", view="main"),
        "manager, unknown card": data(ops, "manager", card="nope", view="admin"),
    }
    bodies = {name: (r.status_code, r.content) for name, r in cases.items()}
    assert set(bodies.values()) == {(404, bodies["unknown dashboard"][1])}, bodies
    assert json.loads(bodies["unknown dashboard"][1]) == {
        "error": {"code": "card_not_found", "message": "card not found"}
    }
    assert ops.calls["probe"] == 0, "a refused call must not probe anything"


def test_the_hidden_view_stays_hidden_but_the_manager_sees_it(ops):
    assert data(ops, "viewer", card="health", view="admin").status_code == 404
    assert data(ops, "manager", card="health", view="admin").status_code == 200
    assert data(ops, "manager", card="health", view=None).status_code == 404, "the default view is main"


def test_card_data_needs_the_entry_ticket(ops):
    assert data(ops, "stranger").status_code == 403
    assert data(ops, None).status_code == 401


def test_one_probe_round_for_many_callers_and_a_changed_document_refreshes(ops):
    first = data(ops, "manager", card="health").json()
    for _ in range(4):
        again = data(ops, "manager", card="health").json()
    assert again == first
    assert ops.calls["probe"] == 2, "one round = one probe per target"
    repository.upsert_document(
        "local",
        "ops.yaml",
        kind="dashboard",
        content=OPS.replace("title: Betrieb", "title: Betrieb 2"),
        updated_by="t",
        dashboard_id="ops",
    )
    ops.run(ops.sources.catalog.rebuild)
    ops.run(settle_host, ops.host)
    data(ops, "manager", card="health")
    assert ops.calls["probe"] == 4


def test_concurrent_misses_share_one_round(ops):
    async def run():
        entry = ops.host.catalog.get("ops")
        card = next(c for c in entry.model.cards if c.id == "health")
        return await asyncio.gather(*(ops.host.card_data(entry, "admin", card) for _ in range(20)))

    results = ops.run(run)
    assert len({r["fetched_at"] for r in results}) == 1 and ops.calls["probe"] == 2


def test_card_cache_is_bounded(ops):
    from app.logic.host.carddata import CardDataCache

    async def run():
        cache = CardDataCache(max_entries=3)

        async def make():
            return {}

        for index in range(10):
            await cache.get(("k", index), 60, make)
        return len(cache)

    assert ops.run(run) == 3


def test_card_data_is_rate_limited_per_user_under_its_own_key(ops):
    ops.host.limiter.configure(per_minute=1, burst=2)
    codes = [data(ops, "manager", card="health").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert data(ops, "manager", card="health").json()["error"]["code"] == "rate_limited"
    assert data(ops, "viewer", card="kitchen", view="main").status_code == 404, "another user, another bucket"
    assert ops.host.limiter.allow("query:manager"), "queries have their own bucket"


# ── Timer room check ─────────────────────────────────────────────────────────


def test_timer_room_is_a_room_card_of_any_catalog_dashboard(ops):
    assert ops.host.legacy.config is None, "no old configuration in this test"
    timer = start_timer(ops, room="kitchen")
    assert timer["room"] == "kitchen"
    with pytest.raises(repository.Invalid, match="not in the dashboard configuration"):
        start_timer(ops, room="attic")
    with pytest.raises(repository.Invalid):
        start_timer(ops, room="health")  # a card id, but not of a room card
    assert start_timer(ops, room=None)["room"] is None


def test_timer_room_of_the_old_configuration_still_counts(ops, example_yaml):
    from app.model.config import parse_config

    config = parse_config(example_yaml)
    ops.host.legacy.config = config
    room = config.rooms[0].id
    assert start_timer(ops, room=room)["room"] == room
