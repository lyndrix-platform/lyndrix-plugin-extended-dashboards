"""Database access for documents, tablets, timers and notices.

Plain synchronous functions — the service calls them through
``asyncio.to_thread``. Each one is a single short transaction.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from core.api import get_logger
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from ..model import database
from ..model.migration import (
    LEGACY_DASHBOARD_ID,
    LEGACY_KIND,
    LEGACY_PATH,
    LEGACY_SOURCE,
    content_hash,
)
from ..model.models import Document, DocumentRevision, Meta, Notice, Source, Tablet, Timer, utcnow
from ..model.sources import LOCAL_SOURCE

log = get_logger("Plugin:ExtendedDashboards:Repository")

CLIENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

MIN_TIMER_SECONDS = 1
MAX_TIMER_SECONDS = 24 * 3600
MAX_RUNNING_TIMERS = 20
# A finished timer stays visible this long so someone can see "done" on the wall.
FINISHED_VISIBLE = timedelta(minutes=10)
MAX_NOTICES = 20
MAX_NOTICE_MINUTES = 7 * 24 * 60
NOTICE_LEVELS = frozenset({"info", "ok", "warn", "alert"})
NOTICE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
ICON_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
LAST_SEEN_RESOLUTION = timedelta(minutes=1)


class NotFound(Exception):
    pass


class Invalid(ValueError):
    pass


class Conflict(Exception):
    """The document changed since the caller read it (optimistic concurrency)."""

    def __init__(self, message: str, *, revision: int = 0, content_hash: str | None = None):
        super().__init__(message)
        self.revision = revision
        self.content_hash = content_hash


REVISIONS_KEPT = 20
VERSION_KEY = "documents_version"


# ── Sources and documents ─────────────────────────────────────────────────────


def _source_dict(source: Source) -> dict[str, Any]:
    return {
        "id": source.id,
        "name": source.name,
        "type": source.type,
        "config": json.loads(source.config or "{}"),
        "writable": source.writable,
        "last_sync_at": source.last_sync_at,
        "last_error": source.last_error,
    }


def _document_dict(doc: Document, source_name: str) -> dict[str, Any]:
    return {
        "id": doc.id,
        "source": source_name,
        "path": doc.path,
        "kind": doc.kind,
        "dashboard_id": doc.dashboard_id,
        "content": doc.content,
        "content_hash": doc.content_hash,
        "revision": doc.revision,
        "error": json.loads(doc.error) if doc.error else None,
        "error_at": doc.error_at,
        "error_hash": doc.error_hash,
        "updated_at": doc.updated_at,
        "updated_by": doc.updated_by,
    }


def get_source(name: str) -> dict[str, Any] | None:
    with database.get_session() as session:
        source = session.scalar(select(Source).where(Source.name == name))
        return _source_dict(source) if source else None


def get_document(source: str, path: str) -> dict[str, Any] | None:
    with database.get_session() as session:
        row = session.execute(
            select(Document, Source.name)
            .join(Source, Source.id == Document.source_id)
            .where(Source.name == source, Document.path == path)
        ).first()
        return _document_dict(*row) if row else None


def list_documents(*, source: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
    with database.get_session() as session:
        query = select(Document, Source.name).join(Source, Source.id == Document.source_id)
        if source is not None:
            query = query.where(Source.name == source)
        if kind is not None:
            query = query.where(Document.kind == kind)
        return [_document_dict(*row) for row in session.execute(query.order_by(Source.name, Document.path)).all()]


def upsert_document(
    source: str,
    path: str,
    *,
    kind: str,
    content: str,
    updated_by: str,
    dashboard_id: str | None = None,
    expected_revision: int | None = None,
    expected_hash: str | None = None,
    require_expected: bool = False,
) -> dict[str, Any]:
    """Store ``content`` as the document's current valid revision.

    The revision rises only when the content hash differs from the stored one;
    storing identical content again changes nothing (not even ``updated_by``).
    A successful store clears a recorded ``error``. The returned dict carries
    ``changed`` (bool) in addition to the document fields. A ``db`` source also
    keeps the new revision in its history (the newest ``REVISIONS_KEPT``).

    Optimistic concurrency: with ``expected_revision`` / ``expected_hash`` the
    store happens only if the stored document still has them (revision ``0``
    means "must not exist yet"), else ``Conflict``. ``require_expected`` without
    either value means "must not exist yet". The row is locked while it is
    compared, so two writers cannot both pass.
    """

    digest = content_hash(content)
    checking = require_expected or expected_revision is not None or expected_hash is not None
    if require_expected and expected_revision is None and expected_hash is None:
        expected_revision = 0

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            src = session.scalar(select(Source).where(Source.name == source))
            if src is None:
                raise NotFound(f"source '{source}' does not exist")
            doc = session.scalar(
                select(Document).where(Document.source_id == src.id, Document.path == path).with_for_update()
            )
            current_revision = doc.revision if doc is not None else 0
            if checking:
                if expected_revision is not None and expected_revision != current_revision:
                    raise Conflict(
                        "the document was changed by someone else",
                        revision=current_revision,
                        content_hash=doc.content_hash if doc is not None and current_revision else None,
                    )
                if expected_hash is not None and (
                    doc is None or current_revision == 0 or doc.content_hash != expected_hash
                ):
                    raise Conflict(
                        "the document was changed by someone else",
                        revision=current_revision,
                        content_hash=doc.content_hash if doc is not None and current_revision else None,
                    )
            changed = doc is None or doc.content_hash != digest
            if doc is None:
                doc = Document(source_id=src.id, path=path, kind=kind, content=content, content_hash="", revision=0)
                session.add(doc)
            if changed:
                doc.content = content
                doc.content_hash = digest
                doc.revision += 1
                doc.updated_at = utcnow()
                doc.updated_by = updated_by[:120]
                if src.type == "db":
                    session.flush()  # the revision row needs the document's id
                    _add_revision(session, doc)
            doc.error, doc.error_at, doc.error_hash = None, None, None
            doc.kind = kind
            doc.dashboard_id = dashboard_id
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                if checking:  # a peer created the row between our read and our insert
                    raise Conflict("the document was created by someone else") from exc
                raise
            return {**_document_dict(doc, source), "changed": changed}

    return database.retry_write(_write)


def _add_revision(session: Any, doc: Document) -> None:
    session.add(
        DocumentRevision(
            document_id=doc.id,
            revision=doc.revision,
            content=doc.content,
            content_hash=doc.content_hash,
            updated_at=doc.updated_at,
            updated_by=doc.updated_by,
        )
    )
    session.execute(
        delete(DocumentRevision).where(
            DocumentRevision.document_id == doc.id, DocumentRevision.revision <= doc.revision - REVISIONS_KEPT
        )
    )


def record_document_error(
    source: str, path: str, *, kind: str, issues: list[dict[str, Any]], rejected_hash: str
) -> bool:
    """Remember why the newest text from the source was rejected; the last valid
    content stays. A document that was never valid gets a placeholder row
    (revision 0, empty content) so the error is visible. Returns True when the
    stored error changed (an identical error is not rewritten, ``error_at`` stays)."""
    encoded = json.dumps(issues, sort_keys=True)

    def _write() -> bool:
        with database.get_session() as session:
            src = session.scalar(select(Source).where(Source.name == source))
            if src is None:
                raise NotFound(f"source '{source}' does not exist")
            doc = session.scalar(
                select(Document).where(Document.source_id == src.id, Document.path == path).with_for_update()
            )
            if doc is None:
                doc = Document(
                    source_id=src.id, path=path, kind=kind, content="", content_hash="", revision=0, updated_by=""
                )
                session.add(doc)
            elif doc.error == encoded and doc.error_hash == rejected_hash and doc.kind == kind:
                return False
            doc.kind = kind
            doc.error, doc.error_hash = encoded, rejected_hash
            doc.error_at = utcnow()
            session.commit()
            return True

    return database.retry_write(_write)


def delete_document(source: str, path: str) -> bool:
    """Remove a document (and its history). Returns False when it did not exist."""

    def _write() -> bool:
        with database.get_session() as session:
            src = session.scalar(select(Source).where(Source.name == source))
            if src is None:
                return False
            doc = session.scalar(select(Document).where(Document.source_id == src.id, Document.path == path))
            if doc is None:
                return False
            session.execute(delete(DocumentRevision).where(DocumentRevision.document_id == doc.id))
            session.delete(doc)
            session.commit()
            return True

    return database.retry_write(_write)


def list_revisions(source: str, path: str) -> list[dict[str, Any]]:
    """History of a ``db`` document, newest first, without the content."""
    with database.get_session() as session:
        row = session.execute(
            select(Document, Source)
            .join(Source, Source.id == Document.source_id)
            .where(Source.name == source, Document.path == path)
        ).first()
        if row is None:
            raise NotFound(f"document '{source}/{path}' does not exist")
        doc, src = row
        if src.type != "db":
            return []
        items = session.scalars(
            select(DocumentRevision)
            .where(DocumentRevision.document_id == doc.id)
            .order_by(DocumentRevision.revision.desc())
        ).all()
        out = [
            {
                "revision": r.revision,
                "content_hash": r.content_hash,
                "updated_at": r.updated_at,
                "updated_by": r.updated_by,
            }
            for r in items
        ]
        if doc.revision > 0 and not any(r["revision"] == doc.revision for r in out):
            # Written before the history existed (the takeover): the current text is revision N.
            out.insert(
                0,
                {
                    "revision": doc.revision,
                    "content_hash": doc.content_hash,
                    "updated_at": doc.updated_at,
                    "updated_by": doc.updated_by,
                },
            )
        return out


def get_revision(source: str, path: str, revision: int) -> dict[str, Any]:
    """One revision with its content (``db`` sources only)."""
    with database.get_session() as session:
        row = session.execute(
            select(Document, Source)
            .join(Source, Source.id == Document.source_id)
            .where(Source.name == source, Document.path == path)
        ).first()
        if row is None or row[1].type != "db":
            raise NotFound(f"document '{source}/{path}' has no history")
        doc = row[0]
        if revision == doc.revision and doc.revision > 0:
            return {
                "revision": doc.revision,
                "content": doc.content,
                "content_hash": doc.content_hash,
                "updated_at": doc.updated_at,
                "updated_by": doc.updated_by,
            }
        rev = session.scalar(
            select(DocumentRevision).where(
                DocumentRevision.document_id == doc.id, DocumentRevision.revision == revision
            )
        )
        if rev is None:
            raise NotFound(f"revision {revision} is not kept")
        return {
            "revision": rev.revision,
            "content": rev.content,
            "content_hash": rev.content_hash,
            "updated_at": rev.updated_at,
            "updated_by": rev.updated_by,
        }


# ── Sources ───────────────────────────────────────────────────────────────────


def list_sources() -> list[dict[str, Any]]:
    with database.get_session() as session:
        counts = dict(
            session.execute(select(Document.source_id, func.count()).group_by(Document.source_id)).all()  # type: ignore[arg-type]
        )
        return [
            {**_source_dict(s), "documents": counts.get(s.id, 0)}
            for s in session.scalars(select(Source).order_by(Source.id))
        ]


def create_source(
    name: str, source_type: str, config: dict[str, Any], *, writable: bool | None = None
) -> dict[str, Any]:
    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            session.add(
                Source(name=name, type=source_type, config=json.dumps(config, sort_keys=True), writable=writable)
            )
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise Invalid(f"source '{name}' already exists") from exc
        found = get_source(name)
        assert found is not None
        return found

    return database.retry_write(_write)


def update_source_config(name: str, config: dict[str, Any], *, writable: bool | None) -> dict[str, Any]:
    """Replace a source's configuration; the write capability must be checked again."""

    def _write() -> None:
        with database.get_session() as session:
            src = session.scalar(select(Source).where(Source.name == name))
            if src is None:
                raise NotFound(f"source '{name}' does not exist")
            src.config = json.dumps(config, sort_keys=True)
            src.writable = writable
            src.last_error = None
            src.updated_at = utcnow()
            session.commit()

    database.retry_write(_write)
    found = get_source(name)
    assert found is not None
    return found


