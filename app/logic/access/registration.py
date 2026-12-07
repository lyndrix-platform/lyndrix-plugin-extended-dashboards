"""Permissions and roles the host registers with the core at run time.

``build_plan`` turns the access documents of all sources plus the dashboards
into the two lists for ``ctx.register_permissions`` / ``ctx.register_roles``
(core 1.13, plugin API 1.15). Everything the core would refuse is dropped here
first, entry by entry and with a ``Problem``, because one bad entry makes the
core refuse the whole call — and a refused call must never be what decides who
keeps which rights.

Precedence is source order, then document order: the first declaration of an
id claims it, later ones are reported and never merged — even when the first
one turns out unusable (then the id stays unregistered). A role may only list
permissions its own source declared and that survived; a role cannot reach a
permission another source owns.

Output lists are sorted by id, so an unchanged catalog always yields the same
lists and the same ``fingerprint``.

``apply`` registers a plan in three steps so that at no moment does one of
this plugin's roles list a permission that is not (still or already)
registered — see ``apply`` for the reasoning.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ...model.access_doc import AccessModel
from ...model.dashboard import DashboardModel
from .decisions import LOCAL_ID_RE, PLUGIN_ID

# The core's limits (core runtime_definitions.py); checked here before the call.
MAX_PERMISSIONS = 200
MAX_ROLES = 50
MAX_ROLE_PERMISSIONS = 200
MAX_AUTO_MAP_GROUPS = 10
MAX_LABEL = 100
MAX_DESCRIPTION = 500
MAX_GROUP_NAME = 100
MAX_ROLE_ID = 150

# Source types whose access documents may hand roles to groups automatically.
# ``git`` and ``path`` only when the source is flagged by an administrator.
GROUP_MAPPING_TYPES = frozenset({"db"})
FLAGGABLE_TYPES = frozenset({"git", "path"})

PROBLEM_CODES = frozenset(
    {
        "invalid_id",
        "reserved_permission",
        "reserved_role",
        "permission_conflict",
        "role_conflict",
        "invalid_label",
        "invalid_description",
        "too_many_permissions",
        "too_many_roles",
        "role_id_too_long",
        "role_permission_dropped",
        "role_too_many_permissions",
        "group_mapping_not_allowed",
        "invalid_group",
        "too_many_groups",
        "permission_auto_declared",
        "source_without_model",
    }
)


@dataclass(frozen=True)
class AccessSource:
    """One source's access document, in the order sources take precedence."""

    name: str
    type: str  # "db" | "git" | "path"
    model: AccessModel | None
    # Only for ``git`` / ``path``: an administrator allowed this source's
    # ``auto_map_groups``. ``db`` sources always may; unknown types never.
    allow_group_mapping: bool = False

    @property
    def may_map_groups(self) -> bool:
        if self.type in GROUP_MAPPING_TYPES:
            return True
        return self.type in FLAGGABLE_TYPES and self.allow_group_mapping is True


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    source: str | None = None
    id: str | None = None
    level: str = "warning"  # "warning" | "info"

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "source": self.source, "id": self.id, "level": self.level}


@dataclass(frozen=True)
class PermissionEntry:
    id: str
    label: str
    description: str
    # Name of the declaring source; ``None`` for an auto-declared permission.
    source: str | None

    @property
    def auto(self) -> bool:
        return self.source is None

    def as_core(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "description": self.description}


@dataclass(frozen=True)
class RoleEntry:
    id: str
    label: str
    description: str
    permissions: tuple[str, ...]  # sorted local ids
    auto_map_groups: tuple[str, ...]  # sorted
    source: str

    def as_core(self, keep: frozenset[str] | None = None) -> dict[str, Any]:
        permissions = [p for p in self.permissions if keep is None or p in keep]
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "permissions": permissions,
            "auto_map_groups": list(self.auto_map_groups),
        }


