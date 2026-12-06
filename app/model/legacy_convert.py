"""The legacy wall configuration ↔ the dashboard format.

The wall dashboard plugin kept one YAML (``version: 1``: header, house, rooms,
tiles, strip, tasks, night, safety, media, admin, guests, away). This module
turns it into ONE dashboard ``wall`` and back, without losing a field:

* ``convert_legacy``: legacy text → (dashboard text, report)
* ``to_legacy``: dashboard model → legacy dict (the reverse projection)
* ``legacy_differences``: what differs between a legacy config and a projection

Where each legacy section lands (docs/dashboard-format.md has the same table):

    title                       dashboard ``title``
    header.weather              header card ``weather``
    header.system_mode, modes   header card ``mode-select`` (``entity``/``options``, ``modes``)
    header.persons              header card ``people``
    header.alarm                feature ``safety.alarm``
    (always on screen)          header ``clock`` and ``notices``; side ``jarvis`` and ``timer``
    house.lights, light_groups  card ``all-lights`` (``entity``, ``light_groups``)
    house.covers                card ``covers``
    rooms[]                     cards ``room`` (the room's own fields, 1:1)
    tiles                       the order of those cards in ``cards`` (+ ``quick``)
    rooms not in tiles          ``room`` cards with ``hidden: true``
    strip.energy/devices/vacuums  cards ``energy`` / ``devices`` / ``vacuum``
    strip.calendar              side card ``calendar``
    tasks.lists                 side card ``tasks``
    media.players               hidden card ``media`` (``quick`` offers it)
    night / safety / away / guests   ``features`` of the same name
    admin.nodes, apps           card ``checks`` in the view ``admin``
    admin.groups[]              cards ``entities`` in the view ``admin`` (``values`` → ``entities``)
    admin.jarvis                card ``pipeline`` in the view ``admin``

The old plugin did not gate the admin area (every account with read access saw
it), so the converted view carries no ``access`` unless the caller asks for one.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import yaml

from .card_schema import CardRegistry, transform_entities
from .config import ConfigError, DashboardConfig, parse_config
from .dashboard import DashboardModel, ViewModel, validate_dashboard_text

LEGACY_DASHBOARD_ID = "wall"
MAIN_VIEW = "main"
ADMIN_VIEW = "admin"
STAGE = (1280, 800)
CONNECTOR = "ha"

# Tile ids the old UI and the tablets' stored orders use for the built-in tiles.
TILE_ALL_LIGHTS = "all_lights"
TILE_COVERS = "covers"
TILE_QUICK = "quick"

OUTPUT_HEADER = (
    "# Converted from the legacy wall configuration.\n" "# Comments of the original file are not carried over.\n"
)

_ROOM_KEYS = (
    "id",
    "name",
    "icon",
    "readonly",
    "confirm",
    "light",
    "presence",
    "auto_light",
    "climate",
    "temperature",
    "humidity",
    "lights",
    "switches",
    "scenes",
    "covers",
    "media",
    "sensors",
)


class LegacyProjectionError(ValueError):
    """A dashboard uses something the legacy format cannot hold. ``errors``
    lists each one with its card path."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


# ── Legacy → dashboard ───────────────────────────────────────────────────────