def delete_source(name: str) -> int:
    """Remove a source with its documents; returns how many documents went with it."""
    if name == LOCAL_SOURCE:
        raise Invalid("the built-in source 'local' cannot be deleted")

    def _write() -> int:
        with database.get_session() as session:
            src = session.scalar(select(Source).where(Source.name == name))
            if src is None:
                raise NotFound(f"source '{name}' does not exist")
            ids = list(session.scalars(select(Document.id).where(Document.source_id == src.id)))
            if ids:
                session.execute(delete(DocumentRevision).where(DocumentRevision.document_id.in_(ids)))
                session.execute(delete(Document).where(Document.source_id == src.id))
            session.delete(src)
            session.commit()
            return len(ids)

    return database.retry_write(_write)


def set_source_status(
    name: str,
    *,
    synced: bool = False,
    last_error: str | None = None,
    writable: bool | None = None,
    set_writable: bool = False,
) -> None:
    """Record the outcome of a sync (``synced``) and/or a write check (``set_writable``)."""

    def _write() -> None:
        with database.get_session() as session:
            src = session.scalar(select(Source).where(Source.name == name))
            if src is None:
                return  # deleted meanwhile
            if synced:
                src.last_sync_at = utcnow()
            src.last_error = last_error[:2000] if last_error else None
            if set_writable:
                src.writable = writable
            session.commit()

    database.retry_write(_write)


