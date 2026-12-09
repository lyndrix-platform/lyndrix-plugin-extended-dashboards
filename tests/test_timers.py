"""Timers on SQLite with foreign keys enforced.

The tablet registry is no longer managed (its routes went with the old wall),
but rows an installation still holds keep their meaning for timers: a timer
started on a registered tablet carries its name and room.
"""

from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.logic import repository
from app.model import database
from app.model.models import Timer, utcnow
from tests.legacy_support import register_tablet, unregister_tablet


def test_foreign_keys_are_really_on(db):
    with db.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_timer_for_a_missing_tablet_row_is_refused_by_the_database(db):
    with database.get_session() as session:
        session.add(
            Timer(
                tablet_id=4711,
                label="Nudeln",
                duration_seconds=60,
                started_at=utcnow(),
                ends_at=utcnow() + timedelta(seconds=60),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_timer_without_tablet(db):
    timer = repository.create_timer(label="  Nudeln ", seconds=420, room="kitchen", created_by="alex")
    assert timer["label"] == "Nudeln"
    assert timer["client_id"] is None and timer["room"] == "kitchen"
    assert timer["ends_at"] - timer["started_at"] == 420
    assert timer["finished"] is False and timer["source"] == "tablet"


def test_timer_on_a_registered_tablet_takes_its_room(db):
    register_tablet("tablet-livingroom", room="livingroom")
    timer = repository.create_timer(label="Tee", seconds=180, client_id="tablet-livingroom")
    assert timer["client_id"] == "tablet-livingroom" and timer["room"] == "livingroom"
    listed = repository.list_timers()
    assert [t["client_id"] for t in listed] == ["tablet-livingroom"]


def test_timer_for_an_unregistered_tablet(db):
    with pytest.raises(repository.NotFound):
        repository.create_timer(label="Tee", seconds=180, client_id="tablet-attic")


def test_removing_a_tablet_keeps_its_timers(db):
    register_tablet("tablet-kitchen", room="kitchen")
    created = repository.create_timer(label="Nudeln", seconds=600, client_id="tablet-kitchen")
    unregister_tablet("tablet-kitchen")
    listed = repository.list_timers()
    assert [t["id"] for t in listed] == [created["id"]]
    assert listed[0]["client_id"] is None, "ON DELETE SET NULL"
    assert listed[0]["room"] == "kitchen"
    with database.get_session() as session:
        assert session.scalar(select(Timer.tablet_id)) is None


@pytest.mark.parametrize(
    "label,seconds", [("", 60), ("   ", 60), ("x" * 81, 60), ("ok", 0), ("ok", 86401), ("ok", True), ("ok", 1.5)]
)
def test_invalid_timers(db, label, seconds):
    with pytest.raises(repository.Invalid):
        repository.create_timer(label=label, seconds=seconds)


def test_finished_timers_stay_ten_minutes_then_disappear(db):
    start = utcnow() - timedelta(hours=1)
    repository.create_timer(label="alt", seconds=60, now=start)
    repository.create_timer(label="gerade fertig", seconds=60, now=utcnow() - timedelta(minutes=5))
    repository.create_timer(label="läuft", seconds=600)
    listed = repository.list_timers()
    assert [(t["label"], t["finished"]) for t in listed] == [("gerade fertig", True), ("läuft", False)]
    # The next write prunes what nobody shows any more.
    with database.get_session() as session:
        assert len(session.scalars(select(Timer)).all()) == 2


def test_timers_are_ordered_by_end(db):
    repository.create_timer(label="lang", seconds=3600)
    repository.create_timer(label="kurz", seconds=60)
    assert [t["label"] for t in repository.list_timers()] == ["kurz", "lang"]


def test_running_timer_limit(db):
    for number in range(repository.MAX_RUNNING_TIMERS):
        repository.create_timer(label=f"t{number}", seconds=600)
    with pytest.raises(repository.Invalid, match="already"):
        repository.create_timer(label="one too many", seconds=600)


def test_delete_timer(db):
    timer = repository.create_timer(label="Tee", seconds=60)
    repository.delete_timer(timer["id"])
    assert repository.list_timers() == []
    with pytest.raises(repository.NotFound):
        repository.delete_timer(timer["id"])


@pytest.mark.parametrize("client_id", ["", "Tablet", "tablet wohnzimmer", "../etc", "x" * 65, None, "-lead"])
def test_client_id_shape(db, client_id):
    with pytest.raises(repository.Invalid):
        repository.check_client_id(client_id)
    if client_id is not None:
        with pytest.raises(repository.Invalid):
            repository.create_timer(label="Tee", seconds=60, client_id=client_id)


def test_ensure_tables_is_idempotent(db):
    database.ensure_tables()
    database.ensure_tables()
    assert repository.counts() == {"tablets": 0, "timers": 0}