def convert_legacy(
    yaml_text: str, registry: CardRegistry | None = None, *, admin_permission: str | None = None
) -> tuple[str, str]:
    """Convert a legacy wall configuration to a dashboard document.

    Returns the new YAML and a report (plain text, one finding per line). The
    result is verified before it is returned: the new document is validated,
    projected back and compared with the input; a difference is listed in the
    report as a warning, so nothing is lost silently. Raises the legacy
    ``ConfigError`` when the input is not a valid legacy configuration.

    ``admin_permission`` (a local permission id such as ``dash.wall.admin``)
    gates the admin view; by default it has no ``access``, like the old plugin.
    """
    registry = registry or CardRegistry.builtin()
    config = parse_config(yaml_text)
    document = _build_document(config, admin_permission)
    text = OUTPUT_HEADER + _dump(document)

    notes = [
        "Comments of the original file are not carried over; the converted file has a short header comment instead.",
    ]
    hidden = [c["id"] for c in document["views"][0]["cards"] if c.get("hidden") and c["type"] == "room"]
    if hidden:
        notes.append(f"Rooms not listed in 'tiles' became hidden cards: {', '.join(hidden)}.")
    if len(document["views"]) > 1 and admin_permission is None:
        notes.append(
            "The admin area became the view 'admin' without access rules, like before: everyone who may see the "
            "dashboard sees it. Pass admin_permission (or add access.view to the view) to restrict it."
        )
    notes.extend(_verify(text, config, registry))
    summary = (
        f"Converted to dashboard '{LEGACY_DASHBOARD_ID}': {len(document['views'])} view(s), "
        f"{sum(len(v.get(r, [])) for v in document['views'] for r in ('header', 'cards', 'side'))} card(s), "
        f"{len(document.get('features', {}))} feature(s)."
    )
    return text, "\n".join([summary, *notes])


def _verify(text: str, config: DashboardConfig, registry: CardRegistry) -> list[str]:
    result = validate_dashboard_text(text, registry)
    if not result.ok or result.model is None:
        return ["WARNING: the converted document does not validate: " + "; ".join(str(e) for e in result.errors[:5])]
    try:
        projected = to_legacy(result.model, registry)
    except LegacyProjectionError as exc:
        return ["WARNING: the converted document cannot be projected back: " + "; ".join(exc.errors[:5])]
    problems = legacy_differences(config, projected)
    if problems:
        return ["WARNING: not lossless, these legacy fields differ after the round trip: " + ", ".join(problems)]
    notes = ["Round trip checked: converting back reproduces the original configuration field by field."]
    if [r.id for r in config.rooms] != [r["id"] for r in projected["rooms"]]:
        notes.append(
            "Room order: the new format keeps one card order, so rooms follow the tile order (then hidden rooms); "
            "this only changes the order of rooms in the scenes popup."
        )
    return notes