# ── Catalog feed and version counter ──────────────────────────────────────────


def bump_version() -> int:
    """Increase the shared documents counter and return the new value."""

    def _write() -> int:
        with database.get_session() as session:
            meta = session.scalar(select(Meta).where(Meta.key == VERSION_KEY).with_for_update())
            if meta is None:
                meta = Meta(key=VERSION_KEY, value="1")
                session.add(meta)
                value = 1
            else:
                value = (int(meta.value) if meta.value.isdigit() else 0) + 1
                meta.value, meta.updated_at = str(value), utcnow()
            try:
                session.commit()
            except IntegrityError:
                session.rollback()  # a peer created the counter first: take the normal path again
                raise
            return value

    try:
        return database.retry_write(_write)
    except IntegrityError:
        return database.retry_write(_write)


def documents_version() -> int:
    raw = get_meta(VERSION_KEY)
    return int(raw) if raw and raw.isdigit() else 0


def load_catalog_rows() -> dict[str, Any]:
    """Everything the catalog needs, in the order that decides duplicate ids:
    by source id, then path."""
    with database.get_session() as session:
        sources = {s.id: s for s in session.scalars(select(Source).order_by(Source.id))}
        docs = session.scalars(select(Document).order_by(Document.source_id, Document.path)).all()
        raw = session.get(Meta, VERSION_KEY)
        version = int(raw.value) if raw is not None and raw.value.isdigit() else 0
        rows = []
        for doc in docs:
            src = sources.get(doc.source_id)
            if src is None:
                continue
            rows.append(
                {
                    **_document_dict(doc, src.name),
                    "source_type": src.type,
                    "source_writable": bool(src.writable) if src.type != "db" else True,
                }
            )
        return {"version": version, "documents": rows}


