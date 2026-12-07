"""The lock across core instances around work on one source."""

import asyncio
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.logic import cluster_lock as module
from app.logic.cluster_lock import Busy, cluster_lock


class FakeDatabase:
    """``db_instance`` with an advisory lock that records what happens to it."""

    def __init__(self, dialect="mariadb", grant=True, delay=0.0):
        self.engine = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.grant = grant
        self.delay = delay
        self.events = []
        self.threads = set()
        self.released = threading.Event()

    @contextmanager
    def advisory_lock(self, name, timeout=60, *, warn=True):
        self.threads.add(threading.current_thread().name)
        if self.delay:
            threading.Event().wait(self.delay)
        self.events.append(("enter", name, timeout, warn))
        try:
            yield self.grant
        finally:
            self.threads.add(threading.current_thread().name)
            self.events.append(("exit", name))
            self.released.set()


def use(monkeypatch, database):
    monkeypatch.setattr(module, "db_instance", database)
    return database


def test_the_block_runs_under_the_database_lock_and_off_the_loop(monkeypatch):
    database = use(monkeypatch, FakeDatabase())

    async def run():
        async with cluster_lock("garden"):
            assert database.events == [("enter", "edash_src:garden", module.WAIT_SECONDS, False)]
        return threading.current_thread().name

    loop_thread = asyncio.run(run())
    assert database.events[-1] == ("exit", "edash_src:garden")
    assert loop_thread not in database.threads, "taken and released in worker threads"


def test_a_lock_another_instance_keeps_means_busy_and_the_block_does_not_run(monkeypatch):
    database = use(monkeypatch, FakeDatabase(grant=False))
    ran = []

    async def run():
        async with cluster_lock("garden"):
            ran.append(True)

    with pytest.raises(Busy):
        asyncio.run(run())
    assert ran == []
    assert database.events[-1][0] == "exit", "the waiting connection is given back"


def test_an_error_in_the_block_still_releases(monkeypatch):
    database = use(monkeypatch, FakeDatabase())

    async def run():
        async with cluster_lock("garden"):
            raise RuntimeError("git failed")

    with pytest.raises(RuntimeError):
        asyncio.run(run())
    assert [event[0] for event in database.events] == ["enter", "exit"]


@pytest.mark.parametrize(
    "database",
    [
        FakeDatabase(dialect="sqlite"),
        SimpleNamespace(engine=None),
        SimpleNamespace(engine=SimpleNamespace(dialect=SimpleNamespace(name="mariadb"))),  # core < 1.7
    ],
)
def test_without_a_shared_database_the_block_simply_runs(monkeypatch, database):
    use(monkeypatch, database)
    ran = []

    async def run():
        async with cluster_lock("garden"):
            ran.append(True)

    asyncio.run(run())
    assert ran == [True]
    assert getattr(database, "events", []) == []


def test_cancelled_while_waiting_gives_the_lock_back_once_it_arrives(monkeypatch):
    database = use(monkeypatch, FakeDatabase(delay=0.2))
    ran = []

    async def body():
        async with cluster_lock("garden"):
            ran.append(True)

    async def run():
        task = asyncio.ensure_future(body())
        await asyncio.sleep(0.05)  # the worker thread is waiting for the lock
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.to_thread(database.released.wait, 3)

    asyncio.run(run())
    assert ran == []
    assert [event[0] for event in database.events] == ["enter", "exit"], "nothing stays locked"
