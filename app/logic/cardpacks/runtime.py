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
import logging
import time
from collections.abc import Sequence
from typing import Any

from ...model.card_schema import CardRegistry
from ..catalog import Catalog
from ..connectors.bus import BusPort
from ..connectors.sanitize import ProtocolError, RateLimitedLog
from . import limits
from .book import CardPackBook, Clock
from .protocol import BYE, CARDS, DISCOVER, PluginCheck, core_plugin_check, parse_bye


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

    def stop(self) -> None:
        """Forget everything: a reloaded host starts empty and asks again. The catalog goes
        back to the built-in cards (the next start fills it up again)."""
        self._running = False
        for handle in (self._sweep_handle, self._retry_handle):
            if handle is not None:
                handle.cancel()
        self._sweep_handle = self._retry_handle = None
        self._retry_step = 0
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

    # ── Reading ──────────────────────────────────────────────────────────────

    def view(self) -> list[dict[str, Any]]:
        return self.book.view()

    def summary(self) -> dict[str, int]:
        return self.book.summary()
