"""Open dashboard streams: the sink the connector runtime writes into, and the
book of all open streams with their limits.

A ``LiveStream`` is one browser connection to one view of one dashboard. It
remembers what it was opened with (grant etag, runtime input, groups, the
catalog entry) so the host can tell later whether that still holds; when it does
not, ``end`` sends ``reload`` and releases the runtime session at once.

Frames use the legacy hub (``stream.StreamHub``) with its 150 ms window and its
overflow rule, but with replace semantics (``StreamHub.replace``): a state is
complete, a later one replaces an earlier one.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..connectors import ConnectorUse, Session
from ..stream import StreamHub, Subscriber
from .attributes import filter_states

FRAME_EVENT = "state"

#: Card type -> plugin-wide event a stream with such a card in its view gets.
FEED_EVENTS = {"timer": "timers", "notices": "notices"}


class StreamLimit(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(eq=False)
class LiveStream:
    """One open stream. Implements the runtime's ``SessionSink``."""

    hub: StreamHub
    user: str
    dashboard_id: str
    view_id: str
    etag: str
    groups: frozenset[str]
    entry_key: tuple[Any, ...]
    uses: Mapping[str, ConnectorUse]
    attributes: Mapping[str, tuple[str, ...]]
    # Plugin-wide events (``timers``, ``notices``) this view has a card for.
    feeds: frozenset[str] = frozenset()
    subscriber: Subscriber = field(init=False)
    session: Session | None = None
    reload_reason: str | None = None
    released: bool = False

    def __post_init__(self) -> None:
        # Joins the hub in ``DashboardHost.attach``, so a stream that is never
        # opened leaves nothing behind.
        self.subscriber = Subscriber(frozenset(), frame_event=FRAME_EVENT)

    # ── SessionSink (called on the loop by the runtime) ──

    def states(self, changes: dict[str, dict[str, Any] | None]) -> None:
        self.hub.replace(self.subscriber, filter_states(changes, self.attributes))

    def status(self, connectors: list[dict[str, Any]]) -> None:
        self.subscriber.offer(("status", {"connectors": connectors}))

    def resync(self) -> None:
        self.subscriber.offer(("resync", None))

    def feed(self, event: str, body: Any) -> bool:
        """Offer a plugin-wide event if this view has the card for it and the
        stream is still open. Nothing goes out after ``release`` or ``end``."""
        if event not in self.feeds or self.released or self.reload_reason is not None:
            return False
        self.subscriber.offer((event, body))
        return True

    # ── Ending ──

    def end(self, reason: str) -> None:
        """Ask the browser to reload and stop the data at once. The generator
        sees ``reload_reason`` at its next step even if the queue overflowed."""
        if self.reload_reason is None:
            self.reload_reason = reason
        self.subscriber.offer(("reload", None))


class StreamBook:
    """All open streams of this instance, with the per-user and total limits."""

    def __init__(self, per_user: int = 10, total: int = 200) -> None:
        self.per_user = per_user
        self.total = total
        self._streams: list[LiveStream] = []

    def __len__(self) -> int:
        return len(self._streams)

    def all(self) -> list[LiveStream]:
        return list(self._streams)

    def check(self, user: str) -> None:
        """Raise ``StreamLimit`` when another stream for ``user`` would exceed a limit."""
        if len(self._streams) >= self.total:
            raise StreamLimit(503, "stream_capacity", "this instance has no room for another live stream")
        if sum(1 for s in self._streams if s.user == user) >= self.per_user:
            raise StreamLimit(429, "too_many_streams", "too many open live streams for this user")

    def add(self, stream: LiveStream) -> None:
        """Check and add in one step (no await in between)."""
        self.check(stream.user)
        self._streams.append(stream)

    def remove(self, stream: LiveStream) -> None:
        if stream in self._streams:
            self._streams.remove(stream)
