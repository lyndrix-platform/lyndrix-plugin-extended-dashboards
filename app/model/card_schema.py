"""Card and feature schemas: the one source for "what may a card say, and
which entities does it need".

The browser cannot be asked what entities a card needs, and the server cannot
run card JavaScript. So every card type ships a JSON Schema (``app/cards.json``
for the built-in cards; card packages bring the same shape) and both sides walk
configuration and schema together. This module is the server's walk.

The schema dialect is deliberately small, and a cards file that uses anything
else is rejected when it is loaded, so the browser's matching implementation
never meets a keyword it does not know:

    type  properties  required  additionalProperties (only ``false``)  items
    enum  const  default  minimum  maximum  minLength  maxLength  maxItems
    pattern  oneOf  $defs / $ref (``#/$defs/<name>`` only)  title  description

plus one extension, ``"x-entity": true | {"domains": [...]}``, on a string field
or on an array of strings: the value is an entity reference.

Two additional rules make a card config typo an error instead of a dead card:
an object schema must close itself (``additionalProperties: false``), and every
schema states its ``type`` (``$ref`` and ``oneOf`` aside).
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path as FilePath
from typing import Any

from .ids import CONNECTOR_RE, ENTITY_ID_RE, SLUG_RE, TYPE_NAME_RE
from .issues import Issues, Path

CARDS_FILE = FilePath(__file__).resolve().parents[1] / "cards.json"

JSON_TYPES = frozenset({"string", "integer", "number", "boolean", "object", "array", "null"})
KEYWORDS = frozenset(
    {
        "type",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "const",
        "default",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "pattern",
        "oneOf",
        "$defs",
        "$ref",
        "title",
        "description",
        "x-entity",
        "x-server-only",
    }
)
MAX_SCHEMA_DEPTH = 16
MAX_SCHEMA_NODES = 2000
MAX_PATTERN = 200

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
_DEF_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ATTR_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
MAX_CONTROL_ACTIONS = 32
_REF_PREFIX = "#/$defs/"

# Keys every card accepts without declaring them. ``id`` and ``name`` may be
# declared by a card to tighten them (a room's name is required); the others
# have one meaning everywhere and cannot be redeclared.
COMMON_PROPERTIES: dict[str, dict[str, Any]] = {
    "type": {"type": "string"},
    "id": {"type": "string", "pattern": SLUG_RE.pattern},
    "name": {"type": "string", "maxLength": 100},
    "readonly": {"type": "boolean"},
    "confirm": {"type": "boolean"},
    "hidden": {"type": "boolean"},
    "at": {
        "type": "object",
        "properties": {
            "column": {"type": "integer", "minimum": 1, "maximum": 12},
            "row": {"type": "integer", "minimum": 1, "maximum": 1000},
            "columns": {"type": "integer", "minimum": 1, "maximum": 12},
            "rows": {"type": "integer", "minimum": 1, "maximum": 100},
        },
        "additionalProperties": False,
    },
}
REDECLARABLE_COMMON = frozenset({"id", "name"})


class CardsFileError(ValueError):
    """A cards file is not valid. ``errors`` lists every problem, each starting
    with its location in the file."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


# ── Vetting a schema against the dialect ─────────────────────────────────────