def list_dashboard_ids(exclude: tuple[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """``dashboard_id -> (source, path)`` of every stored dashboard document,
    optionally without one document — for the duplicate check on save."""
    with database.get_session() as session:
        rows = session.execute(
            select(Document.dashboard_id, Source.name, Document.path)
            .join(Source, Source.id == Document.source_id)
            .where(Document.kind == "dashboard", Document.dashboard_id.is_not(None), Document.revision > 0)
            .order_by(Source.id, Document.path)
        ).all()
    out: dict[str, tuple[str, str]] = {}
    for dashboard_id, source, path in rows:
        if exclude == (source, path):
            continue
        out.setdefault(dashboard_id, (source, path))
    return out


def get_meta(key: str) -> str | None:
    with database.get_session() as session:
        meta = session.get(Meta, key)
        return meta.value if meta else None


def set_meta(key: str, value: str) -> None:
    def _write() -> None:
        with database.get_session() as session:
            meta = session.get(Meta, key)
            if meta is None:
                session.add(Meta(key=key, value=value))
            else:
                meta.value, meta.updated_at = value, utcnow()
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                meta = session.get(Meta, key)
                if meta is not None:
                    meta.value, meta.updated_at = value, utcnow()
                    session.commit()

    database.retry_write(_write)


def delete_meta(key: str) -> None:
    def _write() -> None:
        with database.get_session() as session:
            session.execute(delete(Meta).where(Meta.key == key))
            session.commit()

    database.retry_write(_write)


# ── Legacy wall configuration (one document until H2/H3 replace the format) ──


def load_config_doc() -> dict[str, Any] | None:
    doc = get_document(LEGACY_SOURCE, LEGACY_PATH)
    if doc is None:
        return None
    return {
        "yaml": doc["content"],
        "etag": doc["content_hash"],
        "updated_at": doc["updated_at"],
        "updated_by": doc["updated_by"],
    }


# Called (in the writer's thread) after the legacy document changed. The wall
# dashboard derivation (``logic/wall.py``) registers here; the store itself
# knows nothing about dashboards.
_legacy_saved_hook: Callable[[dict[str, Any]], None] | None = None


def set_legacy_saved_hook(hook: Callable[[dict[str, Any]], None] | None) -> None:
    global _legacy_saved_hook
    _legacy_saved_hook = hook


def save_config_doc(yaml_text: str, updated_by: str) -> dict[str, Any]:
    """Store the wall configuration; returns the document (see ``upsert_document``).

    A failing follow-up (keeping ``wall.yaml`` in step) never fails the save.
    """
    doc = upsert_document(
        LEGACY_SOURCE,
        LEGACY_PATH,
        kind=LEGACY_KIND,
        content=yaml_text,
        updated_by=updated_by,
        dashboard_id=LEGACY_DASHBOARD_ID,
    )
    hook = _legacy_saved_hook
    if hook is not None and doc.get("changed"):
        try:
            hook(doc)
        except Exception as exc:  # never block the legacy save
            log.error(f"Legacy save: deriving the wall dashboard failed - {type(exc).__name__}: {exc}")
    return doc


# ── Tablets ───────────────────────────────────────────────────────────────────


def check_client_id(client_id: Any) -> str:
    if not isinstance(client_id, str) or not CLIENT_ID_RE.match(client_id):
        raise Invalid("client id must be 1–64 characters of a-z, 0-9, '-' or '_'")
    return client_id


def list_tablets() -> list[dict[str, Any]]:
    with database.get_session() as session:
        return [t.to_dict() for t in session.scalars(select(Tablet).order_by(Tablet.client_id))]


def get_tablet(client_id: str) -> dict[str, Any] | None:
    with database.get_session() as session:
        tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
        return tablet.to_dict() if tablet else None


def upsert_tablet(client_id: str, *, name: str, room: str | None, tile_order: list[str]) -> dict[str, Any]:
    check_client_id(client_id)

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
            if tablet is None:
                tablet = Tablet(client_id=client_id, created_at=utcnow())
                session.add(tablet)
            tablet.name = name[:120]
            tablet.room = room
            tablet.tile_order = json.dumps(tile_order) if tile_order else None
            tablet.updated_at = utcnow()
            session.commit()
            return tablet.to_dict()

    return database.retry_write(_write)


def delete_tablet(client_id: str) -> None:
    def _write() -> None:
        with database.get_session() as session:
            tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
            if tablet is None:
                raise NotFound(f"tablet '{client_id}' does not exist")
            # ON DELETE SET NULL keeps its timers; done by the database.
            session.delete(tablet)
            session.commit()

    database.retry_write(_write)


def touch_tablet(client_id: str) -> None:
    """Record that a tablet connected. At most one write per minute per tablet."""

    def _write() -> None:
        with database.get_session() as session:
            tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
            now = utcnow()
            if tablet is None or (tablet.last_seen_at and now - tablet.last_seen_at < LAST_SEEN_RESOLUTION):
                return
            tablet.last_seen_at = now
            session.commit()

    database.retry_write(_write)


# ── Timers ────────────────────────────────────────────────────────────────────


def _prune(session: Any, now: datetime) -> None:
    session.execute(delete(Timer).where(Timer.ends_at < now - FINISHED_VISIBLE))


def list_timers(now: datetime | None = None) -> list[dict[str, Any]]:
    """Running timers plus those that finished within the last ten minutes."""
    current = now or utcnow()
    with database.get_session() as session:
        rows = session.execute(
            select(Timer, Tablet.client_id)
            .outerjoin(Tablet, Tablet.id == Timer.tablet_id)
            .where(Timer.ends_at >= current - FINISHED_VISIBLE)
            .order_by(Timer.ends_at, Timer.id)
        ).all()
        return [timer.to_dict(current, client_id) for timer, client_id in rows]


def create_timer(
    *,
    label: str,
    seconds: int,
    client_id: str | None = None,
    room: str | None = None,
    created_by: str = "",
    source: str = "tablet",
    now: datetime | None = None,
) -> dict[str, Any]:
    label = (label or "").strip()
    if not label or len(label) > 80:
        raise Invalid("a timer needs a label of 1–80 characters")
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, int)
        or not MIN_TIMER_SECONDS <= seconds <= MAX_TIMER_SECONDS
    ):
        raise Invalid(f"timer length must be {MIN_TIMER_SECONDS}–{MAX_TIMER_SECONDS} seconds")
    if client_id is not None:
        check_client_id(client_id)
    current = now or utcnow()

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            _prune(session, current)
            running = session.scalar(select(func.count()).select_from(Timer).where(Timer.ends_at > current))
            if (running or 0) >= MAX_RUNNING_TIMERS:
                raise Invalid(f"there are already {MAX_RUNNING_TIMERS} timers running")
            tablet = None
            if client_id is not None:
                tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
                if tablet is None:
                    raise NotFound(f"tablet '{client_id}' is not registered")
            timer = Timer(
                tablet_id=tablet.id if tablet else None,
                room=room or (tablet.room if tablet else None),
                label=label,
                duration_seconds=seconds,
                started_at=current,
                ends_at=current + timedelta(seconds=seconds),
                created_by=created_by[:120],
                source=source[:32],
            )
            session.add(timer)
            session.commit()
            return timer.to_dict(current, client_id)

    return database.retry_write(_write)


