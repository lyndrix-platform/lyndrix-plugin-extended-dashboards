"""Who may see and who may switch what on one dashboard.

Pure decisions over a validated ``DashboardModel``: no core import, no I/O, no
state. The caller passes one *checker* — in production ``identity.allows`` —
and gets an immutable ``Grant`` that every dashboard route and the connector
runtime work from. See ``docs/rechte.md`` for the operator's view.

Let ``P(x)`` be ``checker("plugin:<plugin id>:<x>") is True``.

1. Entry ticket: nothing is visible without ``P(api:read)``.
2. A dashboard is visible when ``access.view`` is unset, or ``P(access.view)``,
   or ``P(config:manage)`` (an editor must open what they edit).
3. A view is visible when the dashboard is, and the view's ``access.view`` is
   unset, or ``P(it)``, or ``P(config:manage)``. A dashboard whose views are all
   hidden counts as not visible. Invisible means absent everywhere.
4. Control in a visible view needs ``P(c)`` with ``c`` = the view's
   ``access.control``, else the dashboard's, else ``api:write``.
   ``config:manage`` does not grant control.
5. An entity is controllable when ``entity_rules()`` has a rule for it and the
   caller controls at least one of the rule's views. The rule's restrictions
   (``actions``, ``readonly``, ``confirm``) are merged over the whole dashboard
   and apply as they are, whoever asks.
6. Feature entities are readable by everyone who sees the dashboard and never
   controllable through the entity path. Triggering a feature action (the
   away sequence) needs control on the dashboard level.
7. ``connectors: {x: {account: personal}}`` becomes ``personal_required``.
8. Fail closed: a missing model, an unknown or malformed id, a checker that
   raises or answers anything but ``True`` all mean "no".
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from ...model.dashboard import REGIONS, DashboardModel
from ...model.ids import CONNECTOR_RE, ENTITY_ID_RE

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"

# Local ids of the manifest's own rights (the core qualifies them as
# ``plugin:<plugin id>:<local>``).
READ = "api:read"
WRITE = "api:write"
MANAGE = "config:manage"
_BUILTIN = frozenset({READ, WRITE, MANAGE})

# The core's rule for runtime permission ids (fullmatch only: "$" would accept
# a trailing newline).
LOCAL_ID_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")

Checker = Callable[[str], bool]

NOT_FOUND = 404
FORBIDDEN = 403


class AccessDenied(Exception):
    """A route refuses. ``status`` is 404 when the caller may not even know the
    thing exists, 403 when it is visible but the action is not allowed.
    ``code`` is stable; ``message`` never says which rule or which hidden
    place caused the refusal."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def as_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


_MESSAGES = {
    "dashboard_not_found": "dashboard not found",
    "view_not_found": "view not found",
    "entity_not_found": "entity not found on this dashboard",
    "not_controllable": "this entity cannot be switched from this dashboard",
    "control_forbidden": "you may not switch this entity",
    "readonly": "this entity is read-only on this dashboard",
    "action_not_allowed": "this action is not allowed for this entity",
    "feature_control_forbidden": "you may not trigger this on this dashboard",
}


def _deny(status: int, code: str) -> AccessDenied:
    return AccessDenied(status, code, _MESSAGES[code])


# ── The grant ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ControlGrant:
    """What the caller may do with one controllable entity. ``actions`` is
    ``None`` when the configuration does not narrow the connector's actions."""

    actions: frozenset[str] | None
    readonly: bool
    confirm: bool

    def plain(self) -> dict[str, Any]:
        return {"actions": self.actions, "readonly": self.readonly, "confirm": self.confirm}


@dataclass(frozen=True)
class ConnectorGrant:
    """Input for the connector runtime, per connector: unqualified entity ids
    (``domain.object_id``) the caller may read, the subset they may switch,
    and whether the dashboard demands the caller's own account."""

    entities: frozenset[str]
    control: Mapping[str, ControlGrant]
    personal_required: bool

    def plain(self) -> dict[str, Any]:
        return {
            "entities": self.entities,
            "control": {entity: rule.plain() for entity, rule in sorted(self.control.items())},
            "personal_required": self.personal_required,
        }