def vet_schema(schema: Any, where: str, *, extra_properties: frozenset[str] = frozenset()) -> list[str]:
    """Every way ``schema`` leaves the dialect. ``extra_properties`` are names
    ``required`` may mention without declaring them (the common card keys)."""
    errors: list[str] = []
    if not isinstance(schema, dict):
        return [f"{where}: a schema must be an object"]
    defs = schema.get("$defs", {})
    if not isinstance(defs, dict):
        return [f"{where}.$defs: must be an object"]
    counter = [0]
    _vet(schema, where, errors, defs, counter, 0, root=True, extra=extra_properties)
    for name, definition in defs.items():
        if not isinstance(name, str) or not _DEF_RE.fullmatch(name):
            errors.append(f"{where}.$defs: '{name}' is not a valid definition name")
        _vet(definition, f"{where}.$defs.{name}", errors, defs, counter, 0, root=False, extra=frozenset(), prop=True)
    if not errors:
        errors += _find_unbounded_cycles(schema, defs, where)
    if not errors:
        errors += _check_defaults(schema, defs, where)
    return errors


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _vet(
    node: Any,
    where: str,
    errors: list[str],
    defs: dict,
    counter: list[int],
    depth: int,
    *,
    root: bool,
    extra: frozenset,
    prop: bool = False,
) -> None:
    counter[0] += 1
    if counter[0] > MAX_SCHEMA_NODES:
        if counter[0] == MAX_SCHEMA_NODES + 1:
            errors.append(f"{where}: the schema is larger than {MAX_SCHEMA_NODES} nodes")
        return
    if depth > MAX_SCHEMA_DEPTH:
        errors.append(f"{where}: nested deeper than {MAX_SCHEMA_DEPTH} levels")
        return
    if not isinstance(node, dict):
        errors.append(f"{where}: a schema must be an object")
        return
    for keyword in node:
        if keyword not in KEYWORDS:
            errors.append(f"{where}: keyword '{keyword}' is not part of the supported dialect")
    if "$defs" in node and not root:
        errors.append(f"{where}.$defs: only allowed at the top of a schema")
    if "x-server-only" in node:
        if node["x-server-only"] is not True:
            errors.append(f"{where}.x-server-only: must be true")
        if not prop:
            errors.append(f"{where}.x-server-only: only valid on a property (or a definition)")
        if "x-entity" in node:
            errors.append(f"{where}: a server-only field cannot be an x-entity field")

    for keyword in ("title", "description"):
        if keyword in node and not isinstance(node[keyword], str):
            errors.append(f"{where}.{keyword}: must be a string")

    if "$ref" in node:
        ref = node["$ref"]
        if not isinstance(ref, str) or not ref.startswith(_REF_PREFIX) or ref[len(_REF_PREFIX) :] not in defs:
            errors.append(f"{where}.$ref: must be '#/$defs/<name>' naming an existing definition")
        extras = set(node) - {"$ref", "title", "description", "x-server-only"}
        if extras:
            errors.append(f"{where}: '$ref' cannot be combined with {', '.join(sorted(extras))}")
        return

    kind = node.get("type")
    if "oneOf" in node:
        branches = node["oneOf"]
        if not isinstance(branches, list) or len(branches) < 2:
            errors.append(f"{where}.oneOf: needs a list of at least two schemas")
        else:
            for index, branch in enumerate(branches):
                _vet(branch, f"{where}.oneOf[{index}]", errors, defs, counter, depth + 1, root=False, extra=frozenset())
    elif kind is None:
        errors.append(f"{where}: 'type' is required")
    if kind is not None and (not isinstance(kind, str) or kind not in JSON_TYPES):
        errors.append(f"{where}.type: must be one of {', '.join(sorted(JSON_TYPES))}")
        kind = None

    def needs(keyword: str, *types: str) -> bool:
        if keyword in node and kind not in types:
            errors.append(f"{where}.{keyword}: only valid with type {' or '.join(types)}")
            return False
        return keyword in node

    if needs("properties", "object"):
        props = node["properties"]
        if not isinstance(props, dict):
            errors.append(f"{where}.properties: must be an object")
        else:
            for name, sub in props.items():
                if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
                    errors.append(f"{where}.properties: '{name}' is not a valid property name")
                _vet(
                    sub,
                    f"{where}.properties.{name}",
                    errors,
                    defs,
                    counter,
                    depth + 1,
                    root=False,
                    extra=frozenset(),
                    prop=True,
                )
    if kind == "object":
        if node.get("additionalProperties", None) is not False:
            errors.append(f"{where}: an object schema must set 'additionalProperties': false")
        if "properties" not in node:
            errors.append(f"{where}: an object schema must list its 'properties'")
    elif "additionalProperties" in node:
        errors.append(f"{where}.additionalProperties: only valid with type object")
    if needs("required", "object"):
        required = node["required"]
        known = set(node.get("properties", {})) | set(extra)
        if not isinstance(required, list) or not all(isinstance(r, str) for r in required):
            errors.append(f"{where}.required: must be a list of property names")
        else:
            for name in required:
                if name not in known:
                    errors.append(f"{where}.required: '{name}' is not a declared property")
    if needs("items", "array"):
        _vet(node["items"], f"{where}.items", errors, defs, counter, depth + 1, root=False, extra=frozenset())
    elif kind == "array":
        errors.append(f"{where}: an array schema must declare its 'items'")

    if "enum" in node:
        values = node["enum"]
        if not isinstance(values, list) or not values or not all(_scalar(v) for v in values):
            errors.append(f"{where}.enum: must be a non-empty list of plain values")
    if "const" in node and not _scalar(node["const"]):
        errors.append(f"{where}.const: must be a plain value")
    for keyword in ("minimum", "maximum"):
        if needs(keyword, "integer", "number") and not _is_number(node[keyword]):
            errors.append(f"{where}.{keyword}: must be a number")
    for keyword in ("minLength", "maxLength"):
        if needs(keyword, "string") and not _is_count(node[keyword]):
            errors.append(f"{where}.{keyword}: must be a non-negative integer")
    for keyword in ("minItems", "maxItems"):
        if needs(keyword, "array") and not _is_count(node[keyword]):
            errors.append(f"{where}.{keyword}: must be a non-negative integer")
    if _is_count(node.get("minItems")) and _is_count(node.get("maxItems")) and node["minItems"] > node["maxItems"]:
        errors.append(f"{where}.minItems: larger than maxItems")
    if needs("pattern", "string"):
        pattern = node["pattern"]
        if not isinstance(pattern, str) or len(pattern) > MAX_PATTERN:
            errors.append(f"{where}.pattern: must be a string of at most {MAX_PATTERN} characters")
        else:
            try:
                re.compile(pattern)
            except re.error as exc:
                errors.append(f"{where}.pattern: not a valid regular expression ({exc})")
    if "x-entity" in node:
        _vet_entity_marker(node, where, errors, defs, kind)
    if kind == "object" and isinstance(node.get("properties"), dict):
        _vet_entity_siblings(node["properties"], where, errors, defs)


