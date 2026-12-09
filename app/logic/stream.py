"""Fan-out of state changes to the open dashboard streams.

Every open SSE connection is a ``Subscriber``. Changes are not pushed one by
one: the first change opens a 150 ms window, a later state of an entity
replaces the earlier one inside it, and the window closes with one frame event
per subscriber. A light fading over two seconds produces a dozen frames
instead of a hundred, and a scene that touches eight lights is one frame.

A tablet that stops reading (asleep, bad Wi-Fi) must not hold memory: when its
queue is full, the queue is dropped and replaced by one ``resync`` marker —
the stream handler then sends a fresh snapshot instead of stale frames.
"""

from __future__ import annotations

import asyncio
from typing import Any

BATCH_WINDOW_SECONDS = 0.15
MAX_QUEUE = 64

Event = tuple[str, Any]


class Subscriber:
    def __init__(self, *, max_queue: int = MAX_QUEUE, frame_event: str = "state") -> None:
        self.frame_event = frame_event
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=max_queue)
        self.pending: dict[str, dict[str, Any] | None] = {}

    def reset(self) -> None:
        """Forget everything not yet sent — a snapshot taken right now covers it."""
        while not self.queue.empty():
            self.queue.get_nowait()
        self.pending.clear()

    def offer(self, event: Event) -> None:
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self.reset()
            self.queue.put_nowait(("resync", None))


class StreamHub:
    def __init__(self, window: float = BATCH_WINDOW_SECONDS) -> None:
        self.window = window
        self._subscribers: list[Subscriber] = []
        self._timer: asyncio.TimerHandle | None = None

    def __len__(self) -> int:
        return len(self._subscribers)

    def add(self, subscriber: Subscriber) -> Subscriber:
        """Register a subscriber made elsewhere (a dashboard stream creates its own
        and joins the hub only once it is really open)."""
        if subscriber not in self._subscribers:
            self._subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        if subscriber in self._subscribers:
            self._subscribers.remove(subscriber)
        if not self._subscribers and self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def replace(self, subscriber: Subscriber, changes: dict[str, dict[str, Any] | None]) -> None:
        """Queue complete states for one subscriber's next frame: a later state
        of an entity replaces the earlier one, ``None`` (removed) included."""
        if subscriber not in self._subscribers or not changes:
            return
        subscriber.pending.update(changes)
        if self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self.window, self.flush)

    def flush(self) -> None:
        """Close the window: one frame event per subscriber with changes."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for subscriber in self._subscribers:
            if subscriber.pending:
                frame, subscriber.pending = subscriber.pending, {}
                subscriber.offer((subscriber.frame_event, frame))