def delete_timer(timer_id: int) -> None:
    def _write() -> None:
        with database.get_session() as session:
            timer = session.get(Timer, timer_id)
            if timer is None:
                raise NotFound(f"timer {timer_id} does not exist")
            session.delete(timer)
            session.commit()

    database.retry_write(_write)


def counts() -> dict[str, int]:
    """One cheap query per table for health()."""
    with database.get_session() as session:
        return {
            "tablets": session.scalar(select(func.count()).select_from(Tablet)) or 0,
            "timers": session.scalar(select(func.count()).select_from(Timer)) or 0,
        }


# ── Notices (chips sent by automations or services) ──────────────────────────


def list_notices(now: datetime | None = None) -> list[dict[str, Any]]:
    current = now or utcnow()
    with database.get_session() as session:
        rows = session.scalars(
            select(Notice)
            .where((Notice.expires_at.is_(None)) | (Notice.expires_at > current))
            .order_by(Notice.created_at.desc(), Notice.id.desc())
        ).all()
        return [row.to_dict() for row in rows]


def put_notice(
    *,
    text: str,
    key: str | None = None,
    icon: str | None = None,
    level: str = "info",
    room: str | None = None,
    minutes: int | None = None,
    source: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    text = " ".join((text or "").split())
    if not text or len(text) > 160:
        raise Invalid("a notice needs a text of 1–160 characters")
    if key is not None and not NOTICE_KEY_RE.match(key):
        raise Invalid("key must be 1–64 characters: a-z, 0-9, _ . : -")
    if icon is not None and not ICON_RE.match(icon):
        raise Invalid("icon must be an icon name like 'local_laundry_service'")
    if level not in NOTICE_LEVELS:
        raise Invalid(f"level must be one of {', '.join(sorted(NOTICE_LEVELS))}")
    if minutes is not None and (isinstance(minutes, bool) or not 1 <= minutes <= MAX_NOTICE_MINUTES):
        raise Invalid(f"minutes must be 1–{MAX_NOTICE_MINUTES}")
    current = now or utcnow()

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            session.execute(delete(Notice).where(Notice.expires_at.is_not(None), Notice.expires_at <= current))
            notice = session.scalar(select(Notice).where(Notice.key == key)) if key else None
            if notice is None:
                active = session.scalar(select(func.count()).select_from(Notice)) or 0
                if active >= MAX_NOTICES:
                    raise Invalid(f"there are already {MAX_NOTICES} notices")
                notice = Notice(key=key)
                session.add(notice)
            notice.text = text
            notice.icon = icon or "info"
            notice.level = level
            notice.room = room
            notice.created_at = current
            notice.expires_at = current + timedelta(minutes=minutes) if minutes else None
            notice.source = source[:64]
            session.commit()
            return notice.to_dict()

    return database.retry_write(_write)


def delete_notice(*, notice_id: int | None = None, key: str | None = None) -> None:
    def _write() -> None:
        with database.get_session() as session:
            if notice_id is not None:
                notice = session.get(Notice, notice_id)
            else:
                notice = session.scalar(select(Notice).where(Notice.key == key))
            if notice is None:
                raise NotFound("no such notice")
            session.delete(notice)
            session.commit()

    database.retry_write(_write)