@dataclass(frozen=True)
class RegistrationPlan:
    permissions: tuple[PermissionEntry, ...]  # sorted by id
    roles: tuple[RoleEntry, ...]  # sorted by id
    problems: tuple[Problem, ...] = ()
    fingerprint: str = field(default="")

    @property
    def permission_ids(self) -> frozenset[str]:
        return frozenset(p.id for p in self.permissions)

    def permission_list(self) -> list[dict[str, Any]]:
        """The argument for ``ctx.register_permissions``."""
        return [p.as_core() for p in self.permissions]

    def role_list(self, keep: frozenset[str] | None = None) -> list[dict[str, Any]]:
        """The argument for ``ctx.register_roles``; ``keep`` limits every role
        to these permission ids (used by ``apply`` for the interim step)."""
        return [r.as_core(keep) for r in self.roles]


EMPTY_PLAN = RegistrationPlan((), (), (), "")


# ── Text rules, mirroring the core ───────────────────────────────────────────


def _label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > MAX_LABEL or not value.isprintable():
        return None
    return value


def _description(value: Any) -> str | None:
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if len(value) > MAX_DESCRIPTION or any(not ch.isprintable() and ch not in "\n\t" for ch in value):
        return None
    return value


def _group(value: Any) -> str | None:
    ok = (
        isinstance(value, str)
        and value
        and value == value.strip()
        and len(value) <= MAX_GROUP_NAME
        and value.isprintable()
    )
    return value if ok else None


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and LOCAL_ID_RE.fullmatch(value) is not None


def _printable(text: str) -> str:
    """Control characters become spaces, runs of whitespace one space."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


def _shorten(text: str, limit: int = MAX_LABEL) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _auto_label(dashboard: str, view: str | None, verb: str, fallback: str) -> str:
    """``"Technik ansehen"`` / ``"Technik – Admin schalten"``. Both titles are
    shortened so the verb always fits into the core's 100 characters."""
    title = _printable(dashboard)
    if view and _printable(view):
        title = f"{title} – {_printable(view)}"
    suffix = f" {verb}"
    label = f"{_shorten(title, MAX_LABEL - len(suffix))}{suffix}".strip()
    return label if _label(label) else fallback


def _references(dashboard: DashboardModel) -> list[tuple[str, str, str]]:
    """``(permission, label, where)`` in document order: dashboard view, dashboard
    control, then per view its view and control permission."""
    refs = []
    for key, value, verb in (
        ("view", dashboard.access_view, "ansehen"),
        ("control", dashboard.access_control, "schalten"),
    ):
        if value is not None:
            refs.append((value, _auto_label(dashboard.title, None, verb, value), f"access.{key}"))
    for view in dashboard.views:
        for key, value, verb in (("view", view.access_view, "ansehen"), ("control", view.access_control, "schalten")):
            if value is not None:
                refs.append(
                    (value, _auto_label(dashboard.title, view.title, verb, value), f"views.{view.id}.access.{key}")
                )
    return refs


# ── Plan ─────────────────────────────────────────────────────────────────────


def reserved_from_manifest(manifest: Any) -> tuple[frozenset[str], frozenset[str]]:
    """The local ids a runtime entry may not take: the manifest's
    ``custom_permissions`` and ``roles`` (a runtime entry with such an id would
    be shadowed by the manifest entry in the core)."""

    return _ids(_part(manifest, "custom_permissions")), _ids(_part(manifest, "roles"))


def _part(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)


def _ids(items: Any) -> frozenset[str]:
    return frozenset(value for item in items or () if isinstance(value := _part(item, "id"), str))


