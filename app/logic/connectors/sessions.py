"""What a dashboard stream (or a single action request) is allowed to touch.

``AccessScope`` is the immutable question "user U with groups G looks at these
entities of these connectors, and may control these": H2b builds one from the
dashboard document (H3) and the permission check (H4). A ``Session`` is an
``AccessScope`` with an open stream: it has a sink, holds interest (it makes the
host send ``dash:want``) and keeps the account each connector resolved to.

Entity references inside the runtime are ``(connector, entity_id)``; towards
the browser the key is ``"<connector>/<entity_id>"`` (CONTRACTS §2).
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol

from . import limits
from .accounts import Resolution
from .store import AccountKey


def browser_key(connector: str, entity_id: str) -> str:
    return f"{connector}/{entity_id}"


def split_ref(ref: str, default_connector: str | None = None) -> tuple[str, str]:
    """``"ha/light.kitchen"`` → ``("ha", "light.kitchen")``; without a prefix
    the dashboard's default connector applies. Raises ``ValueError``."""
    if "/" in ref:
        connector, entity_id = ref.split("/", 1)
    elif default_connector is not None:
        connector, entity_id = default_connector, ref
    else:
        raise ValueError("entity reference without connector and no default connector")
    if not limits.valid_connector(connector) or not limits.valid_entity_id(entity_id):
        raise ValueError("malformed entity reference")
    return connector, entity_id


@dataclass(frozen=True)
class ControlRule:
    """How one entity may be controlled from a dashboard (shape agreed with H3).

    ``actions=None`` means "whatever the connector declares for the domain";
    a set narrows it. ``readonly`` refuses every call; ``confirm`` requires
    the caller to pass ``confirmed=True``.
    """

    actions: frozenset[str] | None = None
    readonly: bool = False
    confirm: bool = False

    def __post_init__(self) -> None:
        if self.actions is not None:
            object.__setattr__(self, "actions", frozenset(self.actions))


@dataclass(frozen=True)
class ConnectorUse:
    """One connector as a dashboard uses it.

    ``control`` is default-deny: an entity without a rule is display only. H2b
    fills it from the dashboard document (H3 hands per-entity rules) and the
    user's ``control`` right (H4); every key must also be in ``entities``.
    """

    entities: frozenset[str]
    control: Mapping[str, ControlRule] = field(default_factory=dict)
    personal_required: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "entities", frozenset(self.entities))
        object.__setattr__(self, "control", MappingProxyType(dict(self.control)))
        if len(self.entities) > limits.MAX_ENTITIES_PER_SESSION:
            raise ValueError(f"more than {limits.MAX_ENTITIES_PER_SESSION} entities for one connector")
        if any(not limits.valid_entity_id(e) for e in self.entities):
            raise ValueError("malformed entity id in a connector use")
        if not set(self.control) <= self.entities:
            raise ValueError("controlled entities must be a subset of the visible ones")
        if any(not isinstance(rule, ControlRule) for rule in self.control.values()):
            raise ValueError("control rules must be ControlRule instances")


@dataclass(frozen=True)
class AccessScope:
    """``manage`` marks a caller who may edit dashboards. Only such a scope may
    ask a connector for its registries (every area, device and entity of the
    service — far more than one dashboard shows). ``personal`` false means the
    caller is no user (the system API key) and never resolves a personal
    account, whatever ``user`` says."""

    user: str
    groups: frozenset[str]
    uses: Mapping[str, ConnectorUse]
    manage: bool = False
    personal: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.user, str) or not self.user:
            raise ValueError("an access scope needs a user")
        if any(not limits.valid_connector(name) for name in self.uses):
            raise ValueError("malformed connector name in an access scope")


def make_scope(
    user: str,
    groups: Iterable[str],
    uses: Mapping[str, ConnectorUse] | None = None,
    *,
    manage: bool = False,
    personal: bool = True,
) -> AccessScope:
    return AccessScope(
        user=user, groups=frozenset(groups), uses=dict(uses or {}), manage=manage is True, personal=personal is True
    )


class SessionSink(Protocol):
    """Where a session's events go — H2b adapts it to the SSE hub.

    All three are called synchronously on the event loop and must not block.
    State dicts are private copies; the receiver may keep them.
    """

    def states(self, changes: dict[str, dict[str, Any] | None]) -> None:
        """Changed entities, keyed ``"<connector>/<entity_id>"``. A value is the
        complete new state (replace, do not merge attributes); ``None`` means
        the entity is gone."""

    def status(self, connectors: list[dict[str, Any]]) -> None:
        """The full per-connector access/phase list changed (no account ids)."""

    def resync(self) -> None:
        """The account behind at least one connector changed: everything sent
        so far is void. Send a fresh ``snapshot`` (``runtime.snapshot``)."""


_ids = itertools.count(1)


@dataclass(eq=False)
class Session:
    scope: AccessScope
    sink: SessionSink
    id: int = field(default_factory=lambda: next(_ids))
    bindings: dict[str, Resolution] = field(default_factory=dict)
    closed: bool = False

    @property
    def user(self) -> str:
        return self.scope.user

    def key(self, connector: str) -> AccountKey | None:
        resolution = self.bindings.get(connector)
        if resolution is None or not resolution.ok or resolution.account_id is None:
            return None
        return AccountKey(connector, resolution.account_id)

    def keys(self) -> list[AccountKey]:
        return [key for key in (self.key(c) for c in self.scope.uses) if key is not None]
