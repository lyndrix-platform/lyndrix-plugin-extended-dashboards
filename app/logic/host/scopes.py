"""From a grant to what the connector runtime may touch.

``Grant.connector_input()`` (access library) is everything a caller may read and
switch on a whole dashboard. Each route narrows it before the runtime sees it:

* a stream: the requested view plus the features (``view_entities``),
* an action or a query: the whole visible dashboard (no narrowing),
* the away sequence: only the configured steps, each with exactly its action
  (``away_plan``) — the browser names neither entity nor action.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ...model.dashboard import DashboardModel
from ..access import Grant, split_entity
from ..connectors import ConnectorUse, ControlRule


class ScopeTooLarge(ValueError):
    """The dashboard names more entities than one session may hold."""


def connector_uses(grant: Grant, only: Iterable[str] | None = None) -> dict[str, ConnectorUse]:
    """The grant as runtime input. ``only`` (qualified ids) keeps just those
    entities; their control rules follow them, nothing else is added. A
    connector left without entities is left out."""
    keep = None if only is None else frozenset(only)
    uses: dict[str, ConnectorUse] = {}
    for name, use in sorted(grant.connectors.items()):
        entities = frozenset(e for e in use.entities if keep is None or f"{name}/{e}" in keep)
        if not entities:
            continue
        control = {
            entity: ControlRule(actions=rule.actions, readonly=rule.readonly, confirm=rule.confirm)
            for entity, rule in use.control.items()
            if entity in entities
        }
        try:
            uses[name] = ConnectorUse(entities=entities, control=control, personal_required=use.personal_required)
        except ValueError as exc:
            raise ScopeTooLarge(str(exc)) from exc
    return uses


def view_entities(model: DashboardModel, grant: Grant, view_id: str) -> frozenset[str]:
    """Qualified entities a stream for ``view_id`` may carry: that view's cards
    plus the features, never more than the grant allows."""
    return model.allowed_entities([view_id]) & grant.entities


@dataclass(frozen=True)
class AwayStep:
    entity: str  # qualified
    action: str
    name: str | None


def away_plan(model: DashboardModel, grant: Grant) -> tuple[list[AwayStep], dict[str, ConnectorUse]]:
    """The configured away steps and a scope that allows exactly them. A step
    whose entity is not readable for the caller (cannot happen for a valid
    model: feature entities are readable by everyone who sees the dashboard) is
    left out of the scope, so the runtime refuses it."""
    feature = model.features.get("away")
    steps = [
        AwayStep(entity=step["entity"], action=step["action"], name=step.get("name"))
        for step in (feature.config.get("steps") or [] if feature is not None else [])
    ]
    actions: dict[str, dict[str, set[str]]] = {}
    for step in steps:
        connector, entity_id = split_entity(step.entity)
        if connector is None or entity_id is None or step.entity not in grant.entities:
            continue
        actions.setdefault(connector, {}).setdefault(entity_id, set()).add(step.action)
    uses: dict[str, ConnectorUse] = {}
    for connector, per_entity in sorted(actions.items()):
        uses[connector] = ConnectorUse(
            entities=frozenset(per_entity),
            control={entity: ControlRule(actions=frozenset(names)) for entity, names in per_entity.items()},
            personal_required=grant.connectors[connector].personal_required,
        )
    return steps, uses