def build_plan(
    sources: Iterable[AccessSource],
    dashboards: Iterable[DashboardModel | None],
    *,
    reserved_permissions: Iterable[str] = (),
    reserved_roles: Iterable[str] = (),
    plugin_id: str = PLUGIN_ID,
) -> RegistrationPlan:
    """Build what to register. Never raises; every dropped entry is a
    ``Problem``. Pass ``sources`` in precedence order."""
    reserved_p = frozenset(reserved_permissions)
    reserved_r = frozenset(reserved_roles)
    problems: list[Problem] = []
    sources = list(sources)

    # Permissions: declared ones in precedence order, then auto-declared ones.
    claimed: dict[str, str | None] = {}  # id → claiming source (None = a dashboard)
    ordered: list[tuple[PermissionEntry, int]] = []  # with the source index (-1 = auto)
    for index, source in enumerate(sources):
        if source.model is None:
            problems.append(
                Problem("source_without_model", "the access document has errors; nothing is used from it", source.name)
            )
            continue
        for decl in source.model.permissions:
            entry = _permission(decl, source.name, claimed, reserved_p, problems)
            if entry is not None:
                ordered.append((entry, index))

    for dashboard in sorted((d for d in dashboards if isinstance(d, DashboardModel)), key=lambda d: d.id):
        for permission, label, where in _references(dashboard):
            if permission in claimed or permission in reserved_p:
                continue  # declared, or an existing manifest permission
            claimed[permission] = None
            if not _valid_id(permission):
                problems.append(Problem("invalid_id", f"'{permission}' is not a valid permission id", id=permission))
                continue
            description = f"Automatisch angelegt für das Dashboard '{dashboard.id}' ({where})."
            ordered.append((PermissionEntry(permission, label, description, None), -1))
            problems.append(
                Problem(
                    "permission_auto_declared",
                    f"dashboard '{dashboard.id}' uses '{permission}' ({where}), which no access document declares; "
                    f"registered as '{label}'",
                    id=permission,
                    level="info",
                )
            )

    if len(ordered) > MAX_PERMISSIONS:
        for entry, _ in ordered[MAX_PERMISSIONS:]:
            problems.append(
                Problem(
                    "too_many_permissions",
                    f"more than {MAX_PERMISSIONS} permissions; '{entry.id}' is not registered",
                    entry.source,
                    entry.id,
                )
            )
        ordered = ordered[:MAX_PERMISSIONS]
    owner = {entry.id: index for entry, index in ordered}

    # Roles.
    claimed_roles: dict[str, str] = {}
    roles: list[RoleEntry] = []
    for index, source in enumerate(sources):
        if source.model is None:
            continue
        for decl in source.model.roles:
            role = _role(decl, source, index, plugin_id, owner, claimed_roles, reserved_r, problems)
            if role is not None:
                roles.append(role)
    if len(roles) > MAX_ROLES:
        for role in roles[MAX_ROLES:]:
            problems.append(
                Problem(
                    "too_many_roles",
                    f"more than {MAX_ROLES} roles; '{role.id}' is not registered",
                    role.source,
                    role.id,
                )
            )
        roles = roles[:MAX_ROLES]

    permissions = tuple(sorted((entry for entry, _ in ordered), key=lambda p: p.id))
    roles_sorted = tuple(sorted(roles, key=lambda r: r.id))
    plan = RegistrationPlan(permissions, roles_sorted, tuple(problems))
    return RegistrationPlan(permissions, roles_sorted, tuple(problems), _fingerprint(plan))


def _permission(
    decl: Any, source: str, claimed: dict[str, str | None], reserved: frozenset[str], problems: list[Problem]
) -> PermissionEntry | None:
    pid = getattr(decl, "id", None)
    if not _valid_id(pid):
        problems.append(Problem("invalid_id", f"'{pid}' is not a valid permission id", source, str(pid)))
        return None
    if pid in reserved:
        problems.append(
            Problem(
                "reserved_permission",
                f"'{pid}' is a permission of the plugin itself and cannot be declared",
                source,
                pid,
            )
        )
        return None
    if pid in claimed:
        first = claimed[pid]
        problems.append(
            Problem(
                "permission_conflict", f"'{pid}' is already declared by source '{first}'; ignored here", source, pid
            )
        )
        return None
    claimed[pid] = source
    label = _label(getattr(decl, "label", None))
    if label is None:
        problems.append(
            Problem("invalid_label", f"label of '{pid}' must be 1–{MAX_LABEL} printable characters", source, pid)
        )
        return None
    description = _description(getattr(decl, "description", None))
    if description is None:
        problems.append(
            Problem(
                "invalid_description",
                f"description of '{pid}' must be at most {MAX_DESCRIPTION} characters without control characters",
                source,
                pid,
            )
        )
        return None
    return PermissionEntry(pid, label, description, source)