def _build_document(config: DashboardConfig, admin_permission: str | None) -> dict[str, Any]:
    raw = config.model_dump(mode="json", exclude_unset=True, exclude_none=True)
    house = raw.get("house", {})
    header = raw.get("header", {})
    strip = raw.get("strip", {})
    rooms = {r["id"]: r for r in raw.get("rooms", [])}

    header_cards: list[dict[str, Any]] = [{"type": "clock"}]
    if "weather" in header:
        header_cards.append({"type": "weather", "entity": header["weather"]})
    header_cards.append({"type": "notices"})
    mode_select: dict[str, Any] = {}
    if "system_mode" in header:
        mode_select = dict(header["system_mode"])
    if header.get("modes"):
        mode_select["modes"] = header["modes"]
    if mode_select:
        header_cards.append({"type": "mode-select", **mode_select})
    if header.get("persons"):
        header_cards.append({"type": "people", "persons": header["persons"]})

    cards: list[dict[str, Any]] = []
    tiles = config.default_tiles()
    for tile in tiles:
        if tile == TILE_ALL_LIGHTS:
            cards.append(_all_lights(house, tile))
        elif tile == TILE_COVERS:
            cards.append({"type": "covers", "id": tile, "entity": house["covers"]})
        elif tile == TILE_QUICK:
            cards.append({"type": "quick", "id": tile})
        else:
            cards.append(_room_card(rooms[tile]))
    if "energy" in strip:
        cards.append({"type": "energy", **strip["energy"]})
    if strip.get("devices"):
        cards.append({"type": "devices", "devices": strip["devices"]})
    if strip.get("vacuums"):
        cards.append({"type": "vacuum", "vacuums": strip["vacuums"]})
    # Things the old config held without a tile: still part of the dashboard.
    for room_id, room in rooms.items():
        if room_id not in tiles:
            cards.append(_room_card(room, hidden=True))
    if TILE_ALL_LIGHTS not in tiles and (house.get("lights") or house.get("light_groups")):
        cards.append(_all_lights(house, TILE_ALL_LIGHTS, hidden=True))
    if TILE_COVERS not in tiles and house.get("covers"):
        cards.append({"type": "covers", "id": TILE_COVERS, "hidden": True, "entity": house["covers"]})
    if raw.get("media", {}).get("players"):
        cards.append({"type": "media", "hidden": True, "players": raw["media"]["players"]})

    side: list[dict[str, Any]] = [{"type": "jarvis"}, {"type": "timer"}]
    if "calendar" in strip:
        side.append({"type": "calendar", **strip["calendar"]})
    if raw.get("tasks", {}).get("lists"):
        side.append({"type": "tasks", "lists": raw["tasks"]["lists"]})

    views: list[dict[str, Any]] = [
        {"id": MAIN_VIEW, "title": "Übersicht", "header": header_cards, "cards": cards, "side": side}
    ]
    admin_cards = _admin_cards(raw.get("admin", {}))
    if admin_cards:
        admin: dict[str, Any] = {"id": ADMIN_VIEW, "title": "Admin", "icon": "dns"}
        if admin_permission:
            admin["access"] = {"view": admin_permission}
        admin["cards"] = admin_cards
        views.append(admin)

    document: dict[str, Any] = {
        "id": LEGACY_DASHBOARD_ID,
        "title": config.title,
        "icon": "home",
        "nav": True,
        "defaults": {"connector": CONNECTOR},
        "layout": {"type": "stage", "width": STAGE[0], "height": STAGE[1]},
    }
    features = _features(raw)
    if features:
        document["features"] = features
    document["views"] = views
    return document


def _all_lights(house: Mapping[str, Any], tile_id: str, *, hidden: bool = False) -> dict[str, Any]:
    card: dict[str, Any] = {"type": "all-lights", "id": tile_id}
    if hidden:
        card["hidden"] = True
    if house.get("lights"):
        card["entity"] = house["lights"]
    if house.get("light_groups"):
        card["light_groups"] = house["light_groups"]
    return card


def _room_card(room: Mapping[str, Any], *, hidden: bool = False) -> dict[str, Any]:
    card: dict[str, Any] = {"type": "room"}
    for key in _ROOM_KEYS:
        if key in room:
            card[key] = room[key]
        if key == "confirm" and hidden:
            card["hidden"] = True
    return card


def _admin_cards(admin: Mapping[str, Any]) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    if admin.get("nodes") or admin.get("apps"):
        checks: dict[str, Any] = {"type": "checks"}
        for key in ("nodes", "apps"):
            if admin.get(key):
                checks[key] = admin[key]
        cards.append(checks)
    for group in admin.get("groups", []):
        entry: dict[str, Any] = {"type": "entities", "title": group["title"]}
        if "icon" in group:
            entry["icon"] = group["icon"]
        entry["entities"] = group.get("values", [])
        cards.append(entry)
    if "jarvis" in admin:
        cards.append({"type": "pipeline", **admin["jarvis"]})
    return cards


def _features(raw: Mapping[str, Any]) -> dict[str, Any]:
    features: dict[str, Any] = {}
    if raw.get("night"):
        features["night"] = raw["night"]
    safety: dict[str, Any] = {}
    if raw.get("header", {}).get("alarm"):
        safety["alarm"] = raw["header"]["alarm"]
    safety.update(raw.get("safety", {}))
    if safety:
        features["safety"] = safety
    for name in ("away", "guests"):
        if raw.get(name):
            features[name] = raw[name]
    return features


# ── Output formatting ────────────────────────────────────────────────────────


class _Flow(dict):
    """A small mapping written on one line: ``{ entity: light.a, name: A }``."""