def _vet_entity_marker(node: dict, where: str, errors: list[str], defs: dict, kind: Any) -> None:
    spec = node["x-entity"]
    problem = _entity_spec_problem(spec)
    if problem:
        errors.append(f"{where}.x-entity: {problem}")
        return
    if kind == "string":
        return
    items = node.get("items")
    if isinstance(items, dict) and isinstance(items.get("$ref"), str):
        items = defs.get(items["$ref"][len(_REF_PREFIX) :])
    if kind == "array" and isinstance(items, dict) and items.get("type") == "string":
        return
    errors.append(f"{where}.x-entity: only valid on a string or an array of strings")


def _entity_spec_problem(spec: Any) -> str | None:
    """Why ``spec`` is not a valid ``x-entity`` value, or ``None``."""
    usage = 'must be true or {"domains": ["light", …], "control": true | ["turn_on", …]}'
    if spec is True:
        return None
    if not isinstance(spec, dict) or not spec or not set(spec) <= {"domains", "control"}:
        return usage
    domains = spec.get("domains")
    if "domains" in spec and not (
        isinstance(domains, list) and domains and all(isinstance(d, str) and _DOMAIN_RE.fullmatch(d) for d in domains)
    ):
        return "domains must be a non-empty list of domain names"
    control = spec.get("control")
    if "control" in spec and control is not True:
        valid = (
            isinstance(control, list)
            and 0 < len(control) <= MAX_CONTROL_ACTIONS
            and all(isinstance(a, str) and _ACTION_RE.fullmatch(a) for a in control)
        )
        if not valid:
            return f"control must be true or a list of 1 to {MAX_CONTROL_ACTIONS} action names"
    return None


def _vet_entity_siblings(properties: dict, where: str, errors: list[str], defs: dict) -> None:
    """The object that holds an entity field may have ``actions`` and
    ``attributes`` next to it (they narrow the actions / name extra attributes of
    that entity). If it declares them they must be arrays of strings."""

    def holds_entity(schema: Any) -> bool:
        if isinstance(schema, dict) and isinstance(schema.get("$ref"), str):
            schema = defs.get(schema["$ref"][len(_REF_PREFIX) :])
        return isinstance(schema, dict) and "x-entity" in schema

    if not any(holds_entity(p) for p in properties.values()):
        return
    for name in ("actions", "attributes"):
        sub = properties.get(name)
        if sub is None:
            continue
        items = sub.get("items") if isinstance(sub, dict) else None
        if not (isinstance(items, dict) and sub.get("type") == "array" and items.get("type") == "string"):
            errors.append(f"{where}.properties.{name}: next to an entity field it must be an array of strings")


def _find_unbounded_cycles(schema: dict, defs: dict, where: str) -> list[str]:
    """Walking data consumes it level by level — except through ``$ref`` and
    ``oneOf``, which look at the same value again. A cycle made only of those
    would never end."""

    def refs(node: Any) -> set[str]:
        found: set[str] = set()
        if not isinstance(node, dict):
            return found
        if "$ref" in node:
            found.add(node["$ref"][len(_REF_PREFIX) :])
        for branch in node.get("oneOf", []):
            found |= refs(branch)
        return found

    graph = {name: refs(definition) for name, definition in defs.items()}
    graph["#"] = refs(schema)
    errors = []
    for start in graph:
        stack, seen = list(graph[start]), set()
        while stack:
            name = stack.pop()
            if name == start:
                errors.append(
                    f"{where}: {'the root schema' if start == '#' else start!r} "
                    "refers to itself without consuming any data"
                )
                break
            if name not in seen:
                seen.add(name)
                stack.extend(graph.get(name, ()))
    return errors