_EMPTY_MAP: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True)
class Grant:
    """Everything one caller may see and switch on one dashboard.

    ``visible`` false means: answer 404 and use nothing else of the grant (all
    sets are empty and ``dashboard_id`` is ``None`` then, so an unknown and a
    hidden dashboard look the same). ``view_ids`` and ``control_view_ids`` keep document
    order. ``connectors`` is keyed by connector name; ``attributes`` by
    qualified entity. ``etag`` covers the caller's client document plus the
    ``feature_control`` and ``manage`` flags."""

    dashboard_id: str | None
    visible: bool
    manage: bool
    view_ids: tuple[str, ...]
    control_view_ids: tuple[str, ...]
    feature_control: bool
    connectors: Mapping[str, ConnectorGrant]
    attributes: Mapping[str, tuple[str, ...]]
    # Qualified entities controllable in a view the caller can see (whether or
    # not the caller may switch them): lets a refusal say "forbidden" only
    # where the caller can tell the entity is switchable at all.
    switchable: frozenset[str]
    document_json: str
    etag: str

    @property
    def entities(self) -> frozenset[str]:
        """Qualified ids (``connector/domain.object_id``) the caller may read."""
        return frozenset(f"{name}/{entity}" for name, use in self.connectors.items() for entity in use.entities)

    @property
    def default_view(self) -> str | None:
        return self.view_ids[0] if self.view_ids else None

    def control_for(self, entity: str) -> ControlGrant | None:
        """The caller's control rule for a qualified entity, or ``None``."""
        connector, entity_id = split_entity(entity)
        use = self.connectors.get(connector) if connector else None
        return use.control.get(entity_id) if use is not None and entity_id else None

    def client_document(self) -> dict[str, Any] | None:
        """A fresh copy of what the browser gets; ``None`` when not visible."""
        return json.loads(self.document_json) if self.visible else None

    def connector_input(self) -> dict[str, dict[str, Any]]:
        """``{connector: {entities, control: {entity: {actions, readonly,
        confirm}}, personal_required}}`` as plain data."""
        return {name: use.plain() for name, use in sorted(self.connectors.items())}


def _denied() -> Grant:
    return Grant(
        dashboard_id=None,
        visible=False,
        manage=False,
        view_ids=(),
        control_view_ids=(),
        feature_control=False,
        connectors=_EMPTY_MAP,
        attributes=_EMPTY_MAP,
        switchable=frozenset(),
        document_json="",
        etag="",
    )


# ── Rights ───────────────────────────────────────────────────────────────────


class _Rights:
    """``P(x)`` with one checker call per permission and decision: the answer
    stays consistent within one grant even if the checker would change."""

    def __init__(self, checker: Checker | None, plugin_id: str) -> None:
        self._checker = checker
        self._plugin_id = plugin_id
        self._seen: dict[str, bool] = {}

    def has(self, local: Any) -> bool:
        if not isinstance(local, str) or not (local in _BUILTIN or LOCAL_ID_RE.fullmatch(local)):
            return False
        if local not in self._seen:
            self._seen[local] = self._ask(f"plugin:{self._plugin_id}:{local}")
        return self._seen[local]

    def _ask(self, permission: str) -> bool:
        if not callable(self._checker):
            return False
        try:
            return self._checker(permission) is True
        except Exception:
            return False


@dataclass(frozen=True)
class _Views:
    visible: bool
    manage: bool
    view_ids: tuple[str, ...]
    control_view_ids: tuple[str, ...]
    feature_control: bool


_NO_VIEWS = _Views(False, False, (), (), False)


def _decide_views(model: Any, rights: _Rights) -> _Views:
    """Rules 1–4 and the feature flag of rule 6. Never raises: a malformed
    model opens nothing."""
    try:
        return _views_of(model, rights)
    except Exception:
        return _NO_VIEWS


def _views_of(model: Any, rights: _Rights) -> _Views:
    if not isinstance(model, DashboardModel) or not rights.has(READ):
        return _NO_VIEWS
    ids = [view.id for view in model.views]
    if len(set(ids)) != len(ids):  # the validator forbids it; never guess which one is meant
        return _NO_VIEWS
    manage = rights.has(MANAGE)
    if model.access_view is not None and not (manage or rights.has(model.access_view)):
        return _NO_VIEWS
    views = [v for v in model.views if v.access_view is None or manage or rights.has(v.access_view)]
    if not views:
        return _NO_VIEWS
    dashboard_control = model.access_control if model.access_control is not None else WRITE
    control = [
        v.id for v in views if rights.has(v.access_control if v.access_control is not None else dashboard_control)
    ]
    return _Views(True, manage, tuple(v.id for v in views), tuple(control), rights.has(dashboard_control))


# ── Decisions ────────────────────────────────────────────────────────────────


