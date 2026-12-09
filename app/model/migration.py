"""One-time takeover of the wall dashboard plugin's data.

The predecessor plugin (id ``lyndrix.plugin.wall_dashboard``) kept its data in
four tables. This module copies them into the tables of Extended Dashboards once
and leaves the old ones untouched — the old plugin may still be installed.

The old plugin's code is not importable here, so its tables are reflected from
the live database and read with SQLAlchemy Core.

Settings and tokens are not part of it: they live in Vault per plugin id.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Document, Meta, Notice, Source, Tablet, Timer, utcnow

MARKER_KEY = "migrated_from_wall_dashboard"

# The configuration document of the old wall view. It is created only here (from
# the predecessor plugin's table) and read only once, to convert it
# (``logic/wall.py``); nothing writes it afterwards.
LEGACY_SOURCE = "local"
LEGACY_PATH = "wall.legacy.yaml"
LEGACY_KIND = "legacy"
LEGACY_DASHBOARD_ID = "wall"

_OLD_CONFIG = "wall_dashboard_config"
_OLD_TABLETS = "wall_dashboard_tablets"
_OLD_TIMERS = "wall_dashboard_timers"
_OLD_NOTICES = "wall_dashboard_notices"
_OLD_TABLES = (_OLD_CONFIG, _OLD_TABLETS, _OLD_TIMERS, _OLD_NOTICES)


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def migrate_from_wall_dashboard(session: Session) -> dict[str, Any] | None:
    """Copy the old plugin's rows if this has not happened yet.

    Runs in the caller's transaction and commits it: the copy and the marker land
    together or not at all. Returns the marker value when this call did the
    migration, ``None`` when it had been done before. The caller holds the core
    bootstrap lock; the marker check below is what makes a second run a no-op.
    """
    if session.get(Meta, MARKER_KEY) is not None:
        return None

    connection = session.connection()
    present = set(inspect(connection).get_table_names()) & set(_OLD_TABLES)
    now = utcnow()
    result: dict[str, Any] = {"at": now.isoformat() + "Z", "found": sorted(present), "config": 0}

    config_copied = _copy_config(session, connection) if _OLD_CONFIG in present else False
    result["config"] = int(config_copied)
    tablet_ids, tablets_copied = _copy_tablets(session, connection) if _OLD_TABLETS in present else ({}, 0)
    result["tablets"] = tablets_copied
    result["timers"] = _copy_timers(session, connection, tablet_ids, now) if _OLD_TIMERS in present else 0
    result["notices"] = _copy_notices(session, connection, now) if _OLD_NOTICES in present else 0

    session.add(Meta(key=MARKER_KEY, value=json.dumps(result, sort_keys=True), updated_at=now))
    try:
        session.commit()
    except IntegrityError:
        # A peer without the bootstrap lock was faster: its copy stands.
        session.rollback()
        return None
    return result


def _reflect(connection: Connection, name: str) -> Table:
    return Table(name, MetaData(), autoload_with=connection)


def _copy_config(session: Session, connection: Connection) -> bool:
    local = session.scalar(select(Source).where(Source.name == LEGACY_SOURCE))
    if local is None:  # the bootstrap creates it before; guard against a changed order
        raise RuntimeError("built-in source 'local' is missing")
    existing = session.scalar(select(Document.id).where(Document.source_id == local.id, Document.path == LEGACY_PATH))
    if existing is not None:
        return False
    table = _reflect(connection, _OLD_CONFIG)
    row = connection.execute(select(table).where(table.c.id == 1)).mappings().first()
    if row is None:
        return False
    text = row["yaml_text"]
    session.add(
        Document(
            source_id=local.id,
            path=LEGACY_PATH,
            kind=LEGACY_KIND,
            dashboard_id=LEGACY_DASHBOARD_ID,
            content=text,
            content_hash=content_hash(text),
            revision=1,
            updated_at=row["updated_at"] or utcnow(),
            updated_by=row["updated_by"] or "",
        )
    )
    session.flush()
    return True


def _copy_tablets(session: Session, connection: Connection) -> tuple[dict[int, int], int]:
    """Copy tablets by ``client_id``. Returns ``{old id: new id}`` (also for
    tablets that already existed, so their timers can follow) and the number copied."""
    table = _reflect(connection, _OLD_TABLETS)
    existing = {t.client_id: t for t in session.scalars(select(Tablet))}
    copied = 0
    id_map: dict[int, Tablet] = {}
    for row in connection.execute(select(table).order_by(table.c.id)).mappings():
        tablet = existing.get(row["client_id"])
        if tablet is None:
            tablet = Tablet(
                client_id=row["client_id"],
                name=row["name"] or "",
                room=row["room"],
                tile_order=row["tile_order"],
                created_at=row["created_at"] or utcnow(),
                updated_at=row["updated_at"] or utcnow(),
                last_seen_at=row["last_seen_at"],
            )
            session.add(tablet)
            copied += 1
        id_map[row["id"]] = tablet
    session.flush()  # parents first: timers reference the new ids
    return {old: tablet.id for old, tablet in id_map.items()}, copied


def _copy_timers(session: Session, connection: Connection, tablet_ids: dict[int, int], now: datetime) -> int:
    table = _reflect(connection, _OLD_TIMERS)
    copied = 0
    for row in connection.execute(select(table).where(table.c.ends_at > now).order_by(table.c.id)).mappings():
        duplicate = session.scalar(
            select(Timer.id).where(
                Timer.label == row["label"], Timer.started_at == row["started_at"], Timer.ends_at == row["ends_at"]
            )
        )
        if duplicate is not None:
            continue
        session.add(
            Timer(
                tablet_id=tablet_ids.get(row["tablet_id"]),
                room=row["room"],
                label=row["label"],
                duration_seconds=row["duration_seconds"],
                started_at=row["started_at"],
                ends_at=row["ends_at"],
                created_by=row["created_by"] or "",
                source=row["source"] or "tablet",
            )
        )
        copied += 1
    session.flush()
    return copied


def _copy_notices(session: Session, connection: Connection, now: datetime) -> int:
    table = _reflect(connection, _OLD_NOTICES)
    keys = {key for key in session.scalars(select(Notice.key)) if key}
    live = (table.c.expires_at.is_(None)) | (table.c.expires_at > now)
    copied = 0
    for row in connection.execute(select(table).where(live).order_by(table.c.id)).mappings():
        if row["key"] is not None and row["key"] in keys:
            continue
        session.add(
            Notice(
                key=row["key"],
                text=row["text"],
                icon=row["icon"] or "info",
                level=row["level"] or "info",
                room=row["room"],
                created_at=row["created_at"] or now,
                expires_at=row["expires_at"],
                source=row["source"] or "",
            )
        )
        copied += 1
    session.flush()
    return copied
