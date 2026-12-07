"""The attribute filter: what of an entity state may reach a browser.

Connectors deliver attributes unfiltered (CONTRACTS §2), tokens included. Every
state the host hands to a browser — stream snapshot, stream frame, a query
result shaped like states — passes ``filter_state`` first. It keeps the state
fields of §2 and, of the attributes, only the fixed base set plus what the
caller's grant lists for that entity (``Grant.attributes``). Everything else is
dropped, whatever its name.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ...model.dashboard import FORBIDDEN_ATTRIBUTES

#: CONTRACTS §2: always forwarded (if present), whatever the card asks for.
BASE_ATTRIBUTES = frozenset(
    {"friendly_name", "device_class", "unit_of_measurement", "supported_features", "icon", "entity_picture"}
)
#: Top-level fields of a state (§2) besides the attributes.
STATE_FIELDS = ("s", "lc", "lu", "registry_id")


def _picture_ok(value: Any) -> bool:
    # Home Assistant puts an access token into camera pictures
    # (``/api/camera_proxy/camera.x?token=…``); such a URL never leaves the host.
    return isinstance(value, str) and "token" not in value.lower()


def filter_state(state: Mapping[str, Any] | None, extra: Iterable[str] = ()) -> dict[str, Any] | None:
    """A new state with only the allowed fields and attributes; ``None`` stays
    ``None`` (entity removed). ``extra``: the grant's attributes for this entity."""
    if state is None:
        return None
    allowed = (BASE_ATTRIBUTES | frozenset(extra)) - FORBIDDEN_ATTRIBUTES
    out: dict[str, Any] = {key: state[key] for key in STATE_FIELDS if key in state}
    attributes = state.get("a")
    out["a"] = {}
    if isinstance(attributes, Mapping):
        for name, value in attributes.items():
            if name not in allowed or (name == "entity_picture" and not _picture_ok(value)):
                continue
            out["a"][name] = value
    return out


def filter_states(
    states: Mapping[str, Mapping[str, Any] | None], attributes: Mapping[str, Iterable[str]]
) -> dict[str, dict[str, Any] | None]:
    """``filter_state`` for a map keyed ``"<connector>/<entity_id>"`` (the keys
    of ``Grant.attributes``)."""
    return {key: filter_state(state, attributes.get(key, ())) for key, state in states.items()}


def filter_history(items: Any, extra: Iterable[str] = ()) -> list[dict[str, Any]]:
    """A ``history`` result is a list of past states: each item is cut to the
    state fields and filtered like a live state. Anything that is no object is
    dropped."""
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if isinstance(item, Mapping):
            state = filter_state(item, extra)
            assert state is not None
            if "a" not in item:
                state.pop("a")
            out.append(state)
    return out