def split_entity(entity: Any) -> tuple[str | None, str | None]:
    """``"ha/light.kitchen"`` → ``("ha", "light.kitchen")``; ``(None, None)``
    for anything that is not a well-formed qualified reference."""
    if not isinstance(entity, str):
        return None, None
    connector, sep, entity_id = entity.partition("/")
    if not sep or not CONNECTOR_RE.fullmatch(connector) or not ENTITY_ID_RE.fullmatch(entity_id):
        return None, None
    return connector, entity_id


def decide(model: DashboardModel | None, checker: Checker | None, *, plugin_id: str = PLUGIN_ID) -> Grant:
    """The caller's grant for one dashboard. Never raises; a ``None`` model (an
    unknown id) gives the same not-visible grant as a dashboard the caller may
    not see, so routes answer both with the same 404."""
    rights = _Rights(checker, plugin_id)
    try:
        views = _decide_views(model, rights)
        if not views.visible or not isinstance(model, DashboardModel):
            # Same grant for "unknown" and "not yours": nothing to tell them apart.
            return _denied()
        return _build(model, views)
    except Exception:
        # A malformed model must not open anything.
        return _denied()


def _build(model: DashboardModel, views: _Views) -> Grant:
    visible_views = set(views.view_ids)
    control_views = set(views.control_view_ids)
    allowed = model.allowed_entities(views.view_ids)

    entities: dict[str, set[str]] = {}
    for qualified in allowed:
        connector, entity_id = split_entity(qualified)
        if connector and entity_id:
            entities.setdefault(connector, set()).add(entity_id)

    control: dict[str, dict[str, ControlGrant]] = {}
    switchable: set[str] = set()
    for qualified, rule in model.entity_rules().items():
        connector, entity_id = split_entity(qualified)
        if not connector or not entity_id or entity_id not in entities.get(connector, ()):
            continue
        if rule.views & visible_views:
            switchable.add(qualified)
        if rule.views & control_views:
            control.setdefault(connector, {})[entity_id] = ControlGrant(
                actions=None if rule.actions is None else frozenset(rule.actions),
                readonly=rule.readonly,
                confirm=rule.confirm,
            )

    connectors = {
        name: ConnectorGrant(
            entities=frozenset(ids),
            control=MappingProxyType(dict(sorted(control.get(name, {}).items()))),
            personal_required=_personal_required(model, name),
        )
        for name, ids in sorted(entities.items())
    }
    readable = {f"{name}/{entity}" for name, ids in entities.items() for entity in ids}
    attributes = {
        entity: tuple(names) for entity, names in model.entity_attributes(views.view_ids).items() if entity in readable
    }
    document = restrict_document(
        model.client_document(views.view_ids),
        views.control_view_ids,
        feature_control=views.feature_control,
    )
    document_json = _canonical(document)
    return Grant(
        dashboard_id=model.id,
        visible=True,
        manage=views.manage,
        view_ids=views.view_ids,
        control_view_ids=views.control_view_ids,
        feature_control=views.feature_control,
        connectors=MappingProxyType(connectors),
        attributes=MappingProxyType(attributes),
        switchable=frozenset(switchable),
        document_json=document_json,
        etag=grant_etag(document_json, feature_control=views.feature_control, manage=views.manage),
    )


def _personal_required(model: DashboardModel, connector: str) -> bool:
    entry = model.connectors.get(connector)
    return isinstance(entry, Mapping) and entry.get("account") == "personal"


def restrict_document(
    document: dict[str, Any], control_view_ids: Iterable[str], *, feature_control: bool = False
) -> dict[str, Any]:
    """The client document as this caller should see it: every view the caller
    cannot switch in, and each card in it, arrives ``readonly: true``; the
    dashboard itself too when the caller can switch nothing at all (no view and
    no feature action). Returns a new document and only ever turns
    ``readonly`` on, never off."""
    out = copy.deepcopy(document)
    allowed = set(control_view_ids)
    if not allowed and not feature_control:
        out["readonly"] = True
    for view in out.get("views") or []:
        if view.get("id") in allowed:
            continue
        view["readonly"] = True
        for region in REGIONS:
            for card in view.get(region) or []:
                if isinstance(card, dict):
                    card["readonly"] = True
    return out


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def grant_etag(document_json: str, *, feature_control: bool, manage: bool) -> str:
    """ETag of a per-user client document. Two callers with different grants
    get different tags whenever what they receive differs."""
    payload = _canonical({"document": document_json, "feature_control": feature_control, "manage": manage})
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


# ── Lists ────────────────────────────────────────────────────────────────────


