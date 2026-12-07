"""Turning the files of a source into stored, validated documents.

``ingest`` is the one step every source type shares: it takes
``{file name: text}`` (plus per-file read problems), validates each document with
the format library and writes the outcome:

* valid and new/changed → a new revision,
* invalid → the last valid revision stays; only the error (issues with path,
  line, column) and the hash of the rejected text are recorded, so an unchanged
  broken file costs nothing on the next poll,
* a file that disappeared → its document is removed (reported, logged).

Everything here is blocking (YAML parsing of a 128 KiB file can take over a
second): call ``ingest`` through ``asyncio.to_thread``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from core.api import get_logger

from ..model.access_doc import validate_access_text
from ..model.card_schema import CardRegistry
from ..model.dashboard import validate_dashboard_text
from ..model.issues import Issue, leveled
from ..model.migration import LEGACY_KIND, content_hash
from ..model.sources import document_kind
from . import repository

log = get_logger("Plugin:ExtendedDashboards:Ingest")


@dataclass
class SyncReport:
    """What one sync did; ``changed`` says whether the stored documents differ now."""

    source: str
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    rejected: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    # A stored error appeared, changed or went away.
    rejected_changed: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.removed or self.rejected_changed)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "created": self.created,
            "updated": self.updated,
            "unchanged": len(self.unchanged),
            "removed": self.removed,
            "rejected": {path: leveled(issues) for path, issues in self.rejected.items()},
            "notes": self.notes,
            "changed": self.changed,
        }


def validate_text(path: str, text: str, registry: CardRegistry) -> tuple[str | None, list[Issue], Any]:
    """``(dashboard_id, errors, model)`` for the document at ``path``."""
    if document_kind(path) == "access":
        result = validate_access_text(text)
        return None, list(result.errors), result.model
    outcome = validate_dashboard_text(text, registry)
    return (outcome.model.id if outcome.model else None), list(outcome.errors), outcome.model


def validate_full(path: str, text: str, registry: CardRegistry) -> tuple[str | None, list[Issue], list[Issue], Any]:
    """Like ``validate_text``, plus the validator's warnings: ``(dashboard_id, errors, warnings, model)``."""
    if document_kind(path) == "access":
        result = validate_access_text(text)
        return None, list(result.errors), list(result.warnings), result.model
    outcome = validate_dashboard_text(text, registry)
    return (outcome.model.id if outcome.model else None), list(outcome.errors), list(outcome.warnings), outcome.model


def issues_json(errors: list[Issue]) -> list[dict[str, Any]]:
    return [issue.as_dict() for issue in errors]


def ingest(
    source: str,
    files: Mapping[str, str],
    *,
    registry: CardRegistry,
    file_errors: Mapping[str, str] | None = None,
    updated_by: str = "",
    updated_by_for: Mapping[str, str] | None = None,
) -> SyncReport:
    """Store the outcome for every file of ``source`` and remove what is gone.

    ``file_errors`` are files that could not be read (too large, a link, bad
    encoding): they count as present — the document is not removed — and get an
    error like an invalid one. ``updated_by_for`` names the author of single
    paths (a save through the editor); everyone else is ``updated_by``.
    """
    file_errors = file_errors or {}
    updated_by_for = updated_by_for or {}
    report = SyncReport(source)
    existing = {d["path"]: d for d in repository.list_documents(source=source) if d["kind"] != LEGACY_KIND}

    for path in sorted(set(files) | set(file_errors)):
        kind = document_kind(path)
        stored = existing.get(path)
        if path in file_errors:
            issues = [
                {
                    "path": "",
                    "line": None,
                    "column": None,
                    "message": f"the file {file_errors[path]}",
                    "code": "unreadable",
                }
            ]
            if repository.record_document_error(source, path, kind=kind, issues=issues, rejected_hash="unreadable"):
                report.rejected_changed = True
                log.warning(f"Source '{source}': {path} rejected - {file_errors[path]}")
            report.rejected[path] = issues
            continue

        text = files[path]
        digest = content_hash(text)
        if stored is not None and stored["revision"] > 0 and stored["content_hash"] == digest:
            if stored["error"]:  # the file went back to the stored valid text
                repository.upsert_document(
                    source,
                    path,
                    kind=kind,
                    content=text,
                    updated_by=stored["updated_by"],
                    dashboard_id=stored["dashboard_id"],
                )
                report.rejected_changed = True
            report.unchanged.append(path)
            continue
        if stored is not None and stored["error"] and stored["error_hash"] == digest:
            report.rejected[path] = stored["error"]  # already reported; do not validate again
            continue

        dashboard_id, errors, _model = validate_text(path, text, registry)
        if errors:
            issues = issues_json(errors)
            if repository.record_document_error(source, path, kind=kind, issues=issues, rejected_hash=digest):
                report.rejected_changed = True
                log.warning(f"Source '{source}': {path} rejected - {len(issues)} problem(s)")
            report.rejected[path] = issues
            continue
        result = repository.upsert_document(
            source,
            path,
            kind=kind,
            content=text,
            updated_by=updated_by_for.get(path, updated_by),
            dashboard_id=dashboard_id,
        )
        if result["changed"]:
            (report.updated if stored is not None and stored["revision"] > 0 else report.created).append(path)
        else:
            report.unchanged.append(path)

    gone = sorted(set(existing) - set(files) - set(file_errors))
    if gone and not files and not file_errors:
        # Possibly an unmounted share or a half-synced checkout: deleting every
        # dashboard of a source is never an implicit result. Delete explicitly.
        report.notes.append(
            f"the source is empty; kept its {len(gone)} stored document(s) - delete them explicitly if they are gone"
        )
        log.warning(f"Source '{source}': empty, not removing {len(gone)} document(s)")
        gone = []
    for path in gone:
        if repository.delete_document(source, path):
            report.removed.append(path)
            log.info(f"Source '{source}': {path} is gone from the source - document removed")
    return report
