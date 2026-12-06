"""The action parameter spec: how a connector declares what may be called.

``dash:hello`` carries ``actions: {domain: {action: {param: spec}}}``. A spec is
a small closed vocabulary — every type the built-in positive list
(``app/model/catalog.py``) needs, nothing that would let a parameter carry an
arbitrary structure::

    {"type": "int",    "min": 1, "max": 100, "required": false}
    {"type": "float",  "min": 0, "max": 10}
    {"type": "bool"}
    {"type": "string", "max_length": 64, "min_length": 1}
    {"type": "enum",   "options": ["eco", "comfort"]}
    {"type": "rgb"}                                     # [r, g, b], each 0–255

Numbers must declare ``min`` and ``max`` — an unbounded number is not a
parameter, it is a hole. Unknown keys or types make the whole ``hello``
invalid. A call is checked against the declaration and rebuilt from the
validated values; nothing from the request body is passed through.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from . import limits
from .sanitize import ProtocolError, has_control_chars, is_number

TYPES = frozenset({"int", "float", "bool", "string", "enum", "rgb"})
_KEYS_BY_TYPE: dict[str, frozenset[str]] = {
    "int": frozenset({"type", "required", "min", "max"}),
    "float": frozenset({"type", "required", "min", "max"}),
    "bool": frozenset({"type", "required"}),
    "string": frozenset({"type", "required", "min_length", "max_length"}),
    "enum": frozenset({"type", "required", "options"}),
    "rgb": frozenset({"type", "required"}),
}


class ParamError(ValueError):
    """A call's parameters do not match the declaration."""


@dataclass(frozen=True)
class ParamSpec:
    type: str
    required: bool = False
    min: float | None = None
    max: float | None = None
    min_length: int = 0
    max_length: int = 0
    options: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type, "required": self.required}
        if self.type in ("int", "float"):
            out.update(min=self.min, max=self.max)
        elif self.type == "string":
            out.update(min_length=self.min_length, max_length=self.max_length)
        elif self.type == "enum":
            out["options"] = list(self.options)
        return out


# domain → action → param → spec
ActionTable = Mapping[str, Mapping[str, Mapping[str, ParamSpec]]]


def parse_param_spec(raw: Any, *, where: str) -> ParamSpec:
    if not isinstance(raw, dict):
        raise ProtocolError(f"{where}: spec must be an object")
    kind = raw.get("type")
    if kind not in TYPES:
        raise ProtocolError(f"{where}: unknown type")
    unknown = set(raw) - _KEYS_BY_TYPE[kind]
    if unknown:
        raise ProtocolError(f"{where}: unknown spec key(s)")
    required = raw.get("required", False)
    if not isinstance(required, bool):
        raise ProtocolError(f"{where}: required must be a boolean")
    if kind in ("int", "float"):
        low, high = raw.get("min"), raw.get("max")
        if not is_number(low) or not is_number(high) or low > high:
            raise ProtocolError(f"{where}: numbers need finite min <= max")
        if kind == "int" and (float(low) != int(low) or float(high) != int(high)):
            raise ProtocolError(f"{where}: int bounds must be whole numbers")
        return ParamSpec(kind, required, min=float(low), max=float(high))
    if kind == "string":
        max_length = raw.get("max_length")
        min_length = raw.get("min_length", 0)
        for value in (max_length, min_length):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ProtocolError(f"{where}: string lengths must be integers")
        if not 0 <= min_length <= max_length <= limits.MAX_STRING_PARAM_LENGTH or max_length < 1:
            raise ProtocolError(f"{where}: need 0 <= min_length <= max_length <= {limits.MAX_STRING_PARAM_LENGTH}")
        return ParamSpec(kind, required, min_length=min_length, max_length=max_length)
    if kind == "enum":
        options = raw.get("options")
        if not isinstance(options, list) or not 1 <= len(options) <= limits.MAX_ENUM_OPTIONS:
            raise ProtocolError(f"{where}: enum needs 1–{limits.MAX_ENUM_OPTIONS} options")
        for option in options:
            if (
                not isinstance(option, str)
                or not 1 <= len(option) <= limits.MAX_ENUM_OPTION_LENGTH
                or has_control_chars(option)
            ):
                raise ProtocolError(f"{where}: enum options must be short strings")
        if len(set(options)) != len(options):
            raise ProtocolError(f"{where}: duplicate enum option")
        return ParamSpec(kind, required, options=tuple(options))
    return ParamSpec(kind, required)