def _role(
    decl: Any,
    source: AccessSource,
    index: int,
    plugin_id: str,
    owner: dict[str, int],
    claimed: dict[str, str],
    reserved: frozenset[str],
    problems: list[Problem],
) -> RoleEntry | None:
    name = source.name
    rid = getattr(decl, "id", None)
    if not _valid_id(rid):
        problems.append(Problem("invalid_id", f"'{rid}' is not a valid role id", name, str(rid)))
        return None
    if rid in reserved:
        problems.append(
            Problem("reserved_role", f"'{rid}' is a role of the plugin itself and cannot be declared", name, rid)
        )
        return None
    if rid in claimed:
        problems.append(
            Problem("role_conflict", f"role '{rid}' is already declared by source '{claimed[rid]}'", name, rid)
        )
        return None
    claimed[rid] = name
    if len(f"role:{plugin_id}:{rid}") > MAX_ROLE_ID:
        problems.append(Problem("role_id_too_long", f"role id '{rid}' is too long for the core", name, rid))
        return None
    label = _label(getattr(decl, "label", None))
    if label is None:
        problems.append(
            Problem("invalid_label", f"label of role '{rid}' must be 1–{MAX_LABEL} printable characters", name, rid)
        )
        return None
    description = _description(getattr(decl, "description", None))
    if description is None:
        problems.append(
            Problem(
                "invalid_description",
                f"description of role '{rid}' must be at most {MAX_DESCRIPTION} characters without control characters",
                name,
                rid,
            )
        )
        return None

    permissions: list[str] = []
    for permission in dict.fromkeys(getattr(decl, "permissions", ()) or ()):
        if owner.get(permission) != index:
            problems.append(
                Problem(
                    "role_permission_dropped",
                    f"role '{rid}' lists '{permission}', which this source does not register; left out of the role",
                    name,
                    rid,
                )
            )
            continue
        permissions.append(permission)
    if len(permissions) > MAX_ROLE_PERMISSIONS:  # cannot happen while MAX_PERMISSIONS bounds the total
        problems.append(
            Problem("role_too_many_permissions", f"role '{rid}' keeps its first {MAX_ROLE_PERMISSIONS}", name, rid)
        )
        permissions = permissions[:MAX_ROLE_PERMISSIONS]

    groups: list[str] = []
    wanted = list(getattr(decl, "auto_map_groups", ()) or ())
    if wanted and not source.may_map_groups:
        problems.append(
            Problem(
                "group_mapping_not_allowed",
                f"role '{rid}' names auto_map_groups, but source '{name}' ({source.type}) may not map groups; "
                "the role is registered without them",
                name,
                rid,
            )
        )
        wanted = []
    for value in dict.fromkeys(wanted):
        group = _group(value)
        if group is None:
            problems.append(Problem("invalid_group", f"role '{rid}': '{value}' is not a valid group name", name, rid))
            continue
        if len(groups) == MAX_AUTO_MAP_GROUPS:
            problems.append(
                Problem("too_many_groups", f"role '{rid}' maps at most {MAX_AUTO_MAP_GROUPS} groups", name, rid)
            )
            break
        groups.append(group)
    return RoleEntry(rid, label, description, tuple(sorted(permissions)), tuple(sorted(groups)), name)


