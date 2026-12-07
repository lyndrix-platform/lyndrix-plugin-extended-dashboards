"""The three bus operations the connector runtime needs.

``ModuleContext`` of the core satisfies this protocol as is; the tests and the
conformance helper use ``app.testing.bus.MemoryBus``, which mimics the core's
semantics (same payload object for every subscriber, sync handlers inline,
async handlers as tasks, ``request`` adds a ``request_id`` and waits for the
first reply that echoes it).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

Handler = Callable[[dict[str, Any]], Any]


class BusPort(Protocol):
    def subscribe(self, topic: str) -> Callable[[Handler], Handler]: ...

    def emit(self, topic: str, payload: dict[str, Any] | None = None, *, cluster: bool = False) -> None: ...

    async def request(
        self, topic: str, payload: dict[str, Any] | None = None, *, reply_topic: str, timeout: float = 10.0
    ) -> dict[str, Any] | None: ...
