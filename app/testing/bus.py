"""An in-memory event bus with the core's semantics, for tests.

Mirrors ``core.bus.GlobalEventBus`` plus ``ModuleContext``:

* every subscriber receives the *same* payload object (as in the core — so a
  test catches code that keeps or mutates a payload it does not own),
* synchronous handlers run inline, coroutine handlers become tasks,
* a handler that raises is recorded in ``bus.errors`` instead of propagating
  (the core logs it); tests assert the list stays empty,
* ``request`` adds a fresh ``request_id`` and returns the first reply on the
  reply topic that echoes it, or ``None`` after the timeout.

Each plugin gets its own ``BusContext`` (``bus.context("name")``), like each
plugin gets its own ``ctx`` in the core. The bus does not tell a handler who
emitted — neither does the core's.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any
from uuid import uuid4

Handler = Callable[[dict[str, Any]], Any]


class MemoryBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = {}
        self.history: list[tuple[str, dict[str, Any]]] = []
        self.errors: list[BaseException] = []
        self._tasks: set[asyncio.Task[Any]] = set()

    def context(self, name: str) -> BusContext:
        return BusContext(self, name)

    def subscribe(self, topic: str, handler: Handler) -> None:
        handlers = self._subscribers.setdefault(topic, [])
        if handler not in handlers:
            handlers.append(handler)

    def unsubscribe(self, topic: str, handler: Handler) -> None:
        handlers = self._subscribers.get(topic, [])
        if handler in handlers:
            handlers.remove(handler)

    def emit(self, topic: str, payload: dict[str, Any] | None = None) -> None:
        payload = {} if payload is None else payload
        self.history.append((topic, payload))
        for handler in list(self._subscribers.get(topic, ())):
            try:
                if inspect.iscoroutinefunction(handler):
                    task = asyncio.get_running_loop().create_task(handler(payload))
                    self._tasks.add(task)
                    task.add_done_callback(self._task_done)
                else:
                    handler(payload)
            except Exception as exc:
                self.errors.append(exc)

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self.errors.append(task.exception())  # type: ignore[arg-type]

    def topics(self, topic: str) -> list[dict[str, Any]]:
        """Every payload emitted on ``topic`` so far, oldest first."""
        return [payload for name, payload in self.history if name == topic]

    async def settle(self, rounds: int = 5) -> None:
        """Let pending handler tasks and ``call_soon`` callbacks run."""
        for _ in range(rounds):
            await asyncio.sleep(0)


class BusContext:
    """What a plugin's ``ctx`` offers for the bus: subscribe, emit, request."""

    def __init__(self, bus: MemoryBus, name: str) -> None:
        self.bus = bus
        self.name = name
        self._subscriptions: list[tuple[str, Handler]] = []
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._reply_topics: set[str] = set()

    def subscribe(self, topic: str) -> Callable[[Handler], Handler]:
        def decorator(handler: Handler) -> Handler:
            self.bus.subscribe(topic, handler)
            self._subscriptions.append((topic, handler))
            return handler

        return decorator

    def emit(self, topic: str, payload: dict[str, Any] | None = None, *, cluster: bool = False) -> None:
        self.bus.emit(topic, payload)

    async def request(
        self, topic: str, payload: dict[str, Any] | None = None, *, reply_topic: str, timeout: float = 10.0
    ) -> dict[str, Any] | None:
        if reply_topic not in self._reply_topics:
            self.subscribe(reply_topic)(self._on_reply)
            self._reply_topics.add(reply_topic)
        request_id = str(uuid4())
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            self.emit(topic, {**(payload or {}), "request_id": request_id})
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return None
        finally:
            self._pending.pop(request_id, None)

    def _on_reply(self, payload: dict[str, Any]) -> None:
        request_id = payload.get("request_id") if isinstance(payload, dict) else None
        future = self._pending.get(request_id) if isinstance(request_id, str) else None
        if future is not None and not future.done():
            future.set_result(payload)

    def close(self) -> None:
        """Unsubscribe everything — what the core does when a plugin unloads."""
        for topic, handler in self._subscriptions:
            self.bus.unsubscribe(topic, handler)
        self._subscriptions.clear()
        self._reply_topics.clear()
