"""The dashboard document: YAML text → validated model → what the browser gets.

One file describes one dashboard (see ``docs/dashboard-format.md``):

    id, title, icon, nav, access, defaults, connectors, layout, readonly,
    confirm, features, views[ id, title, icon, access, readonly, confirm,
                              header[], cards[], side[] ]

``validate_dashboard_text`` reads the text with positions and returns a
``ValidationResult`` — every mistake as data, never an exception. The model it
carries is what later packages build on: the cards with their region, the
entities each view and the whole dashboard may use, the connectors, card types
and permissions involved, and the JSON document a browser receives.

Card types and features come from a ``CardRegistry`` that the caller passes in;
there is no global registry.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .card_schema import (
    CardRegistry,
    CardType,
    EntityUse,
    apply_defaults,
    collect_entity_refs,
    collect_entity_uses,
    qualify_entities,
    strip_server_only,
    validate_against_schema,
)
from .ids import CONNECTOR_RE, PERMISSION_ID_RE, SLUG_RE
from .issues import Issue, Issues, Path, Positions, ValidationResult, format_path
from .yaml_source import DEFAULT_MAX_BYTES, parse_yaml

REGIONS = ("header", "cards", "side")
MAX_VIEWS = 20
MAX_CARDS_PER_REGION = 100
MAX_CARDS = 500

STAGE_DEFAULT = (1280, 800)
GRID_COLUMNS = 12

# Attributes an author may never ask a card to forward to the browser: they
# carry credentials or tokenised URLs.
FORBIDDEN_ATTRIBUTES = frozenset(
    {"access_token", "token", "stream_source", "frontend_stream_type", "entity_picture_local"}
)

_ACCESS_SCHEMA = {
    "type": "object",
    "properties": {
        "view": {"type": "string", "pattern": PERMISSION_ID_RE.pattern},
        "control": {"type": "string", "pattern": PERMISSION_ID_RE.pattern},
    },
    "additionalProperties": False,
}
_REGION_SCHEMA = {"type": "array", "maxItems": MAX_CARDS_PER_REGION, "items": {"type": "object"}}
_CONNECTOR_SCHEMA = {
    "type": "object",
    "properties": {"account": {"type": "string", "enum": ["personal"]}},
    "required": ["account"],
    "additionalProperties": False,
}
_DOCUMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": SLUG_RE.pattern},
        "title": {"type": "string", "minLength": 1, "maxLength": 80},
        "icon": {"type": "string", "maxLength": 48},
        "access": _ACCESS_SCHEMA,
        "defaults": {
            "type": "object",
            "properties": {"connector": {"type": "string", "pattern": CONNECTOR_RE.pattern}},
            "additionalProperties": False,
        },
        # Keys are connector names and the values are checked one by one.
        "connectors": {"type": "object"},
        "layout": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["grid", "stage"]},
                "width": {"type": "integer", "minimum": 320, "maximum": 7680},
                "height": {"type": "integer", "minimum": 200, "maximum": 4320},
            },
            "additionalProperties": False,
        },
        "nav": {"type": "boolean"},
        "readonly": {"type": "boolean"},
        "confirm": {"type": "boolean"},
        # Each feature is validated with its own schema.
        "features": {"type": "object"},
        "views": {"type": "array", "maxItems": MAX_VIEWS, "items": {"$ref": "#/$defs/view"}},
    },
    "required": ["id", "title", "views"],
    "additionalProperties": False,
    "$defs": {
        "view": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "pattern": SLUG_RE.pattern},
                "title": {"type": "string", "minLength": 1, "maxLength": 80},
                "icon": {"type": "string", "maxLength": 48},
                "access": _ACCESS_SCHEMA,
                "readonly": {"type": "boolean"},
                "confirm": {"type": "boolean"},
                "header": _REGION_SCHEMA,
                "cards": _REGION_SCHEMA,
                "side": _REGION_SCHEMA,
            },
            "required": ["id", "title"],
            "additionalProperties": False,
        }
    },
}


# ── The model ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CardModel:
    type: str
    id: str
    view: str
    region: str
    # Where the card sits in the document, e.g. ``views[0].cards[3]``.
    path: str
    # Validated: schema defaults applied, entity references qualified
    # (``connector/domain.object_id``), ``id`` filled in.
    config: dict[str, Any]
    # The qualified entities the card needs, without repeats, in document order.
    entities: tuple[str, ...]
    # Effective values: the strictest of dashboard, view and card.
    readonly: bool
    confirm: bool
    # Not on the default screen; shown only where a tablet's own order lists it.
    hidden: bool
    # Every entity reference with what the schema allows to do with it.
    uses: tuple[EntityUse, ...]
    # ``config`` without the ``x-server-only`` fields: what the browser gets.
    client_config: dict[str, Any]
    # The card type's extra attributes (cards.json), for ``entity_attributes``.
    type_attributes: tuple[str, ...]


@dataclass(frozen=True)
class ViewModel:
    id: str
    title: str
    icon: str | None
    access_view: str | None
    access_control: str | None
    readonly: bool
    confirm: bool
    # Every card of the view: header, then cards, then side, each in file order.
    cards: tuple[CardModel, ...]

    def region(self, name: str) -> tuple[CardModel, ...]:
        return tuple(card for card in self.cards if card.region == name)


@dataclass(frozen=True)
class FeatureModel:
    name: str
    path: str
    config: dict[str, Any]
    entities: tuple[str, ...]
    # Always display only: a feature's entities are never switched by the browser.
    uses: tuple[EntityUse, ...]
    client_config: dict[str, Any]


@dataclass(frozen=True)
class EntityRule:
    """What the dashboard's configuration allows to be done with one entity.

    ``actions``: the intersection over all controllable occurrences; ``None``
    means nothing narrows it, so whatever the connector declares for the
    entity's domain. ``readonly`` / ``confirm``: true if any controllable
    occurrence sits in a card that is effectively readonly / confirm.
    ``views``: the views with a controllable occurrence (the user needs the
    control right on at least one). ``cards``: those occurrences as
    ``"<view id>/<card id>"``. Display-only occurrences restrict nothing."""

    entity: str
    actions: frozenset[str] | None
    readonly: bool
    confirm: bool
    views: frozenset[str]
    cards: tuple[str, ...]


@dataclass(frozen=True)
class PermissionRef:
    """A local permission id used by the document and where it is written."""

    permission: str
    path: str
    line: int | None
    column: int | None


@dataclass(frozen=True)
class DashboardModel:
    id: str
    title: str
    icon: str
    nav: bool
    access_view: str | None
    access_control: str | None
    default_connector: str | None
    connectors: dict[str, dict[str, Any]]
    layout: dict[str, Any]
    readonly: bool
    confirm: bool
    features: dict[str, FeatureModel]
    views: tuple[ViewModel, ...]
    permission_refs: tuple[PermissionRef, ...]

    # ── Lookups ──

    @property
    def cards(self) -> tuple[CardModel, ...]:
        return tuple(card for view in self.views for card in view.cards)

    def view(self, view_id: str) -> ViewModel | None:
        return next((v for v in self.views if v.id == view_id), None)

    def feature_entities(self) -> frozenset[str]:
        return frozenset(e for feature in self.features.values() for e in feature.entities)

    def allowed_entities(self, view_ids: Iterable[str] | None = None) -> frozenset[str]:
        """Qualified entities the dashboard may read and switch: what its
        features need plus what the cards of ``view_ids`` need (all views when
        ``None``). A user who may not see a view gets the set without it."""
        wanted = None if view_ids is None else set(view_ids)
        found = set(self.feature_entities())
        for view in self.views:
            if wanted is None or view.id in wanted:
                for card in view.cards:
                    found.update(card.entities)
        return frozenset(found)

    def entity_rules(self) -> dict[str, EntityRule]:
        """A rule for every entity that is controllable somewhere in the
        dashboard, by qualified id. An entity that is only ever displayed has no
        rule and can never be switched through this dashboard. The restrictions
        merge across the whole dashboard, whoever asks."""
        grouped: dict[str, list[tuple[CardModel, EntityUse]]] = {}
        for card in self.cards:
            for use in card.uses:
                if use.control:
                    grouped.setdefault(use.entity, []).append((card, use))
        rules: dict[str, EntityRule] = {}
        for entity in sorted(grouped):
            occurrences = grouped[entity]
            actions: frozenset[str] | None = None
            for _card, use in occurrences:
                if use.actions is not None:
                    actions = use.actions if actions is None else actions & use.actions
            rules[entity] = EntityRule(
                entity=entity,
                actions=actions,
                readonly=any(card.readonly for card, _ in occurrences),
                confirm=any(card.confirm for card, _ in occurrences),
                views=frozenset(card.view for card, _ in occurrences),
                cards=tuple(dict.fromkeys(f"{card.view}/{card.id}" for card, _ in occurrences)),
            )
        return rules

    def entity_attributes(
        self, view_ids: Iterable[str] | None = None, *, include_card_attributes: bool = True
    ) -> dict[str, tuple[str, ...]]:
        """Per entity the attributes the browser may get beyond the fixed base
        set: the ``attributes`` of the card types that reference it
        (``include_card_attributes``) plus the sibling ``attributes`` lists of the
        references, without the forbidden ones. Limited to ``view_ids`` plus the
        features, like ``allowed_entities``."""
        wanted = None if view_ids is None else set(view_ids)
        found: dict[str, set[str]] = {}
        for feature in self.features.values():
            for use in feature.uses:
                found.setdefault(use.entity, set()).update(use.attributes)
        for view in self.views:
            if wanted is not None and view.id not in wanted:
                continue
            for card in view.cards:
                for use in card.uses:
                    found.setdefault(use.entity, set()).update(use.attributes)
                if include_card_attributes:
                    for entity in card.entities:
                        found.setdefault(entity, set()).update(card.type_attributes)
        return {
            entity: tuple(sorted(names - FORBIDDEN_ATTRIBUTES))
            for entity, names in sorted(found.items())
            if names - FORBIDDEN_ATTRIBUTES
        }

    @property
    def connectors_used(self) -> frozenset[str]:
        """Connectors named by an entity reference or declared under ``connectors``."""
        used = {entity.split("/", 1)[0] for entity in self.allowed_entities()}
        return frozenset(used | set(self.connectors))

    @property
    def card_types_used(self) -> frozenset[str]:
        """Card types on the dashboard — the browser loads only these bundles."""
        return frozenset(card.type for card in self.cards)

    @property
    def permissions_referenced(self) -> frozenset[str]:
        return frozenset(ref.permission for ref in self.permission_refs)

    # ── What the browser gets ──

    def client_document(self, view_ids: Iterable[str] | None = None) -> dict[str, Any]:
        """The dashboard for a browser: defaults applied, ids filled in, entity
        references qualified, ``readonly`` / ``confirm`` resolved per card, and
        without what only the host may know (``SERVER_ONLY_FIELDS``, access
        rules). Pass ``view_ids`` to leave out views the user may not see."""
        wanted = None if view_ids is None else set(view_ids)
        layout = dict(self.layout)
        if layout["type"] == "stage":
            layout.setdefault("width", STAGE_DEFAULT[0])
            layout.setdefault("height", STAGE_DEFAULT[1])
        document: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "icon": self.icon,
            "nav": self.nav,
            "layout": layout,
            "readonly": self.readonly,
            "confirm": self.confirm,
            "defaults": {"connector": self.default_connector} if self.default_connector else {},
            "connectors": copy.deepcopy(self.connectors),
            "features": {name: copy.deepcopy(f.client_config) for name, f in self.features.items()},
            "views": [],
        }
        for view in self.views:
            if wanted is not None and view.id not in wanted:
                continue
            entry: dict[str, Any] = {
                "id": view.id,
                "title": view.title,
                "readonly": view.readonly,
                "confirm": view.confirm,
            }
            if view.icon:
                entry["icon"] = view.icon
            for name in REGIONS:
                entry[name] = [_client_card(card) for card in view.region(name)]
            document["views"].append(entry)
        return document

    def client_etag(self, view_ids: Iterable[str] | None = None) -> str:
        canonical = json.dumps(
            self.client_document(view_ids), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _client_card(card: CardModel) -> dict[str, Any]:
    config = copy.deepcopy(card.client_config)
    config["readonly"] = card.readonly
    config["confirm"] = card.confirm
    return config


# ── Validation ───────────────────────────────────────────────────────────────


def validate_dashboard_text(
    text: str, registry: CardRegistry | None = None, *, max_bytes: int = DEFAULT_MAX_BYTES
) -> ValidationResult[DashboardModel]:
    """Parse and validate a dashboard document. Syntax problems, duplicate keys
    and validation problems come back together, each with path, line, column."""
    parsed = parse_yaml(text, max_bytes=max_bytes)
    if not parsed.readable:
        return ValidationResult(errors=list(parsed.errors))
    result = validate_dashboard_data(parsed.data, registry, parsed.positions)
    if parsed.errors:
        return ValidationResult(errors=[*parsed.errors, *result.errors], model=None, warnings=result.warnings)
    return result


def validate_dashboard_data(
    data: Any, registry: CardRegistry | None = None, positions: Positions | None = None
) -> ValidationResult[DashboardModel]:
    """Validate an already parsed document. Without ``positions`` the issues
    carry no line and column."""
    validator = _Validator(registry or CardRegistry.builtin(), Issues(positions))
    model = validator.run(data)
    errors = validator.issues.result()
    return ValidationResult(errors=errors, model=None if errors else model, warnings=validator.notes.result())


@dataclass
class _Draft:
    """A card that passed its own checks, before ids are settled."""

    card_type: CardType
    path: Path
    region: str
    index: int
    raw_id: str | None
    config: dict[str, Any]
    entities: tuple[str, ...]
    uses: tuple[EntityUse, ...]
    client_config: dict[str, Any]
    readonly: bool
    confirm: bool
    hidden: bool


class _Validator:
    def __init__(self, registry: CardRegistry, issues: Issues) -> None:
        self.registry = registry
        self.issues = issues
        self.notes = Issues(issues.positions)  # warnings: the document stays valid
        self.default_connector: str | None = None
        self.permission_refs: list[PermissionRef] = []

    def err(self, path: Path, message: str, code: str, *, key: bool = False) -> None:
        self.issues.add(path, message, code, key=key)

    # ── Document level ──

    def run(self, data: Any) -> DashboardModel | None:
        if not isinstance(data, dict):
            self.err((), "a dashboard must be a YAML mapping with at least id, title and views", "type")
            return None
        validate_against_schema(_DOCUMENT_SCHEMA, data, self.issues)
        connector = (data.get("defaults") or {}).get("connector") if isinstance(data.get("defaults"), dict) else None
        if isinstance(connector, str) and CONNECTOR_RE.fullmatch(connector):
            self.default_connector = connector
        connectors = self._connectors(data.get("connectors"))
        layout = self._layout(data.get("layout"))
        self._permissions(data.get("access"), ("access",))
        features = self._features(data.get("features"))

        flags = (_flag(data, "readonly"), _flag(data, "confirm"))
        views, drafts_by_view = self._views(data.get("views"), flags)
        restricted = {view.id for view in views if view.access_view is not None}
        self._cross_checks(features, drafts_by_view, restricted)

        if self.issues or not isinstance(data.get("id"), str) or not isinstance(data.get("title"), str):
            return None
        access = data.get("access") or {}
        return DashboardModel(
            id=data["id"],
            title=data["title"],
            icon=data.get("icon") or "dashboard",
            nav=data.get("nav", True),
            access_view=access.get("view"),
            access_control=access.get("control"),
            default_connector=self.default_connector,
            connectors=connectors,
            layout=layout,
            readonly=flags[0],
            confirm=flags[1],
            features=features,
            views=tuple(views),
            permission_refs=tuple(self.permission_refs),
        )

    def _connectors(self, value: Any) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not isinstance(value, dict):
            return out
        for name, entry in value.items():
            path = ("connectors", name)
            if not CONNECTOR_RE.fullmatch(name):
                self.err(
                    path,
                    f"'{name}' is not a connector name (lower case letters, digits, '-', '_')",
                    "pattern",
                    key=True,
                )
                continue
            before = len(self.issues)
            validate_against_schema(_CONNECTOR_SCHEMA, entry, self.issues, path)
            if len(self.issues) == before:
                out[name] = dict(entry)
        return out

    def _layout(self, value: Any) -> dict[str, Any]:
        layout: dict[str, Any] = {"type": "grid"}
        if not isinstance(value, dict):
            return layout
        layout = {"type": value["type"] if value.get("type") in ("grid", "stage") else "grid"}
        for key in ("width", "height"):
            if key in value and isinstance(value[key], int):
                if layout["type"] != "stage":
                    self.err(("layout", key), f"'{key}' only applies to layout type 'stage'", "unknown_key", key=True)
                else:
                    layout[key] = value[key]
        return layout

    def _permissions(self, access: Any, path: Path) -> None:
        if not isinstance(access, dict):
            return
        for key in ("view", "control"):
            value = access.get(key)
            if isinstance(value, str) and PERMISSION_ID_RE.fullmatch(value):
                line, column = self.issues.positions.find((*path, key))
                self.permission_refs.append(PermissionRef(value, format_path((*path, key)), line, column))

    def _features(self, value: Any) -> dict[str, FeatureModel]:
        out: dict[str, FeatureModel] = {}
        if value is None:
            return out
        if not isinstance(value, dict):
            return out  # reported by the document schema
        for name, config in value.items():
            path = ("features", name)
            feature = self.registry.features.get(name)
            if feature is None:
                known = ", ".join(sorted(self.registry.features)) or "none"
                self.err(
                    path,
                    f"unknown feature '{name}'{_suggest(name, self.registry.features)} (known: {known})",
                    "unknown_feature",
                    key=True,
                )
                continue
            before = len(self.issues)
            validate_against_schema(feature.schema, config, self.issues, path)
            refs = collect_entity_refs(
                feature.schema, config, issues=self.issues, default_connector=self.default_connector, path=path
            )
            if len(self.issues) != before:
                continue
            normal = apply_defaults(
                feature.schema, qualify_entities(feature.schema, config, default_connector=self.default_connector)
            )
            uses = collect_entity_uses(
                feature.schema, config, default_connector=self.default_connector, control_allowed=False
            )
            client = strip_server_only(feature.schema, normal)
            out[name] = FeatureModel(
                name, format_path(path), normal, _unique(r.qualified for r in refs), tuple(uses), client
            )
            _check_attributes(config, path, self.err)
        return out

    # ── Views and cards ──

    def _views(self, value: Any, flags: tuple[bool, bool]) -> tuple[list[ViewModel], dict[str, list[_Draft]]]:
        views: list[ViewModel] = []
        drafts_by_view: dict[str, list[_Draft]] = {}
        if not isinstance(value, list):
            return views, drafts_by_view
        if not value:
            self.err(("views",), "a dashboard needs at least one view", "required")
        seen: dict[str, int] = {}
        total = 0
        for index, view in enumerate(value):
            if not isinstance(view, dict) or self.issues.full:
                continue
            path: Path = ("views", index)
            view_id = view.get("id")
            if isinstance(view_id, str):
                if view_id in seen:
                    self.err(
                        (*path, "id"), f"view id '{view_id}' is already used by views[{seen[view_id]}]", "duplicate"
                    )
                else:
                    seen[view_id] = index
            self._permissions(view.get("access"), (*path, "access"))
            view_flags = (flags[0] or _flag(view, "readonly"), flags[1] or _flag(view, "confirm"))
            drafts = self._cards(view, path, view_flags)
            total += len(drafts)
            if isinstance(view_id, str) and isinstance(view.get("title"), str):
                drafts_by_view[view_id] = drafts
                cards = self._settle_ids(view_id, drafts)
                access = _mapping(view.get("access"))
                views.append(
                    ViewModel(
                        id=view_id,
                        title=view["title"],
                        icon=view.get("icon"),
                        access_view=access.get("view"),
                        access_control=access.get("control"),
                        readonly=_flag(view, "readonly"),
                        confirm=_flag(view, "confirm"),
                        cards=cards,
                    )
                )
        if total > MAX_CARDS:
            self.err(("views",), f"a dashboard may have at most {MAX_CARDS} cards (has {total})", "max_items")
        return views, drafts_by_view

    def _cards(self, view: dict, view_path: Path, flags: tuple[bool, bool]) -> list[_Draft]:
        drafts: list[_Draft] = []
        for region in REGIONS:
            cards = view.get(region)
            if not isinstance(cards, list):
                continue
            for index, card in enumerate(cards):
                if isinstance(card, dict) and not self.issues.full:
                    draft = self._card(card, (*view_path, region, index), region, index, flags)
                    if draft is not None:
                        drafts.append(draft)
        return drafts

    def _card(self, card: dict, path: Path, region: str, index: int, flags: tuple[bool, bool]) -> _Draft | None:
        card_type = card.get("type")
        if not isinstance(card_type, str):
            self.err(path, "a card needs a 'type'", "required")
            return None
        definition = self.registry.cards.get(card_type)
        if definition is None and card_type in self.registry.missing:
            # A card package that was here is gone for now: leave this card out, serve the rest.
            self.notes.add(
                (*path, "type"),
                f"card type '{card_type}' comes from the card package '{self.registry.missing[card_type]}', "
                "which is not available; the card is left out",
                "card_pack_missing",
            )
            return None
        if definition is None:
            known = ", ".join(sorted(self.registry.cards))
            self.err(
                (*path, "type"),
                f"unknown card type '{card_type}'{_suggest(card_type, self.registry.cards)} (known: {known})",
                "unknown_type",
            )
            return None
        schema = definition.config_schema
        before = len(self.issues)
        validate_against_schema(schema, card, self.issues, path)
        refs = collect_entity_refs(
            schema, card, issues=self.issues, default_connector=self.default_connector, path=path
        )
        self._check_position(card, path)
        _check_attributes(card, path, self.err)
        if len(self.issues) != before:
            return None
        config = apply_defaults(schema, qualify_entities(schema, card, default_connector=self.default_connector))
        return _Draft(
            card_type=definition,
            path=path,
            region=region,
            index=index,
            raw_id=card.get("id"),
            config=config,
            entities=_unique(r.qualified for r in refs),
            uses=tuple(collect_entity_uses(schema, card, default_connector=self.default_connector)),
            client_config=strip_server_only(schema, config),
            readonly=flags[0] or _flag(card, "readonly"),
            confirm=flags[1] or _flag(card, "confirm"),
            hidden=_flag(card, "hidden"),
        )

    def _check_position(self, card: dict, path: Path) -> None:
        at = card.get("at")
        if isinstance(at, dict):
            column, columns = _grid_int(at.get("column")), _grid_int(at.get("columns"))
            if column is not None and columns is not None and column + columns - 1 > GRID_COLUMNS:
                self.err(
                    (*path, "at"),
                    f"column {column} plus {columns} columns leaves the {GRID_COLUMNS}-column grid",
                    "range",
                )

    def _settle_ids(self, view_id: str, drafts: list[_Draft]) -> tuple[CardModel, ...]:
        """Explicit ids must be unique per view. A card without one gets
        ``<type>-<n>``, n being its 1-based position among all cards of the view
        (header, cards, side in file order); if that is taken, n counts up."""
        taken: dict[str, _Draft] = {}
        for draft in drafts:
            if draft.raw_id is None:
                continue
            if draft.raw_id in taken:
                first = format_path(taken[draft.raw_id].path)
                self.err(
                    (*draft.path, "id"),
                    f"card id '{draft.raw_id}' is already used by {first} in this view",
                    "duplicate",
                )
            else:
                taken[draft.raw_id] = draft
        used = set(taken)
        cards = []
        for ordinal, draft in enumerate(drafts, start=1):
            card_id = draft.raw_id
            if card_id is None:
                number = ordinal
                while f"{draft.card_type.name}-{number}" in used:
                    number += 1
                card_id = f"{draft.card_type.name}-{number}"
                used.add(card_id)
            config = {**draft.config, "id": card_id}
            client_config = {**draft.client_config, "id": card_id}
            cards.append(
                CardModel(
                    type=draft.card_type.name,
                    id=card_id,
                    view=view_id,
                    region=draft.region,
                    path=format_path(draft.path),
                    config=config,
                    entities=tuple(draft.entities),
                    readonly=draft.readonly,
                    confirm=draft.confirm,
                    hidden=draft.hidden,
                    uses=draft.uses,
                    client_config=client_config,
                    type_attributes=draft.card_type.attributes,
                )
            )
        return tuple(cards)

    # ── Rules that span cards and features (built-in types only) ──

    def _cross_checks(
        self, features: dict[str, FeatureModel], drafts_by_view: dict[str, list[_Draft]], restricted: set[str]
    ) -> None:
        drafts = [d for ds in drafts_by_view.values() for d in ds]
        for draft in drafts:
            if draft.card_type.name == "mode-select":
                self._check_mode_select(draft)
        night = features.get("night")
        if night is not None:
            self._check_night(night, drafts)
        safety = features.get("safety")
        if safety is not None:
            self._check_smoke_rooms(safety, drafts_by_view, restricted)

    def _check_mode_select(self, draft: _Draft) -> None:
        config = draft.config
        if ("options" in config) != ("entity" in config):
            self.err(
                draft.path,
                "'entity' and 'options' belong together: the select helper and the modes it offers",
                "required",
            )
        values = [o["value"] for o in config.get("options", [])]
        for value in sorted({v for v in values if values.count(v) > 1}):
            self.err((*draft.path, "options"), f"option '{value}' is listed twice", "duplicate")
        ids = [m["id"] for m in config.get("modes", [])]
        for mode_id in sorted({i for i in ids if ids.count(i) > 1}):
            self.err((*draft.path, "modes"), f"mode id '{mode_id}' is used twice", "duplicate")

    def _check_night(self, night: FeatureModel, drafts: list[_Draft]) -> None:
        path: Path = ("features", "night")
        config = night.config
        if ("start" in config) != ("end" in config):
            self.err(path, "set both 'start' and 'end', or neither", "required")
        modes = config.get("system_modes", [])
        if modes:
            options = {
                o["value"] for d in drafts if d.card_type.name == "mode-select" for o in d.config.get("options", [])
            }
            if not options:
                self.err((*path, "system_modes"), "needs a mode-select card with options", "reference")
            for mode in modes:
                if options and mode not in options:
                    self.err((*path, "system_modes"), f"'{mode}' is not an option of a mode-select card", "reference")

    def _check_smoke_rooms(
        self, safety: FeatureModel, drafts_by_view: dict[str, list[_Draft]], restricted: set[str]
    ) -> None:
        """A detector's ``room`` names a room card. Features go to everyone who
        sees the dashboard, so the room must sit in a view without its own
        ``access.view`` — otherwise its id would reach people who may not see
        that view."""
        open_rooms: set[str] = set()
        hidden_rooms: set[str] = set()
        for view_id, drafts in drafts_by_view.items():
            rooms = {d.raw_id for d in drafts if d.card_type.name == "room" and d.raw_id}
            (hidden_rooms if view_id in restricted else open_rooms).update(rooms)
        for index, detector in enumerate(safety.config.get("smoke", [])):
            room = detector.get("room")
            if room is None or room in open_rooms:
                continue
            path = ("features", "safety", "smoke", index, "room")
            if room in hidden_rooms:
                self.err(
                    path,
                    f"room '{room}' is in a view with its own access.view; use a room of an open view",
                    "reference",
                )
            else:
                self.err(path, f"'{room}' is not the id of a room card", "reference")


# ── Small helpers ────────────────────────────────────────────────────────────


def _grid_int(value: Any) -> int | None:
    """``value`` when it is a column count the grid has, else ``None`` (the schema reports it)."""
    ok = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= GRID_COLUMNS
    return value if ok else None


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _flag(mapping: Mapping[str, Any], key: str) -> bool:
    return mapping.get(key) is True


def _unique(items: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))


def _suggest(name: str, known: Iterable[str]) -> str:
    close = difflib.get_close_matches(name, list(known), n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


def _check_attributes(node: Any, path: Path, err: Any) -> None:
    """``attributes`` lists anywhere in a configuration may not name credentials."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "attributes" and isinstance(value, list):
                for index, name in enumerate(value):
                    if name in FORBIDDEN_ATTRIBUTES:
                        err((*path, key, index), f"attribute '{name}' cannot be forwarded to the browser", "forbidden")
            else:
                _check_attributes(value, (*path, key), err)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _check_attributes(item, (*path, index), err)


__all__ = [
    "CardModel",
    "DashboardModel",
    "EntityRule",
    "FeatureModel",
    "Issue",
    "PermissionRef",
    "ValidationResult",
    "ViewModel",
    "validate_dashboard_data",
    "validate_dashboard_text",
]
