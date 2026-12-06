"""Database helpers for Extended Dashboards.

Cluster notes (core API ≥ 1.7): N core instances share one MariaDB. Bootstrap
DDL runs under ``db_instance.advisory_lock("lyndrix_bootstrap")`` and treats
"already exists" as "a peer did it". MariaDB ≥ 11.6 runs
``innodb_snapshot_isolation=ON``: a REPEATABLE READ transaction that updates a
row another transaction changed since its first read fails with error 1020
instead of waiting — so sessions run READ COMMITTED and the short write
transactions are retried on 1020/1205/1213 (``retry_write``).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from typing import TypeVar

from core.api import db_instance, get_logger
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .migration import LEGACY_SOURCE, migrate_from_wall_dashboard
from .models import Source, _Base

log = get_logger("Plugin:ExtendedDashboards:DB")

T = TypeVar("T")

RETRYABLE_CODES = frozenset({1020, 1205, 1213})  # snapshot conflict, lock wait timeout, deadlock
_EXISTS_CODES = frozenset({1050, 1060, 1061})  # table / column / index already exists
_EXISTS_TEXT = ("already exists", "duplicate column")


def db_error_code(exc: BaseException) -> int | None:
    """The MySQL/MariaDB error number behind a (SQLAlchemy-wrapped) DB error."""
    orig = getattr(exc, "orig", None) or exc
    errno = getattr(orig, "errno", None)
    if isinstance(errno, int):
        return errno
    args = getattr(orig, "args", ())
    if args and isinstance(args[0], int):
        return args[0]
    match = re.match(r"\(?(\d{4})", str(orig))
    return int(match.group(1)) if match else None


def is_retryable(exc: BaseException) -> bool:
    return db_error_code(exc) in RETRYABLE_CODES


def is_already_exists(exc: BaseException) -> bool:
    if db_error_code(exc) in _EXISTS_CODES:
        return True
    message = str(getattr(exc, "orig", None) or exc).lower()
    return any(fragment in message for fragment in _EXISTS_TEXT)


def retry_write(fn: Callable[[], T], *, attempts: int = 3, pause: float = 0.05) -> T:
    """Run ``fn()`` — one complete short transaction — again on 1020/1205/1213."""
    for attempt in range(attempts):
        try:
            return fn()
        except Exception as exc:
            if attempt + 1 < attempts and is_retryable(exc):
                log.debug(f"DB: retrying write after {db_error_code(exc)} (attempt {attempt + 1})")
                time.sleep(pause * (attempt + 1))
                continue
            raise
    raise AssertionError("unreachable")  # pragma: no cover


def _bootstrap_lock():
    lock = getattr(db_instance, "advisory_lock", None)  # core API ≥ 1.7
    return lock("lyndrix_bootstrap") if callable(lock) else nullcontext()


def ensure_tables() -> None:
    """Create the plugin's tables, the built-in source and take over the wall
    dashboard plugin's data once. Idempotent and safe when several instances
    boot at once: serialized by the core bootstrap lock, and a lost race
    ("table already exists", duplicate source) counts as success."""
    if not db_instance.is_connected or not db_instance.engine:
        raise RuntimeError("Database engine not ready — call after db:connected")
    with _bootstrap_lock():
        try:
            _Base.metadata.create_all(db_instance.engine, checkfirst=True)
        except Exception as exc:
            if not is_already_exists(exc):
                raise
            log.info("DB: a peer created the Extended Dashboards tables concurrently — re-checking")
            _Base.metadata.create_all(db_instance.engine, checkfirst=True)
        _ensure_columns()
        _ensure_local_source()
        _take_over_predecessor_data()
    log.info("DB: Extended Dashboards tables ready")


# Columns added after the first release of a table; create_all never alters one.
_ADDED_COLUMNS = (("extended_dashboards_documents", "error_hash", "VARCHAR(64) NULL"),)


def _ensure_columns() -> None:
    """Add columns that older installations of a table lack. Idempotent: a peer
    that added one first ("duplicate column") counts as success."""
    inspector = inspect(db_instance.engine)
    for table, column, ddl in _ADDED_COLUMNS:
        if column in {c["name"] for c in inspector.get_columns(table)}:
            continue
        try:
            with db_instance.engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        except Exception as exc:
            if not is_already_exists(exc):
                raise
        log.info(f"DB: added column {table}.{column}")


def _ensure_local_source() -> None:
    """The built-in database source ``local`` exists exactly once."""

    def _write() -> None:
        with get_session() as session:
            if session.scalar(select(Source.id).where(Source.name == LEGACY_SOURCE)) is not None:
                return
            session.add(Source(name=LEGACY_SOURCE, type="db", config="{}", writable=True))
            try:
                session.commit()
            except IntegrityError:
                session.rollback()  # a peer inserted it between our check and the insert

    retry_write(_write)


def _take_over_predecessor_data() -> None:
    """Never blocks the bootstrap: when the old tables cannot be read (say, a
    much older schema), the plugin starts empty and the next start tries again,
    because the marker is only written together with a complete copy."""

    def _write() -> None:
        with get_session() as session:
            result = migrate_from_wall_dashboard(session)
        if result is not None:
            log.info(
                "DB: took over the wall dashboard data — "
                f"config {result['config']}, tablets {result['tablets']}, "
                f"timers {result['timers']}, notices {result['notices']} (old tables found: "
                f"{', '.join(result['found']) or 'none'})"
            )

    try:
        retry_write(_write)
    except Exception as exc:
        log.error(f"DB: taking over the wall dashboard data failed, will retry on the next start — {exc}")


@contextmanager
def get_session() -> Generator[Session, None, None]:
    """Yield a READ COMMITTED session (no-op on SQLite), rolling back on error."""
    if not db_instance.is_connected or not db_instance.SessionLocal:
        raise RuntimeError("Database not connected")
    session: Session = db_instance.SessionLocal()
    try:
        bind = session.get_bind()
        if bind is not None and getattr(bind.dialect, "name", "") in ("mysql", "mariadb"):
            session.connection(execution_options={"isolation_level": "READ COMMITTED"})
    except Exception as exc:  # isolation is an optimisation, never a reason to fail
        log.debug(f"DB: READ COMMITTED not applied: {exc}")
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
