"""A lock across core instances for one named piece of work.

A git checkout and a folder source live in storage every instance shares. Two
instances working on the same source at once collide in git itself
(``index.lock: File exists``) or push past each other. The per-process
``asyncio.Lock`` cannot see the other instance; the core's database advisory
lock (MariaDB ``GET_LOCK``, core API >= 1.7) can.

On one instance, on SQLite and on an older core there is nothing to serialise
against and the block simply runs.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from core.api import db_instance, get_logger

log = get_logger("Plugin:ExtendedDashboards:lock")

#: How long a caller waits for the other instance before giving up.
WAIT_SECONDS = 30
_PREFIX = "edash_src:"
_SERVER_DIALECTS = ("mysql", "mariadb")


class Busy(Exception):
    """Another instance holds the lock and did not release it in time."""


def available() -> bool:
    """Is there a database that can hold a lock across instances?"""
    engine = getattr(db_instance, "engine", None)
    dialect = getattr(getattr(engine, "dialect", None), "name", None)
    return callable(getattr(db_instance, "advisory_lock", None)) and dialect in _SERVER_DIALECTS


@asynccontextmanager
async def cluster_lock(name: str, *, wait: int = WAIT_SECONDS) -> AsyncIterator[None]:
    """Hold the cross-instance lock ``name`` for the block. Raises ``Busy``
    when another instance keeps it longer than ``wait`` seconds — the block
    then does not run. The lock sits on its own database connection and is
    taken and released off the event loop."""
    if not available():
        yield
        return
    holder = db_instance.advisory_lock(_PREFIX + name, timeout=wait, warn=False)
    entering = asyncio.ensure_future(asyncio.to_thread(holder.__enter__))
    try:
        held = await asyncio.shield(entering)
    except asyncio.CancelledError:
        # The thread still finishes and may get the lock; give it back then.
        entering.add_done_callback(lambda done: _release_later(holder, done))
        raise
    try:
        if not held:
            raise Busy(name)
        yield
    finally:
        await asyncio.shield(asyncio.to_thread(_release, holder))


def _release(holder: object) -> None:
    try:
        holder.__exit__(None, None, None)  # type: ignore[attr-defined]
    except Exception as exc:
        log.warning(f"Cluster lock: release failed - {type(exc).__name__}")


def _release_later(holder: object, done: asyncio.Future) -> None:
    if not done.cancelled() and done.exception() is None:
        threading.Thread(target=_release, args=(holder,), daemon=True).start()
