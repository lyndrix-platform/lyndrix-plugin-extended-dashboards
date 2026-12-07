"""The card packages this instance knows, and the card registry they make.

Pure state, no bus and no timers: ``CardPackBook`` takes announcements, byes and
the passing of time and says what changed. ``CardPackRuntime`` (``runtime.py``)
wires it to the bus and the catalog.

The effective registry is the built-in cards plus the cards of every registered
package, assembled sorted by plugin id and type: the same plugins give the same
catalog on every instance, whatever order they announced in.

A package is ``active`` after its announcement and ``leaving`` between its
``dash:cards_bye`` (or the host noticing the plugin is gone) and the end of the
grace period; leaving packages keep their types. A type that a package once
brought and that is not provided now is remembered (``seen``, this process only)
so that a card of such a type is "package missing" instead of "never existed".
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ...model.card_schema import CardRegistry, CardType
from ...model.ids import TYPE_NAME_RE
from . import limits
from .protocol import Announcement, PackRefused, PluginCheck, parse_announcement, safe_check

Clock = Callable[[], float]


@dataclass
class Pack:
    plugin: str
    version: str
    cards: dict[str, CardType]
    state: str = "active"  # "active" | "leaving"
    leaving_since: float = 0.0
    by_sweep: bool = False  # leaving because the check failed, not because of a bye: may come back
    reconfirmed: bool = False


@dataclass(frozen=True)
class Refusal:
    code: str
    message: str
    types: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.types:
            out["types"] = list(self.types)
        return out


class CardPackBook:
    def __init__(
        self,
        plugin_check: PluginCheck,
        *,
        builtin: CardRegistry | None = None,
        clock: Clock = time.monotonic,
        grace: float = limits.GRACE_SECONDS,
        reconfirm: float = limits.RECONFIRM_SECONDS,
        max_packs: int = limits.MAX_PACKS,
    ) -> None:
        self._check = plugin_check
        self._builtin = builtin or CardRegistry.builtin()
        self._clock = clock
        self.grace = grace
        self.reconfirm = reconfirm
        self._max_packs = max_packs
        self._packs: dict[str, Pack] = {}
        self._problems: dict[str | None, list[Refusal]] = {}  # last refused announcement per plugin
        self._seen: dict[str, str] = {}  # type → plugin that provided it, newest last
        self._registry = self._build()
        self.last_refusal: PackRefused | None = None  # of the latest ``announce`` (None when it was accepted)

    # ── Announcements ────────────────────────────────────────────────────────

    def announce(self, payload: Any) -> bool:
        """Apply one announcement. Total: a refusal is recorded, nothing escapes.
        Returns True when the effective registry changed; ``last_refusal`` says why not."""
        self.last_refusal = None
        try:
            announcement = parse_announcement(payload, self._check)
            self._admit(announcement)
        except PackRefused as refusal:
            self.last_refusal = refusal
            self._refuse(refusal)
            return False
        except Exception:
            self.last_refusal = PackRefused("bad_payload", "the announcement could not be applied")
            self._refuse(self.last_refusal)
            return False
        self._problems.pop(announcement.plugin, None)
        before = self._registry
        pack = self._packs.get(announcement.plugin)
        now = self._clock()
        if pack is None:
            pack = self._packs[announcement.plugin] = Pack(announcement.plugin, announcement.version, {})
        pack.version, pack.cards = announcement.version, dict(announcement.cards)  # atomic: one assignment each
        pack.state, pack.leaving_since, pack.by_sweep, pack.reconfirmed = "active", now, False, False
        for name in sorted(pack.cards):
            self._seen.pop(name, None)
            self._seen[name] = pack.plugin
        self._trim_seen()
        return self._rebuild(before)

    def _trim_seen(self) -> None:
        """Bound the memory: types and distinct plugins; the oldest go first."""
        while (
            len(self._seen) > limits.KEEP_TYPES_IN_MEMORY
            or len(set(self._seen.values())) > limits.KEEP_PLUGINS_IN_MEMORY
        ):
            del self._seen[next(iter(self._seen))]

    def _admit(self, announcement: Announcement) -> None:
        """Raise ``PackRefused`` when the announcement may not be taken (first wins)."""
        plugin = announcement.plugin
        if plugin not in self._packs and len(self._packs) >= self._max_packs:
            raise PackRefused("too_many_packs", f"at most {self._max_packs} card packages at once", plugin=plugin)
        for name in announcement.cards:
            if name in self._builtin.cards:
                raise PackRefused(
                    "type_taken", f"card type '{name}' is a built-in card type", plugin=plugin, types=(name,)
                )
            for other in sorted(self._packs):
                if other != plugin and name in self._packs[other].cards:
                    raise PackRefused(
                        "type_taken",
                        f"card type '{name}' is already provided by '{other}'",
                        plugin=plugin,
                        types=(name,),
                    )

    def _refuse(self, refusal: PackRefused) -> None:
        """Remember the refusal (bounded: a few per plugin, a few plugins that are not registered)."""
        key = refusal.plugin
        if key not in self._problems:
            unregistered = [k for k in self._problems if k not in self._packs]
            if key not in self._packs and len(unregistered) >= limits.MAX_REFUSED_PLUGINS + 1:
                del self._problems[unregistered[0]]  # the oldest
        item = Refusal(
            refusal.code, refusal.message[: limits.MAX_PROBLEM_MESSAGE], refusal.types[: limits.MAX_PROBLEM_TYPES]
        )
        entries = self._problems.setdefault(key, [])
        if item not in entries:
            entries.append(item)
        del entries[: -limits.MAX_PROBLEMS_PER_PACK]

    # ── Leaving and time ─────────────────────────────────────────────────────

    def bye(self, plugin: str) -> bool:
        """``dash:cards_bye``: the types stay for the grace period. True when a package started leaving."""
        pack = self._packs.get(plugin)
        if pack is None or pack.state == "leaving":
            return False
        pack.state, pack.leaving_since, pack.by_sweep, pack.reconfirmed = "leaving", self._clock(), False, False
        return True

    def sweep(self) -> tuple[bool, list[str]]:
        """Look at the passing of time. Returns ``(registry changed, plugins to ask again)``.

        * An active package whose plugin is no longer an active card plugin starts leaving
          (the plugin died without ``bye``); one that is back stops leaving again.
        * A leaving package whose grace period is over is removed - unless its plugin is still
          an active card plugin (a spoofed or stray ``bye``): then it is asked once more and
          gets ``reconfirm`` seconds.
        """
        before = self._registry
        now = self._clock()
        ask: list[str] = []
        for plugin in sorted(self._packs):
            pack = self._packs[plugin]
            alive = safe_check(self._check, plugin) is None
            if pack.state == "active" and not alive:
                pack.state, pack.leaving_since, pack.by_sweep, pack.reconfirmed = "leaving", now, True, False
            elif pack.state == "leaving" and pack.by_sweep and alive:
                pack.state, pack.by_sweep = "active", False
            elif pack.state == "leaving" and now - pack.leaving_since >= self.grace:
                if alive and not pack.reconfirmed:
                    pack.reconfirmed = True
                    pack.leaving_since = now - self.grace + self.reconfirm
                    ask.append(plugin)
                else:
                    del self._packs[plugin]
                    self._problems.pop(plugin, None)
        return self._rebuild(before), ask

    # ── The memory (persisted by the runtime) ────────────────────────────────

    def memory(self) -> dict[str, list[str]]:
        """``{plugin: [types]}`` of every type a package brought and that is not a built-in name:
        what is worth remembering across a restart. Only names, never a schema."""
        out: dict[str, list[str]] = {}
        for name, plugin in sorted(self._seen.items()):
            if name not in self._builtin.cards:
                out.setdefault(plugin, []).append(name)
        return dict(sorted(out.items()))

    def remember(self, stored: Any) -> bool:
        """Take in the memory read from the database. It is only a memory: it never makes a card
        valid or controllable (no schema), a built-in name or a type that a package provides or
        announced in this process is not touched, and anything malformed or over the bounds is
        skipped. Returns True when the effective registry changed."""
        before = self._registry
        packs = stored.get("packs") if isinstance(stored, dict) and stored.get("v") == limits.MEMORY_VERSION else None
        if not isinstance(packs, dict):
            return False
        taken = 0
        older: dict[str, str] = {}
        for plugin in sorted(k for k in packs if isinstance(k, str))[: limits.KEEP_PLUGINS_IN_MEMORY]:
            types = packs[plugin]
            if not (isinstance(plugin, str) and limits.PLUGIN_RE.fullmatch(plugin) and isinstance(types, list)):
                continue
            for name in types[: limits.MAX_CARDS_PER_PACK]:
                if taken >= limits.KEEP_TYPES_IN_MEMORY:
                    break
                if isinstance(name, str) and TYPE_NAME_RE.fullmatch(name) and name not in self._builtin.cards:
                    older[name] = plugin
                    taken += 1
        # What this process has seen is newer than the database: it comes last and wins.
        for name, plugin in list(self._seen.items()):
            older.pop(name, None)
            older[name] = plugin
        self._seen = older
        self._trim_seen()
        return self._rebuild(before)

    def clear(self) -> None:
        self._packs.clear()
        self._problems.clear()
        self._seen.clear()
        self._registry = self._build()

    # ── Reading ──────────────────────────────────────────────────────────────

    @property
    def registry(self) -> CardRegistry:
        return self._registry

    def _build(self) -> CardRegistry:
        cards: dict[str, CardType] = dict(self._builtin.cards)
        for plugin in sorted(self._packs):
            for name in sorted(self._packs[plugin].cards):
                cards[name] = self._packs[plugin].cards[name]
        missing = {name: plugin for name, plugin in sorted(self._seen.items()) if name not in cards}
        return CardRegistry(cards, self._builtin.features, missing)

    def _rebuild(self, before: CardRegistry) -> bool:
        self._registry = self._build()
        return self._registry != before

    def view(self) -> list[dict[str, Any]]:
        """``GET /cards`` ``packs``: registered packages, then plugins whose announcements were refused."""
        out: list[dict[str, Any]] = []
        for plugin in sorted(self._packs):
            pack = self._packs[plugin]
            problems = self._problems.get(plugin, [])
            out.append(
                {
                    "plugin": plugin,
                    "version": pack.version,
                    "types": sorted(pack.cards),
                    "state": pack.state,
                    "problems": [p.as_dict() for p in problems],
                }
            )
        absent = self._absent()
        others = {k for k in self._problems if k not in self._packs} | set(absent)
        for plugin in sorted(others, key=lambda k: (k is None, k or "")):
            out.append(
                {
                    "plugin": plugin,
                    "version": None,
                    "types": absent.get(plugin, []),
                    # remembered from an earlier run or an earlier announcement, but not provided now
                    "state": "missing" if plugin in absent else "refused",
                    "problems": [p.as_dict() for p in self._problems.get(plugin, [])],
                }
            )
        return out

    def _absent(self) -> dict[str | None, list[str]]:
        """Remembered types of plugins that have no registered package now: ``{plugin: [types]}``."""
        out: dict[str | None, list[str]] = {}
        for name, plugin in sorted(self._registry.missing.items()):
            if plugin not in self._packs:
                out.setdefault(plugin, []).append(name)
        return out

    def summary(self) -> dict[str, int]:
        states = [p.state for p in self._packs.values()]
        absent = self._absent()
        return {
            "active": states.count("active"),
            "leaving": states.count("leaving"),
            "missing": len(absent),
            "refused": sum(1 for k in self._problems if k not in self._packs and k not in absent),
            "types": sum(len(p.cards) for p in self._packs.values()),
        }
