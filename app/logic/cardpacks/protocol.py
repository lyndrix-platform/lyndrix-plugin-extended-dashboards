"""The ``dash:cards*`` messages, validated.

``parse_announcement`` is total: it returns an ``Announcement`` or raises
``PackRefused`` with a stable ``code`` and a short message that never echoes the
payload (a type name appears only after it passed the name rule). Whatever is
wrong, the announcement is refused as a whole.

Topics (CONTRACTS §4, "Anmeldung über den Bus"):

    dash:cards_discover   host → packages   {}
    dash:cards            package → host    {plugin, version, cards: {<type>: {schema, attributes?, ...}}}
    dash:cards_bye        package → host    {plugin}
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from ...model.card_schema import CardRegistry, CardsFileError, CardType
from ...model.ids import TYPE_NAME_RE
from ..connectors.sanitize import ProtocolError, copy_json
from . import limits

DISCOVER = "dash:cards_discover"
CARDS = "dash:cards"
BYE = "dash:cards_bye"

#: What the host plugin must declare in its manifest.
HOST_SUBSCRIBES = (CARDS, BYE)
HOST_EMITS = (DISCOVER,)

#: The refusal codes. Each is tested; ``docs/card-contract.md`` lists them.
REFUSAL_CODES = (
    "bad_payload",
    "bad_plugin",
    "no_module_registry",
    "plugin_not_active",
    "plugin_not_card",
    "too_large",
    "bad_version",
    "bad_cards",
    "too_many_cards",
    "bad_type_name",
    "bad_entry",
    "bad_schema",
    "type_taken",
    "too_many_packs",
)

#: Answers of a plugin check (``None`` = fine) and how they map to a refusal.
PLUGIN_CHECK_REFUSALS = {"no_module_registry", "plugin_not_active", "plugin_not_card"}

#: ``plugin_check(plugin_id)`` → ``None`` when ``plugin_id`` is an active plugin of kind ``card``,
#: else one of ``PLUGIN_CHECK_REFUSALS``. Must not raise (``safe_check`` guards it anyway).
PluginCheck = Callable[[str], str | None]


class PackRefused(ValueError):
    """An announcement is refused. ``plugin`` is set once the id passed its pattern."""

    def __init__(self, code: str, message: str, *, plugin: str | None = None, types: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.plugin = plugin
        self.types = types


@dataclass(frozen=True)
class Announcement:
    plugin: str
    version: str
    cards: dict[str, CardType]  # sorted by type name; ``plugin`` set on every entry


@dataclass(frozen=True)
class Bye:
    plugin: str


def core_plugin_check(plugin: str) -> str | None:
    """The real check: an active plugin of kind ``card`` in the core's module registry
    (API 1.11). A core without ``module_registry`` fails closed."""
    try:
        from core.api import module_registry  # type: ignore[attr-defined]
    except (ImportError, AttributeError):
        return "no_module_registry"
    try:
        manifest = module_registry.get(plugin)
        if manifest is None or not module_registry.is_active(plugin):
            return "plugin_not_active"
        return None if getattr(manifest, "kind", None) == "card" else "plugin_not_card"
    except AttributeError:
        return "no_module_registry"
    except Exception:
        return "plugin_not_active"


def safe_check(check: PluginCheck, plugin: str) -> str | None:
    """``check(plugin)`` that never raises and never says "fine" by accident."""
    try:
        answer = check(plugin)
    except Exception:
        return "plugin_not_active"
    if answer is None:
        return None
    return answer if answer in PLUGIN_CHECK_REFUSALS else "plugin_not_active"


_CHECK_MESSAGES = {
    "no_module_registry": "this core has no module registry; card packages cannot be verified and are refused",
    "plugin_not_active": "the plugin is not an active plugin of the core",
    "plugin_not_card": "the plugin is not of kind 'card'",
}


def clip(text: str, limit: int = limits.MAX_PROBLEM_MESSAGE) -> str:
    """Printable, one line, bounded: for texts that came out of a validator."""
    cleaned = "".join(" " if ord(ch) < 0x20 or ord(ch) == 0x7F else ch for ch in text[: limit * 2])
    return cleaned[:limit].strip()


def _plugin_of(payload: Any) -> str | None:
    try:
        plugin = payload.get("plugin") if isinstance(payload, dict) else None
    except Exception:  # a hostile dict subclass
        return None
    if isinstance(plugin, str) and len(plugin) <= 80 and limits.PLUGIN_RE.fullmatch(plugin):
        return plugin
    return None


def _json_size_over(value: Any, limit: int) -> bool:
    """Is the compact JSON of ``value`` longer than ``limit`` bytes? Streams the
    encoding and stops at the limit; ``value`` is already a bounded plain-JSON copy."""
    total = 0
    for chunk in json.JSONEncoder(separators=(",", ":"), ensure_ascii=False).iterencode(value):
        total += len(chunk.encode("utf-8"))
        if total > limit:
            return True
    return False


def parse_announcement(payload: Any, plugin_check: PluginCheck) -> Announcement:
    """The announcement or ``PackRefused``. Never raises anything else."""
    try:
        return _parse(payload, plugin_check)
    except PackRefused:
        raise
    except RecursionError:
        raise PackRefused("too_large", "the announcement is nested too deeply", plugin=_plugin_of(payload)) from None
    except Exception:  # a hostile object must not get an exception out of a bus handler
        raise PackRefused("bad_payload", "the announcement could not be read", plugin=_plugin_of(payload)) from None


def _parse(payload: Any, plugin_check: PluginCheck) -> Announcement:
    if not isinstance(payload, dict):
        raise PackRefused("bad_payload", "the payload must be an object")
    if "_origin" in payload:
        raise PackRefused("bad_payload", "relayed from another instance; card packages announce locally")
    plugin = _plugin_of(payload)
    if plugin is None:
        raise PackRefused("bad_plugin", "'plugin' must be a plugin id of the form lyndrix.card.<name>")
    refusal = safe_check(plugin_check, plugin)
    if refusal is not None:
        raise PackRefused(refusal, _CHECK_MESSAGES[refusal], plugin=plugin)

    def refuse(code: str, message: str, *types: str) -> PackRefused:
        return PackRefused(code, message, plugin=plugin, types=types)

    try:
        data = copy_json(
            payload, max_depth=limits.MAX_NESTING, max_nodes=limits.MAX_NODES, max_chars=limits.MAX_MESSAGE_BYTES
        )
    except ProtocolError as exc:
        if "too large" in str(exc):
            raise refuse("too_large", f"the announcement exceeds {limits.MAX_MESSAGE_BYTES // 1024} KiB") from None
        raise refuse("bad_payload", "the announcement is not plain JSON or nested too deeply") from None
    if _json_size_over(data, limits.MAX_MESSAGE_BYTES):
        raise refuse("too_large", f"the announcement exceeds {limits.MAX_MESSAGE_BYTES // 1024} KiB")

    unknown = sorted(set(data) - {"plugin", "version", "cards"})
    if unknown or "version" not in data or "cards" not in data:
        raise refuse("bad_payload", "the payload is exactly {plugin, version, cards}")
    version = data["version"]
    if not isinstance(version, str) or not limits.VERSION_RE.fullmatch(version):
        raise refuse("bad_version", "'version' must be a short string such as 1.2.0")
    cards = data["cards"]
    if not isinstance(cards, dict) or not cards:
        raise refuse("bad_cards", f"'cards' must be an object with 1-{limits.MAX_CARDS_PER_PACK} entries")
    if len(cards) > limits.MAX_CARDS_PER_PACK:
        raise refuse("too_many_cards", f"at most {limits.MAX_CARDS_PER_PACK} card types per package")

    for name, entry in cards.items():
        if not TYPE_NAME_RE.fullmatch(name):
            raise refuse(
                "bad_type_name", "a card type name is lower case letters, digits and '-', starting with a letter"
            )
        if not isinstance(entry, dict):
            raise refuse("bad_entry", "a card entry must be an object", name)
        extra = sorted(set(entry) - {"schema", "attributes", "title", "description"})
        if extra or "schema" not in entry:
            raise refuse("bad_entry", "a card entry is exactly {schema, attributes?, title?, description?}", name)

    # The host's own vetting, unchanged: the same code that reads app/cards.json.
    try:
        registry = CardRegistry.from_data({"cards": dict(sorted(cards.items()))})
    except CardsFileError as exc:
        shown = "; ".join(clip(e, 160) for e in exc.errors[: limits.MAX_PROBLEMS_PER_PACK])
        more = f" (+{len(exc.errors) - limits.MAX_PROBLEMS_PER_PACK} more)" if len(exc.errors) > 5 else ""
        raise refuse("bad_schema", f"{shown}{more}") from None
    return Announcement(plugin, version, {n: replace(t, plugin=plugin) for n, t in sorted(registry.cards.items())})


def parse_bye(payload: Any) -> Bye:
    """``Bye`` or ``ProtocolError``."""
    if not isinstance(payload, dict) or "_origin" in payload or set(payload) != {"plugin"}:
        raise ProtocolError("dash:cards_bye: payload must be exactly {plugin}")
    plugin = _plugin_of(payload)
    if plugin is None:
        raise ProtocolError("dash:cards_bye: 'plugin' must be a plugin id of the form lyndrix.card.<name>")
    return Bye(plugin)
