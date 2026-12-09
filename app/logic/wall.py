"""The old wall configuration as a dashboard document (CONTRACTS §9).

Installations that ran the old wall view hold its configuration as the document
``local/wall.legacy.yaml`` (kind ``legacy``). At the first start that finds it
without a dashboard ``wall``, it is converted once into ``local/wall.yaml``
(kind ``dashboard``, author "migration"). From then on ``wall.yaml`` is an
ordinary document; the legacy one is no longer read, served or written - it
stays until an operator deletes it in the management page.

A failed conversion never blocks the plugin start; the reason is kept in
``Meta`` and shown by ``/status``.
"""

from __future__ import annotations

from typing import Any

from core.api import get_logger

from ..model.card_schema import CardRegistry
from ..model.legacy_convert import LEGACY_DASHBOARD_ID, convert_legacy
from ..model.migration import LEGACY_PATH, LEGACY_SOURCE
from . import repository
from .ingest import validate_text

log = get_logger("Plugin:ExtendedDashboards:Wall")

WALL_PATH = "wall.yaml"
DONE_KEY = "wall_takeover_checked"
ERROR_KEY = "wall_derive_error"
MIGRATION_USER = "migration"


def derive_from_legacy(registry: CardRegistry, *, updated_by: str = MIGRATION_USER) -> dict[str, Any]:
    """Convert the stored legacy document and store ``wall.yaml``.

    Returns ``{"ok": bool, "changed": bool, "error": str | None}``; never raises.
    """
    legacy = repository.get_document(LEGACY_SOURCE, LEGACY_PATH)
    if legacy is None:
        return {"ok": False, "changed": False, "error": "there is no legacy wall configuration"}
    try:
        text, _report = convert_legacy(legacy["content"], registry)
        dashboard_id, errors, _model = validate_text(WALL_PATH, text, registry)
        if errors:
            raise ValueError(f"the converted document is not valid: {errors[0]}")
        stored = repository.upsert_document(
            LEGACY_SOURCE,
            WALL_PATH,
            kind="dashboard",
            content=text,
            updated_by=updated_by,
            dashboard_id=dashboard_id or LEGACY_DASHBOARD_ID,
        )
    except Exception as exc:
        message = f"{type(exc).__name__}: {str(exc)[:300]}"
        log.error(f"Wall dashboard: converting the legacy configuration failed - {message}")
        repository.set_meta(ERROR_KEY, message)
        return {"ok": False, "changed": False, "error": message}
    repository.delete_meta(ERROR_KEY)
    return {"ok": True, "changed": bool(stored["changed"]), "error": None}


def takeover(registry: CardRegistry) -> dict[str, Any]:
    """First start: create ``wall.yaml`` from the legacy document if no dashboard ``wall`` exists.

    Done once (``wall_takeover_checked``): an operator who deleted ``wall.yaml``
    later does not get it back. A failed conversion is retried on the next start.
    """
    if repository.get_meta(DONE_KEY) is not None:
        return {"ok": True, "changed": False, "error": None, "skipped": True}
    if repository.get_document(LEGACY_SOURCE, LEGACY_PATH) is None:
        return {"ok": True, "changed": False, "error": None, "skipped": True}  # nothing to take over yet
    if LEGACY_DASHBOARD_ID in repository.list_dashboard_ids():
        repository.set_meta(DONE_KEY, "existing")
        return {"ok": True, "changed": False, "error": None, "skipped": True}
    result = derive_from_legacy(registry)
    if result["ok"]:
        repository.set_meta(DONE_KEY, "converted")
        log.info("Wall dashboard: converted the legacy configuration into local/wall.yaml")
    return result