def _check_defaults(schema: dict, defs: dict, where: str) -> list[str]:
    """A ``default`` that its own schema rejects would ship a broken card."""
    errors: list[str] = []

    def visit(node: Any, label: str, depth: int = 0) -> None:
        if not isinstance(node, dict) or depth > MAX_SCHEMA_DEPTH:
            return
        if "default" in node:
            trial = Issues()
            stripped = {k: v for k, v in node.items() if k != "default"}
            _validate(stripped, node["default"], (), trial, defs)
            if trial:
                errors.append(f"{label}.default: {trial.result()[0].message}")
        for name, sub in node.get("properties", {}).items():
            visit(sub, f"{label}.properties.{name}", depth + 1)
        if "items" in node:
            visit(node["items"], f"{label}.items", depth + 1)
        for index, branch in enumerate(node.get("oneOf", [])):
            visit(branch, f"{label}.oneOf[{index}]", depth + 1)

    visit(schema, where)
    for name, definition in defs.items():
        visit(definition, f"{where}.$defs.{name}")
    return errors


# ── Validating a value against a schema ──────────────────────────────────────


def _resolve(schema: Mapping[str, Any], defs: Mapping[str, Any]) -> Mapping[str, Any]:
    for _ in range(MAX_SCHEMA_DEPTH):
        ref = schema.get("$ref")
        if ref is None:
            return schema
        schema = defs[ref[len(_REF_PREFIX) :]]
    return schema  # pragma: no cover - vetted schemas have no ref cycles


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def _has_type(value: Any, kind: str) -> bool:
    actual = _json_type(value)
    return actual == kind or (kind == "number" and actual == "integer")


def _same(a: Any, b: Any) -> bool:
    # ``True == 1`` in Python; a schema that allows 1 must not allow true.
    if _is_number(a) and _is_number(b):
        return a == b
    return type(a) is type(b) and a == b


def _describe(value: Any) -> str:
    kind = _json_type(value)
    return {"integer": "a number", "number": "a number", "null": "nothing (null)"}.get(kind, f"a {kind}")


def validate_against_schema(schema: Mapping[str, Any], value: Any, issues: Issues, path: Path = ()) -> None:
    """Check ``value`` against a vetted ``schema``; problems go to ``issues``
    with the position of the offending node. Unknown keys of a closed object
    are reported at the key. Entity references are only checked for being
    strings here; ``collect_entity_refs`` checks their syntax and domain."""
    _validate(schema, value, path, issues, schema.get("$defs", {}))