def parse_actions(raw: Any, domains: frozenset[str]) -> dict[str, dict[str, dict[str, ParamSpec]]]:
    """Validate ``hello.actions``. Every domain must also be listed in
    ``hello.domains``."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > limits.MAX_DOMAINS:
        raise ProtocolError(f"actions must be an object with at most {limits.MAX_DOMAINS} domains")
    table: dict[str, dict[str, dict[str, ParamSpec]]] = {}
    for domain, actions in raw.items():
        if not isinstance(domain, str) or not limits.DOMAIN_RE.fullmatch(domain) or domain not in domains:
            raise ProtocolError("actions: domain malformed or not listed in domains")
        if not isinstance(actions, dict) or not 1 <= len(actions) <= limits.MAX_ACTIONS_PER_DOMAIN:
            raise ProtocolError(f"actions.{domain}: 1–{limits.MAX_ACTIONS_PER_DOMAIN} actions expected")
        table[domain] = {}
        for action, params in actions.items():
            if not isinstance(action, str) or not limits.NAME_RE.fullmatch(action):
                raise ProtocolError(f"actions.{domain}: malformed action name")
            if not isinstance(params, dict) or len(params) > limits.MAX_PARAMS_PER_ACTION:
                raise ProtocolError(f"actions.{domain}.{action}: at most {limits.MAX_PARAMS_PER_ACTION} parameters")
            specs: dict[str, ParamSpec] = {}
            for name, spec in params.items():
                if not isinstance(name, str) or not limits.NAME_RE.fullmatch(name):
                    raise ProtocolError(f"actions.{domain}.{action}: malformed parameter name")
                specs[name] = parse_param_spec(spec, where=f"actions.{domain}.{action}.{name}")
            table[domain][action] = specs
    return table


def validate_call(specs: Mapping[str, ParamSpec], data: Any) -> dict[str, Any]:
    """Check call data against the specs of one action and return a fresh
    dict built only from validated values. Raises ``ParamError``."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ParamError("parameters must be an object")
    unknown = [key for key in data if key not in specs]
    if unknown:
        shown = ", ".join(sorted(str(key)[:40] for key in unknown)[:5])
        raise ParamError(f"unknown parameter(s): {shown}")
    clean: dict[str, Any] = {}
    for name, spec in specs.items():
        if name in data:
            clean[name] = _coerce(name, spec, data[name])
        elif spec.required:
            raise ParamError(f"parameter '{name}' is required")
    return clean


def _coerce(name: str, spec: ParamSpec, value: Any) -> Any:
    if spec.type == "bool":
        if not isinstance(value, bool):
            raise ParamError(f"parameter '{name}' must be true or false")
        return value
    if spec.type == "string":
        if not isinstance(value, str) or not spec.min_length <= len(value) <= spec.max_length:
            raise ParamError(f"parameter '{name}' must be text of {spec.min_length}–{spec.max_length} characters")
        if has_control_chars(value):
            raise ParamError(f"parameter '{name}' contains control characters")
        return value
    if spec.type == "enum":
        if not isinstance(value, str) or value not in spec.options:
            raise ParamError(f"parameter '{name}' must be one of the declared options")
        return value
    if spec.type == "rgb":
        if (
            not isinstance(value, list)
            or len(value) != 3
            or any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 255 for v in value)
        ):
            raise ParamError(f"parameter '{name}' must be three integers 0–255")
        return [int(v) for v in value]
    if not is_number(value):
        raise ParamError(f"parameter '{name}' must be a number")
    assert spec.min is not None and spec.max is not None
    number: int | float
    if spec.type == "int":
        if isinstance(value, float) and not value.is_integer():
            raise ParamError(f"parameter '{name}' must be a whole number")
        number = int(value)
    else:
        number = float(value)
    if not spec.min <= number <= spec.max:
        raise ParamError(f"parameter '{name}' must be between {spec.min:g} and {spec.max:g}")
    return number
