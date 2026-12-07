"""Entity states, kept strictly apart per ``(connector, account)``.

There is deliberately no method that reads across accounts: every read and
write names exactly one ``AccountKey``. A store only holds entities this
instance currently wants for that account (``retain``), so it is bounded by the
want set and forgets what nobody looks at.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, order=True)
class AccountKey:
    connector: str
    account: str


def copy_state(state: Mapping[str, Any]) -> dict[str, Any]:
    """A deep copy of a validated state, so no two consumers share a dict."""
    return _copy(state)


def _copy(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy(item) for item in value]
    return value


class AccountStates:
    """The states of one ``(connector, account)``."""

    def __init__(self) -> None:
        self._states: dict[str, dict[str, Any]] = {}

    def __len__(self) -> int:
        return len(self._states)

    def snapshot(self, entity_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        return {e: copy_state(self._states[e]) for e in entity_ids if e in self._states}

    def apply(
        self, full: bool, changes: Mapping[str, dict[str, Any] | None], wanted: frozenset[str]
    ) -> dict[str, dict[str, Any] | None]:
        """Apply one validated ``dash:state`` batch. States for entities not in
        ``wanted`` are ignored. ``full`` replaces everything: wanted entities
        missing from the batch count as removed. Returns what changed
        (``None`` = removed); unchanged states are not reported."""
        changed: dict[str, dict[str, Any] | None] = {}
        for entity_id, state in changes.items():
            if entity_id not in wanted:
                continue
            if state is None:
                if self._states.pop(entity_id, None) is not None:
                    changed[entity_id] = None
            elif self._states.get(entity_id) != state:
                self._states[entity_id] = state
                changed[entity_id] = state
        if full:
            for entity_id in [e for e in self._states if e not in changes or e not in wanted]:
                del self._states[entity_id]
                changed[entity_id] = None
        return changed

    def retain(self, wanted: frozenset[str]) -> None:
        """Forget everything no longer wanted (no change events: the sessions
        that looked at it are gone or no longer list it)."""
        for entity_id in [e for e in self._states if e not in wanted]:
            del self._states[entity_id]


class StateStores:
    """All account stores of this instance."""

    def __init__(self) -> None:
        self._stores: dict[AccountKey, AccountStates] = {}

    def __contains__(self, key: object) -> bool:
        return key in self._stores

    def get(self, key: AccountKey) -> AccountStates:
        store = self._stores.get(key)
        if store is None:
            store = self._stores[key] = AccountStates()
        return store

    def drop(self, key: AccountKey) -> None:
        self._stores.pop(key, None)

    def drop_connector(self, connector: str) -> None:
        for key in [k for k in self._stores if k.connector == connector]:
            del self._stores[key]

    def keys(self) -> list[AccountKey]:
        return sorted(self._stores)