class _FlowList(list):
    pass


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(_Flow, lambda d, data: d.represent_mapping("tag:yaml.org,2002:map", data, flow_style=True))
_Dumper.add_representer(_FlowList, lambda d, data: d.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True))
_Dumper.add_representer(dict, lambda d, data: d.represent_mapping("tag:yaml.org,2002:map", data))
_TIME_LIKE = re.compile(r"^\d{1,2}:\d{2}$")


def _represent_str(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    # "22:30" and "06:00" look like numbers to some YAML readers; always quote them.
    style = '"' if _TIME_LIKE.match(data) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _represent_str)

_FLOW_LIMIT = 100


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _flowify(node: Any) -> Any:
    """Entries that fit on a line are written inline; structure stays in blocks."""
    if isinstance(node, dict):
        converted = {k: _flowify(v) for k, v in node.items()}
        if all(_is_scalar(v) or isinstance(v, _FlowList) for v in converted.values()):
            line = ", ".join(f"{k}: {v}" for k, v in converted.items())
            if len(line) <= _FLOW_LIMIT:
                return _Flow(converted)
        return converted
    if isinstance(node, list):
        converted_list = [_flowify(v) for v in node]
        if converted_list and all(_is_scalar(v) for v in converted_list) and len(str(converted_list)) <= _FLOW_LIMIT:
            return _FlowList(converted_list)
        return converted_list
    return node


def _dump(document: dict[str, Any]) -> str:
    shaped: dict[str, Any] = {}
    for key, value in document.items():
        if key == "views":
            shaped[key] = [
                {
                    k: (
                        [{ck: _flowify(cv) for ck, cv in card.items()} for card in v]
                        if k in ("header", "cards", "side")
                        else v
                    )
                    for k, v in view.items()
                }
                for view in value
            ]
        else:
            shaped[key] = _flowify(value) if key != "features" else {n: _features_block(c) for n, c in value.items()}
    return yaml.dump(
        shaped, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=10_000, default_flow_style=False
    )


def _features_block(config: Mapping[str, Any]) -> dict[str, Any]:
    return {k: _flowify(v) for k, v in config.items()}


# ── Dashboard → legacy ───────────────────────────────────────────────────────

_ROOMS_RESERVED = frozenset({TILE_ALL_LIGHTS, TILE_COVERS, TILE_QUICK})
_IGNORED = frozenset({"clock", "notices", "jarvis", "timer"})  # always on screen in the old UI, no settings
_PLACEMENT = {
    "clock": "header",
    "notices": "header",
    "weather": "header",
    "mode-select": "header",
    "people": "header",
    "room": "cards",
    "all-lights": "cards",
    "covers": "cards",
    "quick": "cards",
    "energy": "cards",
    "devices": "cards",
    "vacuum": "cards",
    "media": "cards",
    "jarvis": "side",
    "timer": "side",
    "calendar": "side",
    "tasks": "side",
}
_ADMIN_TYPES = frozenset({"checks", "entities", "pipeline"})


def to_legacy(model: DashboardModel, registry: CardRegistry | None = None) -> dict[str, Any]:
    """Project a dashboard onto the legacy wall configuration (a dict that
    ``config.parse_config`` accepts). Works for the dashboards ``convert_legacy``
    produces and for edits that keep their shape: the first view is the wall,
    a view with id ``admin`` is the admin area, every card sits in the region
    its type has there. Anything else raises ``LegacyProjectionError``."""
    return _Projection(model, registry or CardRegistry.builtin()).run()


