"""The wall dashboard as a dashboard document (CONTRACTS §9).

The legacy configuration (``local/wall.legacy.yaml``) is what today's UI still
edits. At the first start after the takeover it is converted once into
``local/wall.yaml`` (kind ``dashboard``, author "migration"), and while the
``wall_derived_from_legacy`` flag stands every successful save of the legacy
document regenerates ``wall.yaml``. Saving ``wall.yaml`` through the editor
clears the flag: from then on the new document is the truth and the legacy one
is left alone.

A failed conversion never blocks a legacy save or the plugin start; the reason
is kept in ``Meta`` and shown by ``/status``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.api import get_logger

from ..model.card_schema import CardRegistry
from ..model.legacy_convert import LEGACY_DASHBOARD_ID, convert_legacy
from ..model.migration import LEGACY_PATH, LEGACY_SOURCE
from . import repository
from .ingest import validate_text

log = get_logger("Plugin:ExtendedDashboards:Wall")

WALL_PATH = "wall.yaml"
FLAG_KEY = "wall_derived_from_legacy"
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
        repository.set_meta(FLAG_KEY, "1")
        repository.set_meta(DONE_KEY, "converted")
        log.info("Wall dashboard: converted the legacy configuration into local/wall.yaml")
    return result


def clear_flag() -> None:
    """``wall.yaml`` was saved by hand: the legacy document is no longer its source."""
    if repository.get_meta(FLAG_KEY) is not None:
        repository.delete_meta(FLAG_KEY)
        log.info("Wall dashboard: local/wall.yaml was edited - the legacy configuration no longer feeds it")


def is_derived() -> bool:
    return repository.get_meta(FLAG_KEY) is not None


def make_legacy_hook(
    registry_provider: Callable[[], CardRegistry], on_changed: Callable[[str], None]
) -> Callable[[dict[str, Any]], None]:
    """The hook ``repository.save_config_doc`` calls after the legacy document changed."""

    def hook(doc: dict[str, Any]) -> None:
        if not is_derived():
            return
        result = derive_from_legacy(registry_provider(), updated_by=doc.get("updated_by") or "legacy")
        if result["changed"]:
            on_changed(LEGACY_SOURCE)

    return hook