def _validate(schema: Mapping[str, Any], value: Any, path: Path, issues: Issues, defs: Mapping[str, Any]) -> None:
    schema = _resolve(schema, defs)
    if "oneOf" in schema and not _validate_one_of(schema["oneOf"], value, path, issues, defs):
        return
    kind = schema.get("type")
    if kind is not None and not _has_type(value, kind):
        issues.add(path, f"expected {_article(kind)}, got {_describe(value)}", "type")
        return
    if "const" in schema and not _same(value, schema["const"]):
        issues.add(path, f"must be {json.dumps(schema['const'], ensure_ascii=False)}", "const")
    if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
        options = ", ".join(json.dumps(o, ensure_ascii=False) for o in schema["enum"])
        issues.add(path, f"must be one of {options}", "enum")
    if isinstance(value, str):
        _validate_string(schema, value, path, issues)
    elif _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            issues.add(path, f"must be at least {schema['minimum']}", "range")
        if "maximum" in schema and value > schema["maximum"]:
            issues.add(path, f"must be at most {schema['maximum']}", "range")
    elif isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            issues.add(path, f"at least {schema['minItems']} entry(ies) required (found {len(value)})", "min_items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            issues.add(path, f"at most {schema['maxItems']} entries are allowed (found {len(value)})", "max_items")
        if "items" in schema:
            for index, item in enumerate(value):
                if issues.full:
                    return
                _validate(schema["items"], item, (*path, index), issues, defs)
    elif isinstance(value, dict):
        _validate_object(schema, value, path, issues, defs)


def _article(kind: str) -> str:
    return {"integer": "a whole number", "number": "a number", "null": "null"}.get(kind, f"a {kind}")


def _validate_string(schema: Mapping[str, Any], value: str, path: Path, issues: Issues) -> None:
    if "minLength" in schema and len(value) < schema["minLength"]:
        issues.add(path, f"must have at least {schema['minLength']} character(s)", "length")
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        issues.add(path, f"must have at most {schema['maxLength']} characters (has {len(value)})", "length")
    if "pattern" in schema and not _pattern(schema["pattern"]).search(value):
        issues.add(path, f"does not match the required pattern {schema['pattern']}", "pattern")


def _validate_object(
    schema: Mapping[str, Any], value: dict, path: Path, issues: Issues, defs: Mapping[str, Any]
) -> None:
    properties = schema.get("properties", {})
    for name in schema.get("required", ()):
        if name not in value:
            issues.add(path, f"missing required key '{name}'", "required")
    for name, item in value.items():
        if issues.full:
            return
        if name in properties:
            _validate(properties[name], item, (*path, name), issues, defs)
        elif schema.get("additionalProperties") is False:
            issues.add((*path, name), f"unknown key '{name}'{_suggest(name, properties)}", "unknown_key", key=True)


def _validate_one_of(branches: Sequence[Any], value: Any, path: Path, issues: Issues, defs: Mapping[str, Any]) -> bool:
    """False once the verdict is reported (the caller stops)."""
    matching = []
    for branch in branches:
        trial = Issues(limit=1)
        _validate(branch, value, path, trial, defs)
        if not trial:
            matching.append(branch)
    if len(matching) == 1:
        return True
    if len(matching) > 1:
        issues.add(path, "matches more than one of the allowed forms", "one_of")
        return False
    same_kind = [b for b in branches if _has_type(value, _resolve(b, defs).get("type", ""))]
    if len(same_kind) == 1:
        # Only one form is plausible for this kind of value: say what is wrong with it.
        _validate(same_kind[0], value, path, issues, defs)
        return False
    forms = ", ".join(sorted({str(_resolve(b, defs).get("type", "?")) for b in branches}))
    issues.add(path, f"does not match any allowed form (expected {forms})", "one_of")
    return False


def _suggest(name: str, known: Mapping[str, Any]) -> str:
    import difflib

    close = difflib.get_close_matches(name, list(known), n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


# ── Entity references ────────────────────────────────────────────────────────


class EntityRefError(ValueError):
    """The text is not a usable entity reference."""


@dataclass(frozen=True)
class EntityRef:
    """One entity reference found in a configuration, in qualified form."""

    path: Path
    connector: str
    entity_id: str

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]

    @property
    def qualified(self) -> str:
        return f"{self.connector}/{self.entity_id}"


def parse_entity_ref(raw: Any, default_connector: str | None, domains: Sequence[str] | None = None) -> tuple[str, str]:
    """``light.kitchen`` or ``ha/light.kitchen`` → ``("ha", "light.kitchen")``.

    The connector defaults to ``default_connector``; without one an unprefixed
    reference is an error. Raises ``EntityRefError`` with a message for the author."""
    if not isinstance(raw, str):
        raise EntityRefError(f"an entity reference must be text, got {_describe(raw)}")
    if len(raw) > 200:
        raise EntityRefError("an entity reference longer than 200 characters")
    connector: str | None = default_connector
    entity_id = raw
    if "/" in raw:
        prefix, entity_id = raw.split("/", 1)
        if not CONNECTOR_RE.fullmatch(prefix):
            raise EntityRefError(f"'{prefix}' is not a connector name (lower case letters, digits, '-', '_')")
        connector = prefix
    if not ENTITY_ID_RE.fullmatch(entity_id):
        raise EntityRefError(
            f"'{raw}' is not an entity id: expected domain.object_id in lower case, optionally 'connector/' in front"
        )
    if connector is None:
        raise EntityRefError(f"'{raw}' has no connector: write 'connector/{entity_id}' or set defaults.connector")
    domain = entity_id.split(".", 1)[0]
    if domains is not None and domain not in domains:
        raise EntityRefError(f"'{raw}' must be a {' or '.join(domains)} entity (domain {domain} is not allowed here)")
    return connector, entity_id


def _entity_domains(spec: Any) -> list[str] | None:
    return spec.get("domains") if isinstance(spec, dict) else None


def _map_entities(
    schema: Mapping[str, Any],
    value: Any,
    path: Path,
    defs: Mapping[str, Any],
    fn: Callable[[Path, str, Any, Mapping[str, Any] | None], str],
    depth: int = 0,
    holder: Mapping[str, Any] | None = None,
) -> Any:
    """Rebuild ``value`` with every ``x-entity`` string replaced by ``fn``'s result.
    ``fn(path, text, x_entity_spec, holder)`` also gets the object that directly
    holds the reference (``None`` at the root)."""
    schema = _resolve(schema, defs)
    if depth > 4 * MAX_SCHEMA_DEPTH:
        return value
    if "oneOf" in schema:
        for branch in schema["oneOf"]:
            trial = Issues(limit=1)
            _validate(branch, value, path, trial, defs)
            if not trial:
                value = _map_entities(branch, value, path, defs, fn, depth + 1, holder)
                break
    spec = schema.get("x-entity")
    if spec:
        if isinstance(value, str):
            return fn(path, value, spec, holder)
        if isinstance(value, list):
            return [
                fn((*path, i), item, spec, holder) if isinstance(item, str) else item for i, item in enumerate(value)
            ]
        return value
    if isinstance(value, dict) and "properties" in schema:
        out = dict(value)
        for name, sub in schema["properties"].items():
            if name in value:
                out[name] = _map_entities(sub, value[name], (*path, name), defs, fn, depth + 1, value)
        return out
    if isinstance(value, list) and "items" in schema:
        return [
            _map_entities(schema["items"], item, (*path, i), defs, fn, depth + 1, holder)
            for i, item in enumerate(value)
        ]
    return value


def collect_entity_refs(
    schema: Mapping[str, Any], value: Any, *, issues: Issues, default_connector: str | None, path: Path = ()
) -> list[EntityRef]:
    """Walk ``value`` and ``schema`` together and return the entity references
    in document order, qualified with ``default_connector`` where the author
    left the connector out. Malformed ids, a missing connector and a domain
    outside ``x-entity.domains`` are reported to ``issues``."""
    found: list[EntityRef] = []

    def visit(at: Path, raw: str, spec: Any, _holder: Any) -> str:
        try:
            connector, entity_id = parse_entity_ref(raw, default_connector, _entity_domains(spec))
        except EntityRefError as exc:
            issues.add(at, str(exc), "entity")
            return raw
        ref = EntityRef(at, connector, entity_id)
        found.append(ref)
        return ref.qualified

    _map_entities(schema, value, path, schema.get("$defs", {}), visit)
    return found


def transform_entities(
    schema: Mapping[str, Any], value: Any, fn: Callable[[Path, str, Any, Mapping[str, Any] | None], str]
) -> Any:
    """A copy of ``value`` with every entity reference replaced by ``fn(path,
    text, x_entity_spec, holder)``. The tool for converters that rewrite references."""
    return _map_entities(schema, value, (), schema.get("$defs", {}), fn)


def qualify_entities(schema: Mapping[str, Any], value: Any, *, default_connector: str | None) -> Any:
    """``value`` with every valid entity reference in qualified form
    (``connector/domain.object_id``); anything invalid stays as written."""

    def visit(_at: Path, raw: str, spec: Any, _holder: Any) -> str:
        try:
            connector, entity_id = parse_entity_ref(raw, default_connector, _entity_domains(spec))
        except EntityRefError:
            return raw
        return f"{connector}/{entity_id}"

    return _map_entities(schema, value, (), schema.get("$defs", {}), visit)


@dataclass(frozen=True)
class EntityUse:
    """One entity reference with what the schema says may be done with it.

    ``control`` is False unless the field is marked ``"control"`` in ``x-entity``
    (display only is the default). ``actions`` then narrows the actions: ``None``
    means every action the connector declares for the entity's domain, a set
    means at most these. ``attributes`` are extra attributes the author asked for."""

    path: Path
    entity: str  # qualified
    control: bool = False
    actions: frozenset[str] | None = None
    attributes: tuple[str, ...] = ()


@lru_cache(maxsize=512)
def _pattern(source: str) -> re.Pattern[str]:
    """A schema ``pattern`` with JSON Schema (ECMA) meaning: ``$`` is the very
    end of the text. Python's ``$`` also matches before a trailing newline,
    which would let ``"light.kitchen\n"`` pass an id pattern."""
    if source.endswith("$") and not _escaped_at_end(source):
        source = source[:-1] + r"\Z"
    return re.compile(source)


def _escaped_at_end(source: str) -> bool:
    backslashes = len(source) - 1 - len(source[:-1].rstrip("\\"))
    return backslashes % 2 == 1


def _strings(value: Any) -> list[str] | None:
    return value if isinstance(value, list) and all(isinstance(v, str) for v in value) else None


def collect_entity_uses(
    schema: Mapping[str, Any], value: Any, *, default_connector: str | None, control_allowed: bool = True
) -> list[EntityUse]:
    """Like ``collect_entity_refs``, but with the rules per reference.

    The convention: if the object that directly holds a controllable reference
    has a sibling ``actions`` (array of strings), it narrows the actions —
    intersected with the schema's own ``control`` list, never widening. A sibling
    ``attributes`` names extra attributes for every reference in that object.
    Invalid references are skipped (``collect_entity_refs`` reports them).
    ``control_allowed=False`` makes everything display only (used for features)."""
    found: list[EntityUse] = []

    def visit(at: Path, raw: str, spec: Any, holder: Mapping[str, Any] | None) -> str:
        try:
            connector, entity_id = parse_entity_ref(raw, default_connector, _entity_domains(spec))
        except EntityRefError:
            return raw
        control = spec.get("control") if isinstance(spec, dict) else None
        controllable = control_allowed and bool(control)
        actions: frozenset[str] | None = None
        if controllable:
            if isinstance(control, list):
                actions = frozenset(control)
            sibling = _strings(holder.get("actions")) if holder else None
            if sibling is not None:
                actions = frozenset(sibling) if actions is None else actions & frozenset(sibling)
        attributes = tuple(_strings(holder.get("attributes")) or ()) if holder else ()
        found.append(EntityUse(at, f"{connector}/{entity_id}", controllable, actions, attributes))
        return raw

    _map_entities(schema, value, (), schema.get("$defs", {}), visit)
    return found


def strip_server_only(schema: Mapping[str, Any], value: Any) -> Any:
    """A copy of ``value`` without the properties marked ``x-server-only``, at any depth."""
    return _strip(schema, value, schema.get("$defs", {}), 0)


def _strip(schema: Mapping[str, Any], value: Any, defs: Mapping[str, Any], depth: int) -> Any:
    schema = _resolve(schema, defs)
    if depth > 4 * MAX_SCHEMA_DEPTH:
        # Fail closed: what could not be inspected is not sent to the browser.
        return None
    if "oneOf" in schema:
        for branch in schema["oneOf"]:
            trial = Issues(limit=1)
            _validate(branch, value, (), trial, defs)
            if not trial:
                value = _strip(branch, value, defs, depth + 1)
                break
    if isinstance(value, dict) and "properties" in schema:
        out = dict(value)
        for name, sub in schema["properties"].items():
            if name not in value:
                continue
            if sub.get("x-server-only") or _resolve(sub, defs).get("x-server-only"):
                del out[name]
            else:
                out[name] = _strip(sub, value[name], defs, depth + 1)
        return out
    if isinstance(value, list) and "items" in schema:
        return [_strip(schema["items"], item, defs, depth + 1) for item in value]
    return value


def apply_defaults(schema: Mapping[str, Any], value: Any) -> Any:
    """A copy of ``value`` with the ``default`` of every declared property that
    is missing filled in, recursively."""
    return _defaults(schema, value, schema.get("$defs", {}), 0)


def _defaults(schema: Mapping[str, Any], value: Any, defs: Mapping[str, Any], depth: int) -> Any:
    schema = _resolve(schema, defs)
    if depth > 4 * MAX_SCHEMA_DEPTH:
        return value
    if "oneOf" in schema:
        for branch in schema["oneOf"]:
            trial = Issues(limit=1)
            _validate(branch, value, (), trial, defs)
            if not trial:
                value = _defaults(branch, value, defs, depth + 1)
                break
    if isinstance(value, dict) and "properties" in schema:
        out = dict(value)
        for name, sub in schema["properties"].items():
            if name in value:
                out[name] = _defaults(sub, value[name], defs, depth + 1)
            elif "default" in _resolve(sub, defs):
                out[name] = copy.deepcopy(_resolve(sub, defs)["default"])
        return out
    if isinstance(value, list) and "items" in schema:
        return [_defaults(schema["items"], item, defs, depth + 1) for item in value]
    return value


# ── The registry of card and feature types ───────────────────────────────────


@dataclass(frozen=True)
class CardType:
    name: str
    title: str
    description: str
    schema: dict[str, Any]
    attributes: tuple[str, ...] = ()
    # The schema every card of this type is validated with: the common card
    # keys plus ``schema``'s own properties.
    config_schema: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)
    # The card package (plugin id) that brought the type; ``None`` for the built-in cards.
    plugin: str | None = None
    # Does the schema allow switching anywhere (an ``x-entity`` with ``control``)?
    control: bool = False