class _Projection:
    def __init__(self, model: DashboardModel, registry: CardRegistry) -> None:
        self.model = model
        self.registry = registry
        self.errors: list[str] = []
        self.counts: dict[str, int] = {}
        connectors = {e.split("/", 1)[0] for e in model.allowed_entities()}
        if len(connectors) > 1:
            self.errors.append(
                f"uses several connectors ({', '.join(sorted(connectors))}); the legacy format knows one"
            )
        self.connector = next(iter(connectors), None)

    def run(self) -> dict[str, Any]:
        model = self.model
        legacy: dict[str, Any] = {"version": 1, "title": model.title}
        main, admin = self._views(model)
        header: dict[str, Any] = {}
        house: dict[str, Any] = {}
        strip: dict[str, Any] = {}
        tiles: list[str] = []
        rooms: list[dict[str, Any]] = []
        if main is not None:
            for card in main.cards:
                self._place(card, main)
                config = self._plain(card)
                kind = card.type
                if kind in _IGNORED:
                    continue
                if kind == "weather":
                    header["weather"] = config["entity"]
                elif kind == "mode-select":
                    if "entity" in config:
                        header["system_mode"] = {"entity": config["entity"], "options": config.get("options", [])}
                    if config.get("modes"):
                        header["modes"] = config["modes"]
                elif kind == "people":
                    header["persons"] = config["persons"]
                elif kind == "room":
                    rooms.append({k: config[k] for k in _ROOM_KEYS if k in config})
                    if rooms[-1]["id"] in _ROOMS_RESERVED:
                        self.errors.append(f"{card.path}: room id '{rooms[-1]['id']}' is reserved for a built-in tile")
                    if not card.hidden:
                        tiles.append(config["id"])
                elif kind == "all-lights":
                    self._set(house, "lights", config.get("entity"))
                    self._set(house, "light_groups", config.get("light_groups"))
                    if not card.hidden:
                        tiles.append(TILE_ALL_LIGHTS)
                elif kind == "covers":
                    house["covers"] = config["entity"]
                    if not card.hidden:
                        tiles.append(TILE_COVERS)
                elif kind == "quick":
                    if not card.hidden:
                        tiles.append(TILE_QUICK)
                elif kind == "energy":
                    strip["energy"] = {
                        k: v for k, v in config.items() if k in ("power", "price", "month_energy", "month_cost")
                    }
                elif kind == "devices":
                    strip["devices"] = config["devices"]
                elif kind == "vacuum":
                    strip["vacuums"] = config["vacuums"]
                elif kind == "media":
                    legacy["media"] = {"players": config["players"]}
                elif kind == "calendar":
                    strip["calendar"] = {k: v for k, v in config.items() if k in ("entities", "days", "waste")}
                elif kind == "tasks":
                    legacy["tasks"] = {"lists": config["lists"]}
                else:
                    self.errors.append(f"{card.path}: card type '{kind}' has no equivalent in the legacy format")
        features = {name: self._plain_feature(name) for name in model.features}
        if "alarm" in features.get("safety", {}):
            header["alarm"] = features["safety"].pop("alarm")
        legacy["header"] = header
        legacy["house"] = house
        legacy["rooms"] = rooms
        legacy["tiles"] = tiles
        legacy["strip"] = strip
        for name in ("night", "safety", "away", "guests"):
            if name in features:
                legacy[name] = features[name]
        unknown = sorted(set(features) - {"night", "safety", "away", "guests"})
        if unknown:
            self.errors.append(f"feature(s) without legacy equivalent: {', '.join(unknown)}")
        legacy["admin"] = self._admin(admin)
        if self.errors:
            raise LegacyProjectionError(self.errors)
        return legacy

    def _views(self, model: DashboardModel) -> tuple[ViewModel | None, ViewModel | None]:
        main = model.views[0] if model.views else None
        admin = None
        for view in model.views[1:]:
            if view.id == ADMIN_VIEW:
                admin = view
            else:
                self.errors.append(f"view '{view.id}' has no equivalent in the legacy format")
        if main is not None and main.id == ADMIN_VIEW:
            self.errors.append("the first view is the wall; 'admin' cannot be first")
        return main, admin

    def _place(self, card: Any, view: ViewModel) -> None:
        expected = _PLACEMENT.get(card.type)
        if expected is not None and card.region != expected:
            self.errors.append(f"{card.path}: a '{card.type}' card belongs in '{expected}' (legacy layout)")
        self.counts[card.type] = self.counts.get(card.type, 0) + 1
        if self.counts[card.type] > 1 and card.type != "room" and card.type not in _IGNORED:
            self.errors.append(f"{card.path}: more than one '{card.type}' card; the legacy format has one")

    def _plain(self, card: Any) -> dict[str, Any]:
        """The card's configuration with entity references unqualified."""
        schema = self.registry.cards[card.type].config_schema
        return transform_entities(schema, card.config, self._strip)

    def _plain_feature(self, name: str) -> dict[str, Any]:
        schema = self.registry.features[name].schema
        return transform_entities(schema, self.model.features[name].config, self._strip)

    @staticmethod
    def _strip(_path: Any, raw: str, _spec: Any, _holder: Any = None) -> str:
        return raw.split("/", 1)[1] if "/" in raw else raw

    @staticmethod
    def _set(target: dict[str, Any], key: str, value: Any) -> None:
        if value is not None:
            target[key] = value

    def _admin(self, view: ViewModel | None) -> dict[str, Any]:
        admin: dict[str, Any] = {}
        if view is None:
            return admin
        for card in view.cards:
            if card.type not in _ADMIN_TYPES:
                self.errors.append(f"{card.path}: card type '{card.type}' has no place in the legacy admin area")
                continue
            if card.region != "cards":
                self.errors.append(f"{card.path}: admin cards belong in 'cards'")
            config = self._plain(card)
            if card.type == "checks":
                if "checks" in self.counts:
                    self.errors.append(f"{card.path}: more than one 'checks' card; the legacy format has one")
                self.counts["checks"] = 1
                for key in ("nodes", "apps"):
                    if config.get(key):
                        admin[key] = config[key]
            elif card.type == "entities":
                if "title" not in config:
                    self.errors.append(
                        f"{card.path}: an 'entities' card in the admin view needs a title (legacy group)"
                    )
                    continue
                admin.setdefault("groups", []).append(
                    {"title": config["title"], "icon": config["icon"], "values": config["entities"]}
                )
            else:
                if "jarvis" in admin:
                    self.errors.append(f"{card.path}: more than one 'pipeline' card; the legacy format has one")
                admin["jarvis"] = {"projects": config["projects"], "waiting_label": config["waiting_label"]}
        return admin


