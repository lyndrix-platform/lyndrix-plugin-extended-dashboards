"""Rights per dashboard: who may see and who may switch what (``decisions``),
and later the permissions and roles registered with the core.

A library without state of its own; nothing here touches the service, the
router or the UI. See ``docs/rechte.md``.
"""

from .decisions import (
    ERROR_CODES,
    FORBIDDEN,
    MANAGE,
    NOT_FOUND,
    PLUGIN_ID,
    READ,
    WRITE,
    AccessDenied,
    Checker,
    ConnectorGrant,
    ControlGrant,
    Grant,
    decide,
    grant_etag,
    require_control,
    require_entity,
    require_feature_control,
    require_view,
    require_visible,
    restrict_document,
    split_entity,
    visible_dashboards,
)

# TODO(agent): H2b wires this in — decide() per request in the dashboard routes.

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