def visible_dashboards(
    models: Iterable[DashboardModel | None], checker: Checker | None, *, plugin_id: str = PLUGIN_ID
) -> list[dict[str, Any]]:
    """The dashboards the caller may see, sorted by title (case-insensitive)
    then id: ``{id, title, icon, nav, views: [{id, title, icon?}],
    default_view, can_control, feature_control}``. Only visible views are
    named. When two models share an id, the first one counts."""
    rights = _Rights(checker, plugin_id)
    seen: set[str] = set()
    entries = []
    for model in models:
        if not isinstance(model, DashboardModel) or model.id in seen:
            continue
        seen.add(model.id)
        views = _decide_views(model, rights)
        if not views.visible:
            continue
        listed = []
        for view_id in views.view_ids:
            view = model.view(view_id)
            if view is None:
                continue
            item = {"id": view.id, "title": view.title}
            if view.icon:
                item["icon"] = view.icon
            listed.append(item)
        entries.append(
            {
                "id": model.id,
                "title": model.title,
                "icon": model.icon,
                "nav": model.nav,
                "views": listed,
                "default_view": views.view_ids[0],
                "can_control": bool(views.control_view_ids),
                "feature_control": views.feature_control,
            }
        )
    entries.sort(key=lambda e: (e["title"].casefold(), e["id"]))
    return entries


# ── Route guards ─────────────────────────────────────────────────────────────


def require_visible(grant: Grant | None) -> Grant:
    """404 ``dashboard_not_found`` unless the caller may see the dashboard."""
    if not isinstance(grant, Grant) or not grant.visible:
        raise _deny(NOT_FOUND, "dashboard_not_found")
    return grant


def require_view(grant: Grant | None, view_id: str | None = None) -> str:
    """The view to serve: ``view_id`` when the caller may see it, the first
    visible view when ``view_id`` is ``None``. A hidden and a missing view get
    the same 404 ``view_not_found``."""
    grant = require_visible(grant)
    if view_id is None:
        return grant.view_ids[0]
    if view_id not in grant.view_ids:
        raise _deny(NOT_FOUND, "view_not_found")
    return view_id


def require_entity(grant: Grant | None, entity: str) -> tuple[str, str]:
    """For reading (``/query``): the qualified entity must be readable for the
    caller. Returns ``(connector, entity_id)``. An entity of a hidden view and
    one that is nowhere on the dashboard get the same 404."""
    grant = require_visible(grant)
    connector, entity_id = split_entity(entity)
    use = grant.connectors.get(connector) if connector else None
    if use is None or entity_id not in use.entities:
        raise _deny(NOT_FOUND, "entity_not_found")
    assert connector is not None and entity_id is not None
    return connector, entity_id


def require_control(grant: Grant | None, entity: str, action: str | None = None) -> ControlGrant:
    """For switching (``/action``). 404 when the entity is not readable for the
    caller; 403 ``not_controllable`` when no view the caller sees offers it
    for switching; 403 ``control_forbidden`` when it is offered but the caller
    lacks the control right; 403 ``readonly`` / ``action_not_allowed`` from
    the dashboard-wide rule. Returns the rule (``confirm`` is the caller's
    business)."""
    grant = require_visible(grant)
    connector, entity_id = require_entity(grant, entity)
    rule = grant.connectors[connector].control.get(entity_id)
    if rule is None:
        if f"{connector}/{entity_id}" in grant.switchable:
            raise _deny(FORBIDDEN, "control_forbidden")
        raise _deny(FORBIDDEN, "not_controllable")
    if rule.readonly:
        raise _deny(FORBIDDEN, "readonly")
    if action is not None and rule.actions is not None and action not in rule.actions:
        raise _deny(FORBIDDEN, "action_not_allowed")
    return rule


def require_feature_control(grant: Grant | None) -> None:
    """For feature actions (the away sequence): control on the dashboard level."""
    grant = require_visible(grant)
    if not grant.feature_control:
        raise _deny(FORBIDDEN, "feature_control_forbidden")


ERROR_CODES = frozenset(_MESSAGES)

__all__ = [
    "ERROR_CODES",
    "FORBIDDEN",
    "MANAGE",
    "NOT_FOUND",
    "PLUGIN_ID",
    "READ",
    "WRITE",
    "AccessDenied",
    "Checker",
    "ConnectorGrant",
    "ControlGrant",
    "Grant",
    "decide",
    "grant_etag",
    "require_control",
    "require_entity",
    "require_feature_control",
    "require_view",
    "require_visible",
    "restrict_document",
    "split_entity",
    "visible_dashboards",
]
