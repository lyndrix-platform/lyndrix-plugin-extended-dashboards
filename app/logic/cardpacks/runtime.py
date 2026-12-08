"""The host side of the card package contract, wired to the bus and the catalog.

``CardPackRuntime`` listens to ``dash:cards`` and ``dash:cards_bye``, keeps the
``CardPackBook`` and pushes the effective ``CardRegistry`` into the catalog
whenever it changes. It asks the packages to announce (``dash:cards_discover``)
when it starts. Everything runs on the core's event loop; bus handlers are
synchronous and never raise.

Timers (all ``loop.call_later``, cancelled by ``stop``):

* a sweep every few seconds: grace periods end, vanished plugins start leaving;
* activation retries: a plugin announcing from its ``setup()`` is often not
  "active" in the core's registry yet and is refused as ``plugin_not_active``;
  the host then asks again (``dash:cards_discover``) after 1, 3, 8 and 20 s.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable, Coroutine, Sequence
from typing import Any

from ...model.card_schema import CardRegistry
from ..catalog import Catalog
from ..connectors.bus import BusPort
from ..connectors.sanitize import ProtocolError, RateLimitedLog
from . import limits
from .book import CardPackBook, Clock
from .protocol import BYE, CARDS, DISCOVER, PluginCheck, core_plugin_check, parse_bye


def _normal(stored: Any) -> dict[str, list[str]]:
    """The stored value in the shape ``CardPackBook.memory`` returns (to compare against)."""
    packs = stored.get("packs") if isinstance(stored, dict) else None
    if not isinstance(packs, dict):
        return {}
    return {
        p: sorted(t)
        for p, t in sorted(packs.items())
        if isinstance(p, str) and isinstance(t, list) and all(isinstance(x, str) for x in t)
    }


class CardPackRuntime:
    def __init__(
        self,
        bus: BusPort,
        catalog: Catalog,
        *,
        plugin_check: PluginCheck = core_plugin_check,
        log: logging.Logger | None = None,
        clock: Clock = time.monotonic,
        grace: float = limits.GRACE_SECONDS,
        reconfirm: float = limits.RECONFIRM_SECONDS,
        sweep_seconds: float = limits.SWEEP_SECONDS,
        retry_delays: Sequence[float] = limits.ACTIVATION_RETRY_SECONDS,
        memory_load: Callable[[], str | None] | None = None,
        memory_save: Callable[[str], None] | None = None,
        memory_retry: Sequence[float] = limits.MEMORY_RETRY_SECONDS,
        memory_write_retry: float = limits.MEMORY_WRITE_RETRY_SECONDS,
        spawn: Callable[[Coroutine[Any, Any, Any]], Any] | None = None,
    ) -> None:
        self._bus = bus
        self._catalog = catalog
        self._log = log or logging.getLogger("Plugin:ExtendedDashboards:cardpacks")
        self._drops = RateLimitedLog(self._log, limits.LOG_INTERVAL_SECONDS)
        self.book = CardPackBook(plugin_check, builtin=catalog.registry, clock=clock, grace=grace, reconfirm=reconfirm)
        self._builtin = catalog.registry
        self._sweep_seconds = sweep_seconds
        self._retry_delays = tuple(retry_delays)
        self._subscribed = False
        self._running = False
        self._sweep_handle: asyncio.TimerHandle | None = None
        self._retry_handle: asyncio.TimerHandle | None = None
        self._retry_step = 0
        # The memory of which types packages brought (database, shared by all instances). Blocking
        # callables, run in a thread; without them nothing is persisted (tests, the harness).
        self._memory_load = memory_load
        self._memory_save = memory_save
        self._memory_retry = tuple(memory_retry) or (60.0,)
        self._memory_write_retry = memory_write_retry
        self._spawn = spawn
        self._memory_loaded = False
        self._memory_failures = 0
        self._stored: dict[str, list[str]] | None = None  # what the database holds (after a read or write)
        self._memory_handle: asyncio.TimerHandle | None = None
        self._persist_task: Any = None

    # ── Lifecycle ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Subscribe (once) and ask every card package to announce itself."""
        if not self._subscribed:
            self._bus.subscribe(CARDS)(self._on_cards)
            self._bus.subscribe(BYE)(self._on_bye)
            self._subscribed = True
        self._running = True
        self._schedule_sweep()
        self._bus.emit(DISCOVER, {})
        if self._memory_load is not None:
            self._start_task(self.load_memory)  # no-op failure when the database is not ready: retried

    def stop(self) -> None:
        """Forget everything: a reloaded host starts empty and asks again. The catalog goes
        back to the built-in cards (the next start fills it up again)."""
        self._running = False
        for handle in (self._sweep_handle, self._retry_handle, self._memory_handle):
            if handle is not None:
                handle.cancel()
        self._sweep_handle = self._retry_handle = self._memory_handle = None
        if self._persist_task is not None and not self._persist_task.done():
            self._persist_task.cancel()
        self._persist_task = None
        self._retry_step = 0
        self._memory_loaded, self._memory_failures, self._stored = False, 0, None
        self.book.clear()
        if self._catalog.registry != self._builtin:
            self._catalog.set_registry(self._builtin, rebuild=False)

    @property
    def running(self) -> bool:
        return self._running

    # ── Bus handlers ─────────────────────────────────────────────────────────

    def _on_cards(self, payload: Any) -> None:
        if not self._running:
            return
        try:
            changed = self.book.announce(payload)
            refusal = self.book.last_refusal
            if refusal is not None:
                self._drops.warning(
                    f"cards:{refusal.plugin}:{refusal.code}",
                    f"card package {refusal.plugin or '(unknown sender)'} refused: {refusal.code} - {refusal.message}",
                )
                if refusal.code == "plugin_not_active":
                    self._retry_later()
            if changed:
                self._retry_step = 0
                self._push()
            self._persist_later()
        except Exception:
            self._log.exception("card package announcement handling failed")

    def _on_bye(self, payload: Any) -> None:
        if not self._running:
            return
        try:
            bye = parse_bye(payload)
        except ProtocolError as exc:
            self._drops.warning("cards:bye", f"dash:cards_bye dropped: {exc}")
            return
        except Exception:
            return
        try:
            self.book.bye(bye.plugin)
        except Exception:
            self._log.exception("card package bye handling failed")

    # ── Timers ───────────────────────────────────────────────────────────────

    def _push(self) -> None:
        registry: CardRegistry = self.book.registry
        if registry != self._catalog.registry:
            self._catalog.set_registry(registry)

    def _schedule_sweep(self) -> None:
        if not self._running:
            return
        try:
            self._sweep_handle = asyncio.get_running_loop().call_later(self._sweep_seconds, self._sweep)
        except RuntimeError:  # no loop (a test without one): no timers
            self._sweep_handle = None

    def _sweep(self) -> None:
        self._sweep_handle = None
        if not self._running:
            return
        try:
            changed, ask = self.book.sweep()
            if changed:
                self._push()
            if ask:
                self._bus.emit(DISCOVER, {})
        except Exception:
            self._log.exception("card package sweep failed")
        self._schedule_sweep()

    def _retry_later(self) -> None:
        if self._retry_handle is not None or self._retry_step >= len(self._retry_delays):
            return
        delay = self._retry_delays[self._retry_step]
        self._retry_step += 1
        try:
            self._retry_handle = asyncio.get_running_loop().call_later(delay, self._retry)
        except RuntimeError:
            self._retry_handle = None

    def _retry(self) -> None:
        self._retry_handle = None
        if self._running:
            self._bus.emit(DISCOVER, {})

    # ── The memory in the database ───────────────────────────────────────────

    def _start_task(self, coroutine_function: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
        """Run a coroutine as a task; ``None`` (and nothing created) when there is no loop."""
        try:
            if self._spawn is not None:
                return self._spawn(coroutine_function())
            return asyncio.get_running_loop().create_task(coroutine_function())
        except RuntimeError:
            return None

    async def load_memory(self) -> bool:
        """Read the remembered types once and merge them in; a type that is remembered but not
        provided turns ``unknown_type`` into ``card_pack_missing``. Safe to call again (a no-op
        after a success). A failed read (database not ready, any error) is logged and retried in
        the background, never raised: the host then behaves as if nothing were remembered."""
        if self._memory_load is None or self._memory_loaded or not self._running:
            return self._memory_loaded
        try:
            raw = await asyncio.to_thread(self._memory_load)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._memory_failures += 1
            if self._memory_failures == 1:
                self._log.warning(f"card package memory not readable yet - {type(exc).__name__}; will retry")
            self._schedule_memory_retry()
            return False
        if not self._running:
            return False
        try:
            stored = json.loads(raw) if raw else {}
        except ValueError:
            # Readable but not ours: treat as empty; the next write replaces it.
            self._log.warning("card package memory in the database is not valid JSON; ignored")
            stored = {}
        self._memory_loaded = True
        self._stored = _normal(stored)
        try:
            if self.book.remember(stored):
                self._push()
        except Exception:
            self._log.exception("card package memory could not be applied")
        self._persist_later()  # announcements that came before the read may differ from the database
        return True

    def _schedule_memory_retry(self) -> None:
        if self._memory_handle is not None or not self._running:
            return
        delay = self._memory_retry[min(self._memory_failures - 1, len(self._memory_retry) - 1)]
        try:
            self._memory_handle = asyncio.get_running_loop().call_later(delay, self._memory_retry_now)
        except RuntimeError:
            self._memory_handle = None

    def _memory_retry_now(self) -> None:
        self._memory_handle = None
        if self._running and not self._memory_loaded:
            self._start_task(self.load_memory)

    def _persist_later(self) -> None:
        """Write the memory when it differs from what the database holds. Coalesced; never before
        the first successful read (that would overwrite what other instances stored)."""
        if self._memory_save is None or not self._memory_loaded or not self._running:
            return
        if self.book.memory() == self._stored:
            return
        if self._persist_task is None or self._persist_task.done():
            self._persist_task = self._start_task(self._persist)

    async def _persist(self) -> None:
        while self._running:
            snapshot = self.book.memory()
            if snapshot == self._stored:
                return
            text = json.dumps({"v": limits.MEMORY_VERSION, "packs": snapshot}, sort_keys=True, separators=(",", ":"))
            try:
                # Last writer wins: every instance with the same plugins computes the same memory.
                await asyncio.to_thread(self._memory_save, text)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._log.warning(f"card package memory not written - {type(exc).__name__}; will retry")
                try:
                    asyncio.get_running_loop().call_later(self._memory_write_retry, self._persist_later)
                except RuntimeError:
                    pass
                return
            self._stored = snapshot

    # ── Reading ──────────────────────────────────────────────────────────────

    def view(self) -> list[dict[str, Any]]:
        return self.book.view()

    def summary(self) -> dict[str, int]:
        return self.book.summary()