# ── Comparing ────────────────────────────────────────────────────────────────


def normalized_legacy(config: DashboardConfig) -> dict[str, Any]:
    """The faithful representation two legacy configurations are compared by:
    the complete validated model (the client view would lose the admin URLs and
    Vikunja ids), with two normalisations the new format makes explicit — the
    effective tile order instead of "empty means default", and rooms keyed by
    id (the new format has one card order, see ``convert_legacy``)."""
    data = config.model_dump(mode="json")
    data["tiles"] = config.default_tiles()
    data["rooms"] = {room["id"]: room for room in data["rooms"]}
    return data


def legacy_differences(original: DashboardConfig, projected: Mapping[str, Any]) -> list[str]:
    """Paths where the legacy dict ``projected`` (from ``to_legacy``) differs from
    ``original`` once both are validated; empty means lossless. A projection the
    legacy validator rejects is reported as one entry per error."""
    try:
        again = parse_config(yaml.safe_dump(dict(projected), allow_unicode=True, sort_keys=False))
    except ConfigError as exc:
        return [f"(invalid) {line}" for line in exc.errors]
    return _diff(normalized_legacy(original), normalized_legacy(again), "")


def _diff(a: Any, b: Any, path: str) -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for key in sorted(set(a) | set(b)):
            where = f"{path}.{key}" if path else str(key)
            if key not in a or key not in b:
                out.append(where)
            else:
                out += _diff(a[key], b[key], where)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path} (length {len(a)} vs {len(b)})"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in _diff(x, y, f"{path}[{i}]")]
    return [] if a == b and type(a) is type(b) else [path]