def _fingerprint(plan: RegistrationPlan) -> str:
    canonical = json.dumps(
        {"permissions": plan.permission_list(), "roles": plan.role_list()},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ── Apply ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ApplyResult:
    # "registered" | "unchanged" | "unsupported" | "failed"
    status: str
    permissions: int = 0
    roles: int = 0
    # Which step failed and the core's message, for the log; None on success.
    error: str | None = None


def apply(ctx: Any, plan: RegistrationPlan, *, previous: RegistrationPlan | None = None) -> ApplyResult:
    """Register ``plan`` with the core. Never raises.

    ``previous`` is the plan last registered successfully *on this ctx*
    (``None`` when unknown — after setup the core holds nothing for us).

    Order — no role of ours may list a permission that is not registered:

    1. roles = the new roles, limited to permissions in both the previous and
       the new plan (all registered right now);
    2. permissions = the new set (everything the step-1 roles list is in it);
    3. roles = the new roles in full.

    A failure stops the sequence and the state stays consistent and never
    grants more than the new plan intends: after step 1 fails the roles are
    cleared (``[]``); after step 2 or 3 fails the step-1 roles stay, a subset of
    the new roles. Registered-but-unreferenced permissions grant nothing by
    themselves. On a core without the API (older than plugin API 1.15) nothing
    is called and the result is ``unsupported``.
    """
    register_permissions = getattr(ctx, "register_permissions", None)
    register_roles = getattr(ctx, "register_roles", None)
    if not callable(register_permissions) or not callable(register_roles):
        return ApplyResult("unsupported")

    keep = plan.permission_ids & (previous.permission_ids if previous is not None else frozenset())
    try:
        register_roles(plan.role_list(keep))
    except Exception as exc:
        try:
            register_roles([])
        except Exception as clear_exc:
            return ApplyResult("failed", error=f"roles (interim): {exc}; clearing the roles failed too: {clear_exc}")
        return ApplyResult("failed", error=f"roles (interim): {exc}; roles cleared")
    try:
        permissions = register_permissions(plan.permission_list())
    except Exception as exc:
        return ApplyResult("failed", error=f"permissions: {exc}")
    try:
        roles = register_roles(plan.role_list())
    except Exception as exc:
        return ApplyResult("failed", permissions=_count(permissions), error=f"roles: {exc}")
    return ApplyResult("registered", _count(permissions), _count(roles))


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


class Registrar:
    """Remembers what was registered on which ctx, skips an unchanged plan and
    passes the right ``previous`` to ``apply``. One per plugin instance; the
    caller serialises calls (one event loop, no awaits inside)."""

    def __init__(self) -> None:
        self._ctx: Any = None
        self._applied: RegistrationPlan | None = None

    @property
    def fingerprint(self) -> str | None:
        return self._applied.fingerprint if self._applied is not None else None

    def apply(self, ctx: Any, plan: RegistrationPlan, *, force: bool = False) -> ApplyResult:
        same_ctx = ctx is self._ctx
        if not force and same_ctx and self._applied is not None and self._applied.fingerprint == plan.fingerprint:
            return ApplyResult("unchanged", len(plan.permissions), len(plan.roles))
        result = apply(ctx, plan, previous=self._applied if same_ctx else None)
        self._ctx = ctx
        # After a failure the core's state is a subset we cannot name: assume nothing.
        self._applied = plan if result.status == "registered" else None
        return result

    def forget(self) -> None:
        """Call when the ctx is disposed (teardown)."""
        self._ctx = None
        self._applied = None


__all__ = [
    "EMPTY_PLAN",
    "MAX_PERMISSIONS",
    "MAX_ROLES",
    "PROBLEM_CODES",
    "AccessSource",
    "ApplyResult",
    "PermissionEntry",
    "Problem",
    "Registrar",
    "RegistrationPlan",
    "RoleEntry",
    "apply",
    "build_plan",
    "reserved_from_manifest",
]
