"""One-time takeover of the wall dashboard plugin's tables (SQLite, foreign keys on)."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.logic import repository
from app.model import database
from app.model.migration import MARKER_KEY
from app.model.models import Notice, Tablet, Timer, utcnow

OLD_DDL = (
    """CREATE TABLE wall_dashboard_config (id INTEGER PRIMARY KEY, yaml_text TEXT NOT NULL, etag VARCHAR(64) NOT NULL,
       updated_at DATETIME NOT NULL, updated_by VARCHAR(120) NOT NULL)""",
    """CREATE TABLE wall_dashboard_tablets (id INTEGER PRIMARY KEY AUTOINCREMENT, client_id VARCHAR(64) NOT NULL UNIQUE,
       name VARCHAR(120) NOT NULL, room VARCHAR(48), tile_order TEXT, created_at DATETIME NOT NULL,
       updated_at DATETIME NOT NULL, last_seen_at DATETIME)""",
    """CREATE TABLE wall_dashboard_timers (id INTEGER PRIMARY KEY AUTOINCREMENT,
       tablet_id INTEGER REFERENCES wall_dashboard_tablets(id) ON DELETE SET NULL, room VARCHAR(48),
       label VARCHAR(80) NOT NULL, duration_seconds INTEGER NOT NULL, started_at DATETIME NOT NULL,
       ends_at DATETIME NOT NULL, created_by VARCHAR(120) NOT NULL, source VARCHAR(32) NOT NULL)""",
    """CREATE TABLE wall_dashboard_notices (id INTEGER PRIMARY KEY AUTOINCREMENT, "key" VARCHAR(64) UNIQUE,
       text VARCHAR(160) NOT NULL, icon VARCHAR(48) NOT NULL, level VARCHAR(16) NOT NULL, room VARCHAR(48),
       created_at DATETIME NOT NULL, expires_at DATETIME, source VARCHAR(64) NOT NULL)""",
)
OLD_TABLES = ("config", "tablets", "timers", "notices")


def _marker() -> dict:
    return json.loads(repository.get_meta(MARKER_KEY))


def _clear_marker(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM extended_dashboards_meta"))


def _old_counts(engine) -> dict[str, int]:
    counts = {}
    with engine.connect() as conn:
        for name in OLD_TABLES:  # fixed names from the constant above
            counts[name] = conn.execute(text(f"SELECT COUNT(*) FROM wall_dashboard_{name}")).scalar()  # noqa: S608
    return counts


def _seed_old(engine) -> None:
    now = utcnow()
    soon, past = now + timedelta(minutes=30), now - timedelta(hours=1)
    with engine.begin() as conn:
        for ddl in OLD_DDL:
            conn.execute(text(ddl))
        conn.execute(
            text("INSERT INTO wall_dashboard_config VALUES (1, :y, 'old', :t, 'alex')"),
            {"y": "version: 1\n# old config\n", "t": past},
        )
        for row_id, client in ((7, "tablet-a"), (9, "tablet-b")):
            conn.execute(
                text("INSERT INTO wall_dashboard_tablets VALUES (:i, :c, :n, 'kitchen', '[\"a\"]', :t, :t, NULL)"),
                {"i": row_id, "c": client, "n": f"Tablet {client}", "t": past},
            )
        timers = (
            (9, "Pasta", soon),  # running, on tablet-b
            (7, "Tea", soon),  # running, on tablet-a
            (7, "Old", past),  # finished -> skipped
            (None, "Loose", soon),  # no tablet
        )
        for tablet_id, label, ends in timers:
            conn.execute(
                text(
                    "INSERT INTO wall_dashboard_timers VALUES (NULL, :tb, 'kitchen', :l, 600, :s, :e, 'alex', 'tablet')"
                ),
                {"tb": tablet_id, "l": label, "s": past, "e": ends},
            )
        notices = (("washer", soon), ("dryer", None), ("stale", past), (None, soon))
        for key, expires in notices:
            conn.execute(
                text(
                    "INSERT INTO wall_dashboard_notices VALUES (NULL, :k, 'Done', 'info', 'ok', NULL, :c, :x, 'hook')"
                ),
                {"k": key, "c": past, "x": expires},
            )


def test_no_old_tables_only_sets_the_marker(db):
    marker = _marker()
    assert marker["found"] == []
    assert (marker["config"], marker["tablets"], marker["timers"], marker["notices"]) == (0, 0, 0, 0)
    assert repository.list_documents() == []
    assert repository.list_tablets() == [] and repository.list_notices() == []


def test_old_data_is_copied_once(db):
    _seed_old(db)
    _clear_marker(db)
    database.ensure_tables()

    marker = _marker()
    assert (marker["config"], marker["tablets"], marker["timers"], marker["notices"]) == (1, 2, 3, 3)
    assert marker["found"] == sorted(f"wall_dashboard_{n}" for n in OLD_TABLES)

    doc = repository.load_config_doc()
    assert doc["yaml"] == "version: 1\n# old config\n" and doc["updated_by"] == "alex"
    legacy = repository.get_document("local", "wall.legacy.yaml")
    assert (legacy["kind"], legacy["dashboard_id"], legacy["revision"]) == ("legacy", "wall", 1)

    assert [t["client_id"] for t in repository.list_tablets()] == ["tablet-a", "tablet-b"]
    # The old ids (7, 9) are not the new ones: timers must follow by client_id.
    by_label = {t["label"]: t["client_id"] for t in repository.list_timers()}
    assert by_label == {"Pasta": "tablet-b", "Tea": "tablet-a", "Loose": None}
    assert sorted(n["key"] or "" for n in repository.list_notices()) == ["", "dryer", "washer"]

    # A second boot does nothing, even though the old tables are still full.
    database.ensure_tables()
    assert repository.get_meta(MARKER_KEY) == json.dumps(marker, sort_keys=True)
    assert len(repository.list_tablets()) == 2 and len(repository.list_timers()) == 3
    assert len(repository.list_notices()) == 3


def test_old_tables_stay_untouched(db):
    _seed_old(db)
    before = _old_counts(db)
    _clear_marker(db)
    database.ensure_tables()
    assert _old_counts(db) == before == {"config": 1, "tablets": 2, "timers": 4, "notices": 4}


def test_existing_new_rows_are_not_overwritten(db):
    _seed_old(db)
    repository.save_config_doc("version: 1\n# new config\n", "sam")
    repository.upsert_tablet("tablet-a", name="Mine", room="hall", tile_order=[])
    repository.put_notice(text="Mine", key="washer", level="warn")
    _clear_marker(db)
    database.ensure_tables()

    marker = _marker()
    assert (marker["config"], marker["tablets"], marker["notices"]) == (0, 1, 2)
    assert repository.load_config_doc()["yaml"] == "version: 1\n# new config\n"
    tablets = {t["client_id"]: t for t in repository.list_tablets()}
    assert tablets["tablet-a"]["name"] == "Mine" and tablets["tablet-a"]["room"] == "hall"
    washer = next(n for n in repository.list_notices() if n["key"] == "washer")
    assert (washer["text"], washer["level"]) == ("Mine", "warn")
    # Timers of an already existing tablet still attach to it.
    assert {t["label"]: t["client_id"] for t in repository.list_timers()}["Tea"] == "tablet-a"


def test_a_failed_copy_leaves_no_half_state(db, monkeypatch):
    from app.model import migration

    _seed_old(db)
    _clear_marker(db)

    def boom(*_args, **_kwargs):
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(migration, "_copy_notices", boom)
        with pytest.raises(RuntimeError, match="disk full"):
            database.ensure_tables()
    assert repository.get_meta(MARKER_KEY) is None
    assert repository.list_tablets() == [] and repository.list_timers() == []
    assert repository.load_config_doc() is None

    database.ensure_tables()
    assert _marker()["tablets"] == 2


def test_timer_rows_use_the_new_tables(db):
    _seed_old(db)
    _clear_marker(db)
    database.ensure_tables()
    with database.get_session() as session:
        assert session.query(Tablet).count() == 2
        assert session.query(Timer).count() == 3
        assert session.query(Notice).count() == 3
