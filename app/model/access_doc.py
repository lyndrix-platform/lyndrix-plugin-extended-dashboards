"""``access.yaml``: the permissions and roles a source declares.

    permissions:
      - { id: dash.technik.view, label: Technik ansehen }
    roles:
      - id: technik
        label: Technik
        permissions: [dash.technik.view]
        auto_map_groups: []

The host reports both to the core at run time, where the core prefixes the ids
with ``plugin:<plugin id>:``. This module only reads and checks the document;
registering it is a later package's job. Groups and who gets which role stay in
the core's user management.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .card_schema import validate_against_schema
from .dashboard import DashboardModel
from .ids import PERMISSION_ID_RE
from .issues import Issue, Issues, Path, Positions, ValidationResult
from .yaml_source import DEFAULT_MAX_BYTES, parse_yaml

MAX_PERMISSIONS = 200
MAX_ROLES = 50
MAX_GROUPS_PER_ROLE = 10
MAX_LABEL = 100
MAX_DESCRIPTION = 500

_ID = {"type": "string", "pattern": PERMISSION_ID_RE.pattern}
_LABEL = {"type": "string", "minLength": 1, "maxLength": MAX_LABEL}
_DESCRIPTION = {"type": "string", "maxLength": MAX_DESCRIPTION}

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "permissions": {"type": "array", "maxItems": MAX_PERMISSIONS, "items": {"$ref": "#/$defs/permission"}},
        "roles": {"type": "array", "maxItems": MAX_ROLES, "items": {"$ref": "#/$defs/role"}},
    },
    "additionalProperties": False,
    "$defs": {
        "permission": {
            "type": "object",
            "properties": {"id": _ID, "label": _LABEL, "description": _DESCRIPTION},
            "required": ["id", "label"],
            "additionalProperties": False,
        },
        "role": {
            "type": "object",
            "properties": {
                "id": _ID,
                "label": _LABEL,
                "description": _DESCRIPTION,
                "permissions": {"type": "array", "maxItems": MAX_PERMISSIONS, "items": _ID},
                "auto_map_groups": {
                    "type": "array",
                    "maxItems": MAX_GROUPS_PER_ROLE,
                    "items": {"type": "string", "minLength": 1, "maxLength": MAX_LABEL},
                },
            },
            "required": ["id", "label", "permissions"],
            "additionalProperties": False,
        },
    },
}


@dataclass(frozen=True)
class PermissionDecl:
    id: str
    label: str
    description: str | None = None


@dataclass(frozen=True)
class RoleDecl:
    id: str
    label: str
    permissions: tuple[str, ...]
    auto_map_groups: tuple[str, ...] = ()
    description: str | None = None


@dataclass(frozen=True)
class AccessModel:
    permissions: tuple[PermissionDecl, ...]
    roles: tuple[RoleDecl, ...]

    @property
    def permission_ids(self) -> frozenset[str]:
        return frozenset(p.id for p in self.permissions)


def validate_access_text(text: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> ValidationResult[AccessModel]:
    parsed = parse_yaml(text, max_bytes=max_bytes)
    if not parsed.readable:
        return ValidationResult(errors=list(parsed.errors))
    result = validate_access_data(parsed.data, parsed.positions)
    if parsed.errors:
        return ValidationResult(errors=[*parsed.errors, *result.errors])
    return result


def validate_access_data(data: Any, positions: Positions | None = None) -> ValidationResult[AccessModel]:
    issues = Issues(positions)
    if not isinstance(data, dict):
        issues.add((), "access.yaml must be a mapping with 'permissions' and/or 'roles'", "type")
        return ValidationResult(errors=issues.result())
    validate_against_schema(_SCHEMA, data, issues)

    permissions: list[PermissionDecl] = []
    # The schema check above reports wrong types; the loops below must still
    # never iterate over them (``permissions: 5`` would raise).
    for index, entry in enumerate(_list(data.get("permissions"))):
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and isinstance(entry.get("label"), str):
            permissions.append(PermissionDecl(entry["id"], entry["label"], entry.get("description")))
            _unique(issues, [p.id for p in permissions[:-1]], entry["id"], ("permissions", index, "id"), "permission")
    declared = {p.id for p in permissions}

    roles: list[RoleDecl] = []
    for index, entry in enumerate(_list(data.get("roles"))):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        listed = entry.get("permissions")
        groups = _list(entry.get("auto_map_groups"))
        if not isinstance(listed, list) or not isinstance(entry.get("label"), str):
            continue
        _unique(issues, [r.id for r in roles], entry["id"], ("roles", index, "id"), "role")
        for position, permission in enumerate(listed):
            if isinstance(permission, str) and permission not in declared:
                issues.add(
                    ("roles", index, "permissions", position),
                    f"role '{entry['id']}' lists '{permission}', which this document does not declare",
                    "reference",
                )
        roles.append(
            RoleDecl(
                entry["id"],
                entry["label"],
                tuple(p for p in listed if isinstance(p, str)),
                tuple(g for g in groups if isinstance(g, str)),
                entry.get("description"),
            )
        )
    errors = issues.result()
    return ValidationResult(errors=errors, model=None if errors else AccessModel(tuple(permissions), tuple(roles)))


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _unique(issues: Issues, earlier: list[str], new: str, path: Path, what: str) -> None:
    if new in earlier:
        issues.add(path, f"{what} id '{new}' is declared twice", "duplicate")


def undeclared_permissions(dashboards: Iterable[DashboardModel], declared: Iterable[str]) -> list[Issue]:
    """Permissions that dashboards reference (``access.view`` / ``access.control``
    on the dashboard and on views) but no access document declares. A warning,
    not an error: the core may know the permission from somewhere else, and a
    dashboard is usable meanwhile only by users who hold it."""
    known = set(declared)
    warnings = []
    for dashboard in dashboards:
        for ref in dashboard.permission_refs:
            if ref.permission not in known:
                warnings.append(
                    Issue(
                        ref.path,
                        f"dashboard '{dashboard.id}' uses the permission '{ref.permission}', "
                        "which no access.yaml declares",
                        "permission_undeclared",
                        ref.line,
                        ref.column,
                    )
                )
    return warnings