@dataclass(frozen=True)
class FeatureType:
    name: str
    title: str
    description: str
    schema: dict[str, Any]


def schema_allows_control(schema: Any) -> bool:
    """Does any ``x-entity`` marker in ``schema`` allow control (``true`` or a
    non-empty action list)? Literal values (``default``, ``const``, ``enum``) are not schema."""
    if isinstance(schema, dict):
        spec = schema.get("x-entity")
        if isinstance(spec, dict):
            control = spec.get("control")
            if control is True or (isinstance(control, list) and bool(control)):
                return True
        return any(
            schema_allows_control(value) for key, value in schema.items() if key not in ("default", "const", "enum")
        )
    if isinstance(schema, list):
        return any(schema_allows_control(item) for item in schema)
    return False


def _config_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    properties = {**copy.deepcopy(COMMON_PROPERTIES), **copy.deepcopy(dict(schema.get("properties", {})))}
    merged: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "required": list(schema.get("required", [])),
        "additionalProperties": False,
    }
    if "$defs" in schema:
        merged["$defs"] = copy.deepcopy(schema["$defs"])
    return merged


@dataclass(frozen=True)
class CardRegistry:
    """The card and feature types a dashboard may use. Passed into the
    validator — there is no global registry, so card packages from other
    repositories can be added per call (``merged_with``)."""

    cards: Mapping[str, CardType] = field(default_factory=dict)
    features: Mapping[str, FeatureType] = field(default_factory=dict)
    # Card types of packages seen in this process that are gone now: type → plugin id.
    # A card of such a type is left out with a warning instead of failing the document.
    missing: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_data(cls, data: Any) -> CardRegistry:
        """Read a cards file's content. Raises ``CardsFileError`` listing every problem."""
        errors: list[str] = []
        cards: dict[str, CardType] = {}
        features: dict[str, FeatureType] = {}
        if not isinstance(data, dict):
            raise CardsFileError(["a cards file must be an object with 'cards' and/or 'features'"])
        for key in data:
            if key not in ("cards", "features"):
                errors.append(f"{key}: unknown key (expected 'cards' and 'features')")
        for kind, target in (("cards", cards), ("features", features)):
            section = data.get(kind, {})
            if not isinstance(section, dict):
                errors.append(f"{kind}: must be an object")
                continue
            for name, entry in section.items():
                _read_entry(kind, name, entry, target, errors)
        if errors:
            raise CardsFileError(errors)
        return cls(cards, features)

    @classmethod
    def from_file(cls, path: FilePath | str) -> CardRegistry:
        try:
            data = json.loads(FilePath(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CardsFileError([f"{path}: cannot be read as JSON ({exc})"]) from exc
        return cls.from_data(data)

    @classmethod
    def builtin(cls) -> CardRegistry:
        """The cards and features that ship with the host (``app/cards.json``)."""
        return _builtin()

    def merged_with(self, other: CardRegistry) -> CardRegistry:
        """This registry plus ``other``'s types. A name defined twice is an error."""
        clash = sorted((set(self.cards) & set(other.cards)) | (set(self.features) & set(other.features)))
        if clash:
            raise CardsFileError([f"defined twice: {', '.join(clash)}"])
        return CardRegistry({**self.cards, **other.cards}, {**self.features, **other.features}, self.missing)


@lru_cache(maxsize=1)
def _builtin() -> CardRegistry:
    return CardRegistry.from_file(CARDS_FILE)


def _read_entry(kind: str, name: Any, entry: Any, target: dict, errors: list[str]) -> None:
    where = f"{kind}.{name}"
    if not isinstance(name, str) or not TYPE_NAME_RE.fullmatch(name):
        errors.append(f"{where}: a type name is lower case letters, digits and '-', starting with a letter")
        return
    if not isinstance(entry, dict):
        errors.append(f"{where}: must be an object")
        return
    allowed = {"title", "description", "schema"} | ({"attributes"} if kind == "cards" else set())
    for key in entry:
        if key not in allowed:
            errors.append(f"{where}.{key}: unknown key")
    for key in ("title", "description"):
        if key in entry and not (isinstance(entry[key], str) and len(entry[key]) <= 500):
            errors.append(f"{where}.{key}: must be a string of at most 500 characters")
    if "schema" not in entry:
        errors.append(f"{where}: 'schema' is missing")
        return
    schema = entry["schema"]
    problems = vet_schema(
        schema, f"{where}.schema", extra_properties=frozenset(COMMON_PROPERTIES) if kind == "cards" else frozenset()
    )
    if not problems and schema.get("type") != "object":
        problems.append(f"{where}.schema: must be an object schema")
    if kind == "cards" and not problems:
        reserved = sorted((set(schema.get("properties", {})) & set(COMMON_PROPERTIES)) - REDECLARABLE_COMMON)
        if reserved:
            problems.append(f"{where}.schema: '{', '.join(reserved)}' is a common card key and cannot be redeclared")
    attributes = entry.get("attributes", [])
    if kind == "cards" and not (
        isinstance(attributes, list) and all(isinstance(a, str) and _ATTR_RE.fullmatch(a) for a in attributes)
    ):
        problems.append(f"{where}.attributes: must be a list of attribute names")
    errors.extend(problems)
    if problems:
        return
    title = entry.get("title", name)
    description = entry.get("description", "")
    if kind == "cards":
        target[name] = CardType(
            name,
            title,
            description,
            schema,
            tuple(attributes),
            config_schema=_config_schema(schema),
            control=schema_allows_control(schema),
        )
    else:
        target[name] = FeatureType(name, title, description, schema)
