"""The window check before the away sequence (CONTRACTS §8, "Fensterprüfung").

``features.safety.openings`` names window and door contacts. Before the host
runs ``features.away.steps`` it asks the connectors for their state with the
host-internal ``states`` query — one per connector (and so per account: one
scope resolves one account per connector), all at once — and classifies:

* ``on`` → ``open``, ``off`` → ``closed``,
* anything else → ``unknown``: another state (``unavailable``, ``unknown``), an
  entity missing from the reply, a connector without the capability ``state``,
  no account for the caller, a refused or failed query, a timeout.

Fail closed: whatever the check cannot establish is ``unknown`` and forces the
confirmation; a failed check never blocks leaving and never runs anything by
itself. Reading the contacts is the right to view the dashboard (feature
entities are readable by everyone who sees it); running the steps stays the
feature control right, checked by the route before this module is called.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ...model.dashboard import DashboardModel
from ..access import Grant, split_entity
from ..connectors import AccessScope, ConnectorError, ConnectorRuntime, ConnectorUse
from ..connectors.limits import MAX_STATES_PER_QUERY

log = logging.getLogger("Plugin:ExtendedDashboards:Host")

OPEN = "open"
CLOSED = "closed"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Opening:
    entity: str  # qualified, ``<connector>/<entity_id>``
    name: str | None


def openings_to_check(model: DashboardModel) -> list[Opening]:
    """The contacts to check before the away sequence, in configured order and
    each once; empty when ``features.away.check_openings`` is ``false`` or no
    openings are configured."""
    away = model.features.get("away")
    safety = model.features.get("safety")
    if away is None or safety is None or away.config.get("check_openings") is False:
        return []
    found: list[Opening] = []
    seen: set[str] = set()
    for item in safety.config.get("openings") or []:
        entity = item.get("entity") if isinstance(item, dict) else None
        if not isinstance(entity, str) or entity in seen:
            continue
        seen.add(entity)
        name = item.get("name")
        found.append(Opening(entity=entity, name=name if isinstance(name, str) and name else None))
    return found


def openings_uses(grant: Grant, openings: list[Opening]) -> dict[str, ConnectorUse]:
    """A display-only scope for exactly the contacts the caller may read. A
    contact outside the grant (cannot happen for a valid model: feature
    entities are readable by everyone who sees the dashboard) is left out, so
    the gate refuses it and it ends up ``unknown``."""
    per_connector: dict[str, set[str]] = {}
    for opening in openings:
        connector, entity_id = split_entity(opening.entity)
        if connector is None or entity_id is None or opening.entity not in grant.entities:
            continue
        per_connector.setdefault(connector, set()).add(entity_id)
    return {
        connector: ConnectorUse(
            entities=frozenset(ids), personal_required=grant.connectors[connector].personal_required
        )
        for connector, ids in sorted(per_connector.items())
    }


def classify(state: Mapping[str, Any] | None) -> str:
    value = None if state is None else state.get("s")
    if value == "on":
        return OPEN
    if value == "off":
        return CLOSED
    return UNKNOWN


async def check_openings(
    runtime: ConnectorRuntime, scope: AccessScope, openings: list[Opening]
) -> list[dict[str, Any]]:
    """``[{entity, name?, state: open|unknown}]`` in configured order; closed
    contacts are left out. Never raises: whatever goes wrong counts as unknown."""
    batches: list[tuple[str, list[str]]] = []
    grouped: dict[str, list[str]] = {}
    for opening in openings:
        connector, entity_id = split_entity(opening.entity)
        if connector is not None and entity_id is not None:
            grouped.setdefault(connector, []).append(entity_id)
    for connector, ids in grouped.items():
        for start in range(0, len(ids), MAX_STATES_PER_QUERY):
            batches.append((connector, ids[start : start + MAX_STATES_PER_QUERY]))

    async def ask(connector: str, ids: list[str]) -> dict[str, Any]:
        try:
            states = await runtime.states(scope, connector, ids)
        except ConnectorError as exc:
            log.info(f"Extended Dashboards: window check on '{connector}' failed ({exc.code}) - counted as unknown")
            return {}
        except Exception as exc:  # a defect here must force the confirmation, not block leaving
            log.warning(f"Extended Dashboards: window check on '{connector}' broke ({type(exc).__name__})")
            return {}
        return {f"{connector}/{entity_id}": state for entity_id, state in states.items()}

    known: dict[str, Any] = {}
    for found in await asyncio.gather(*(ask(connector, ids) for connector, ids in batches)):
        known.update(found)
    report: list[dict[str, Any]] = []
    for opening in openings:
        state = classify(known.get(opening.entity))
        if state == CLOSED:
            continue
        item: dict[str, Any] = {"entity": opening.entity}
        if opening.name:
            item["name"] = opening.name
        item["state"] = state
        report.append(item)
    return report
