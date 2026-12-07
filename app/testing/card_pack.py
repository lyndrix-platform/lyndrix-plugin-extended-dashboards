"""Test helpers for card package authors (``docs/card-contract.md``).

Import them from a checkout of the host next to your package::

    from app.testing.card_pack import CardPackHarness, check_cards_file

``check_cards_file(path)`` applies the host's own vetting to your ``app/cards.json``
and returns the problems (an empty list = the host would take it).

``CardPackHarness`` is a real host-side card registry on a ``MemoryBus``. Feed it an
announcement (or let your own ``entrypoint`` answer ``dash:cards_discover`` on
``harness.bus``) and read what the host made of it. Nothing here needs a core, a
database or a running event loop.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..logic.cardpacks import CARDS, PackRefused, parse_announcement
from ..logic.cardpacks.protocol import BYE, DISCOVER
from ..logic.cardpacks.runtime import CardPackRuntime
from ..logic.catalog import Catalog
from ..model.card_schema import CardRegistry, CardsFileError
from ..model.dashboard import validate_dashboard_text
from ..model.issues import ValidationResult
from .bus import MemoryBus

PLACEHOLDER_PLUGIN = "lyndrix.card.example"


def check_cards_file(path: str | Path) -> list[str]:
    """The problems of a package's ``cards.json`` as the host sees them; ``[]`` when it would be accepted.

    The file is ``{"cards": {<type>: {schema, attributes?, title?, description?}}}`` and nothing else
    (a package brings cards, no features). Every schema goes through the same ``vet_schema`` as the
    host's own cards; the limits of the protocol (1-50 types, 256 KiB) apply, and a type name the
    host's built-in cards already use is a problem. (Clashes with *other packages* depend on what is
    installed and are only known at run time.)"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{path}: cannot be read as JSON ({type(exc).__name__})"]
    if not isinstance(data, dict) or set(data) != {"cards"}:
        return ["a package's cards file is an object with exactly one key, 'cards'"]
    try:
        parse_announcement({"plugin": PLACEHOLDER_PLUGIN, "version": "0.0.0", "cards": data["cards"]}, lambda _p: None)
    except PackRefused as refusal:
        if refusal.code == "bad_schema":  # the announcement carries the first few only; here is every one
            try:
                CardRegistry.from_data({"cards": data["cards"]})
            except CardsFileError as exc:
                return list(exc.errors)
        return [f"{refusal.code}: {refusal.message}"]
    builtin = CardRegistry.builtin().cards
    return [
        f"type_taken: card type '{name}' is a built-in card type" for name in sorted(data["cards"]) if name in builtin
    ]


class CardPackHarness:
    """A host-side card registry with a ``MemoryBus``.

    ``plugins`` maps plugin ids to their kind and counts as the core's module registry (all active);
    a plugin that announces itself without being listed is added as kind ``card`` unless
    ``auto_register=False``.
    """

    def __init__(self, plugins: Mapping[str, str] | None = None, *, auto_register: bool = True) -> None:
        self.plugins: dict[str, str] = dict(plugins or {})
        self.auto_register = auto_register
        self.bus = MemoryBus()
        self.catalog = Catalog(CardRegistry.builtin(), loader=lambda: {"version": 0, "documents": []})
        self.runtime = CardPackRuntime(
            self.bus.context("host"), self.catalog, plugin_check=self._check, sweep_seconds=3600.0
        )

    def _check(self, plugin: str) -> str | None:
        kind = self.plugins.get(plugin)
        if kind is None:
            return "plugin_not_active"
        return None if kind == "card" else "plugin_not_card"

    # ── Driving ──

    def start(self) -> None:
        """The host starts: it subscribes and emits ``dash:cards_discover``."""
        self.runtime.start()

    def announce(self, plugin: str, cards: Mapping[str, Any], *, version: str = "0.0.0") -> dict[str, Any] | None:
        """Send one ``dash:cards`` message and return the host's view of that plugin
        (``{plugin, version, types, state, problems}``), ``None`` if the host knows nothing about it."""
        if not self.runtime.running:
            self.start()
        if self.auto_register:
            self.plugins.setdefault(plugin, "card")
        self.bus.emit(CARDS, {"plugin": plugin, "version": version, "cards": dict(cards)})
        return self.pack(plugin)

    def announce_file(self, plugin: str, path: str | Path, *, version: str = "0.0.0") -> dict[str, Any] | None:
        """``announce`` with the content of a ``cards.json`` (what a package's entrypoint sends)."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return self.announce(plugin, data["cards"], version=version)

    def bye(self, plugin: str) -> None:
        self.bus.emit(BYE, {"plugin": plugin})

    # ── Reading ──

    def pack(self, plugin: str) -> dict[str, Any] | None:
        return next((p for p in self.runtime.view() if p["plugin"] == plugin), None)

    @property
    def packs(self) -> list[dict[str, Any]]:
        return self.runtime.view()

    @property
    def registry(self) -> CardRegistry:
        """The effective registry: built-in cards plus the registered packages' cards."""
        return self.catalog.registry

    def cards(self) -> dict[str, dict[str, Any]]:
        """Every card type the host would list in ``GET /cards``: ``{type: {plugin, control}}``."""
        return {n: {"plugin": c.plugin, "control": c.control} for n, c in sorted(self.registry.cards.items())}

    @property
    def discovered(self) -> int:
        """How many times the host asked for announcements."""
        return len(self.bus.topics(DISCOVER))

    def validate_dashboard(self, text: str) -> ValidationResult:
        """Validate a dashboard document against the effective registry (does a dashboard using your card work?)."""
        return validate_dashboard_text(text, self.registry)
