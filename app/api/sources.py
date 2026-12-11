"""Routes for sources and documents (the editor's API).

Everything here needs ``config:manage``; the routes are included by
``build_plugin_router`` and follow its guard test. Errors always have the form
``{"error": {"code", "message", "issues"?}}``. Request bodies are read with a size
cap and parsed here (not by pydantic) so a malformed body gets that same form.

Secrets are write-only: the ``secret`` field of a source body — absent means
keep, ``null`` means delete — is never returned; sources only report
``has_secret``. Raw error texts from the git component can name accounts and
hosts, so they are shown to superadmins only.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from core.api import ApiIdentity, require_permission
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from ..logic import repository
from ..logic.sources import GIT_FAILED_MESSAGE, KEEP, SaveResult, SourceError, SourcesService, sources_service
from ..model.issues import leveled
from ..model.models import epoch
from ..model.sources import SourceConfigError, check_document_path, check_source_name

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"
PERM_MANAGE = f"plugin:{PLUGIN_ID}:config:manage"

MAX_SOURCE_BODY = 32 * 1024
MAX_DOCUMENT_BODY = 320 * 1024  # 128 KiB of text, JSON-escaped, plus the envelope

_GIT_DETAIL_PREFIXES = ("git:", "write check:")
_RESTRICTED = GIT_FAILED_MESSAGE


class _Reply(Exception):
    def __init__(self, status: int, code: str, message: str, issues: list[dict[str, Any]] | None = None, **extra: Any):
        self.status, self.code, self.message, self.issues, self.extra = status, code, message, issues, extra


def _error(
    status: int, code: str, message: str, issues: list[dict[str, Any]] | None = None, **extra: Any
) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    if issues:
        body["issues"] = leveled(issues)
    body.update(extra)
    return JSONResponse({"error": body}, status_code=status)


async def _read_body(request: Request, cap: int, *, empty_ok: bool = False) -> dict[str, Any]:
    """The JSON object in the body, read with a size cap. ``empty_ok``: an empty
    body counts as ``{}``."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        raise _Reply(413, "too_large", f"the request body may be at most {cap // 1024} KiB")
    chunks: list[bytes] = []
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > cap:
                raise _Reply(413, "too_large", f"the request body may be at most {cap // 1024} KiB")
            chunks.append(chunk)
    except ClientDisconnect:
        # The caller went away mid-upload; nobody reads the answer, and it is not worth a traceback in the log.
        raise _Reply(400, "invalid_body", "the client closed the connection before the body was complete") from None
    try:
        data = json.loads(b"".join(chunks) or (b"{}" if empty_ok else b"null"))
    except ValueError:
        raise _Reply(400, "invalid_body", "the request body is not valid JSON") from None
    if not isinstance(data, dict):
        raise _Reply(400, "invalid_body", "the request body must be a JSON object")
    return data


def _jsonable(value: Any) -> Any:
    """Timestamps go out as epoch seconds (naive UTC in the database), like everywhere in this API."""
    if isinstance(value, datetime):
        return epoch(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _is_admin(identity: Any) -> bool:
    return bool(getattr(identity, "is_superadmin", False))


def _source_out(service: SourcesService, row: dict[str, Any], admin: bool) -> dict[str, Any]:
    out = service.public_source(row)
    error = out.get("last_error")
    if error and not admin and error.startswith(_GIT_DETAIL_PREFIXES):
        out["last_error"] = _RESTRICTED
    return out


def _int_or_none(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _Reply(400, "invalid_body", f"{key} must be a non-negative integer")
    return value


def _hash_or_none(data: dict[str, Any], key: str = "expected_hash") -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise _Reply(400, "invalid_body", f"{key} must be a SHA-256 hex digest")
    return value


def _save_response(result: SaveResult, admin: bool) -> JSONResponse:
    if result.ok:
        return JSONResponse(_jsonable(result.as_dict(admin=admin)))
    extra: dict[str, Any] = {}
    if result.status == "conflict":
        extra["current"] = {"revision": result.revision, "content_hash": result.content_hash}
    if result.admin_detail and admin:
        extra["detail"] = result.admin_detail
    status = {"invalid": 422, "conflict": 409, "read_only": 403}.get(result.status, 502)
    code = {"invalid": "invalid_document", "conflict": "conflict", "read_only": "read_only"}.get(
        result.status, "write_failed"
    )
    return _error(status, code, result.message, result.issues, **extra)


def build_sources_router(service: SourcesService) -> APIRouter:
    router = APIRouter(tags=["Extended Dashboards: sources"])

    async def guarded(call: Callable[[], Awaitable[Any]]) -> Any:
        if not service.is_ready:
            return _error(503, "not_ready", "Extended Dashboards database not ready - retry shortly.")
        try:
            result = await call()
            return result if isinstance(result, JSONResponse) else _jsonable(result)
        except _Reply as exc:
            return _error(exc.status, exc.code, exc.message, exc.issues, **exc.extra)
        except SourceError as exc:
            return _error(exc.status, exc.code, exc.message, exc.issues)
        except repository.NotFound as exc:
            return _error(404, "not_found", exc.message)
        except repository.Invalid as exc:
            return _error(400, "invalid", exc.message)
        except SourceConfigError as exc:
            return _error(400, "invalid_path", exc.message)

    def path_args(source: str, path: str) -> None:
        try:
            check_source_name(source)
            check_document_path(path)
        except SourceConfigError as exc:
            raise _Reply(404, "not_found", "no such document") from exc

    # ── Sources ──────────────────────────────────────────────────────────────

    @router.get("/sources")
    async def list_sources(identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))) -> Any:
        async def run() -> Any:
            admin = _is_admin(identity)
            rows = await asyncio.to_thread(repository.list_sources)
            return {"sources": [_source_out(service, r, admin) for r in rows], "leader": service.is_leader}

        return await guarded(run)

    @router.post("/sources")
    async def create_source(request: Request, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))) -> Any:
        async def run() -> Any:
            data = await _read_body(request, MAX_SOURCE_BODY)
            unknown = set(data) - {"name", "type", "config", "secret"}
            if unknown:
                raise _Reply(400, "invalid_body", f"unknown field: {sorted(unknown)[0]}")
            secret = data["secret"] if "secret" in data else KEEP
            row = await service.create_source(data.get("name"), data.get("type"), data.get("config"), secret)
            return JSONResponse(_jsonable(_source_out(service, row, _is_admin(identity))), status_code=201)

        return await guarded(run)

    @router.put("/sources/{name}")
    async def update_source(
        name: str, request: Request, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> Any:
        async def run() -> Any:
            data = await _read_body(request, MAX_SOURCE_BODY)
            unknown = set(data) - {"type", "config", "secret"}
            if unknown:
                raise _Reply(400, "invalid_body", f"unknown field: {sorted(unknown)[0]}")
            existing = await service._source(name)
            if "type" in data and data["type"] != existing["type"]:
                raise _Reply(400, "invalid_source", "the type of a source cannot be changed; create a new source")
            row = await service.update_source(
                name,
                data["config"] if "config" in data else KEEP,
                data["secret"] if "secret" in data else KEEP,
            )
            return _source_out(service, row, _is_admin(identity))

        return await guarded(run)

    @router.delete("/sources/{name}")
    async def delete_source(name: str, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))) -> Any:
        async def run() -> Any:
            removed = await service.delete_source(name)
            return {"deleted": name, "documents_removed": removed}

        return await guarded(run)

    @router.post("/sources/{name}/sync")
    async def sync_source(name: str, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))) -> Any:
        async def run() -> Any:
            try:
                report = await service.sync_source(name, reason="manual")
            except SourceError as exc:
                if exc.detail and _is_admin(identity):
                    # Raw text of the git component: administrators only (it can name accounts and hosts).
                    raise _Reply(exc.status, exc.code, exc.message, exc.issues, detail=exc.detail) from exc
                raise
            return report.as_dict()

        return await guarded(run)

    @router.post("/sources/{name}/check-write")
    async def check_write(name: str, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))) -> Any:
        async def run() -> Any:
            result = await service.check_write(name)
            if not _is_admin(identity):
                result.pop("detail", None)
            return result

        return await guarded(run)

    # ── Documents ────────────────────────────────────────────────────────────

    @router.get("/documents")
    async def list_documents(
        source: str | None = Query(default=None, max_length=64),
        kind: str | None = Query(default=None, max_length=16),
        identity: ApiIdentity = Depends(require_permission(PERM_MANAGE)),
    ) -> Any:
        async def run() -> Any:
            rows = await asyncio.to_thread(lambda: repository.list_documents(source=source, kind=kind))
            problems: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for problem in service.catalog.problems():
                entry = problem.as_dict()
                entry["issues"] = leveled(entry["issues"])
                problems.setdefault((problem.source, problem.path), []).append(entry)
            return {
                "catalog_version": service.catalog.version,
                "documents": [
                    {
                        "source": r["source"],
                        "path": r["path"],
                        "kind": r["kind"],
                        "dashboard_id": r["dashboard_id"],
                        "revision": r["revision"],
                        "content_hash": r["content_hash"] or None,
                        "error": leveled(r["error"]) if r["error"] else r["error"],
                        "error_at": r["error_at"],
                        "updated_at": r["updated_at"],
                        "updated_by": r["updated_by"],
                        "problems": problems.get((r["source"], r["path"]), []),
                    }
                    for r in rows
                ],
            }

        return await guarded(run)

    @router.post("/documents/validate")
    async def validate_document(
        request: Request, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> Any:
        async def run() -> Any:
            data = await _read_body(request, MAX_DOCUMENT_BODY)
            text = data.get("text")
            path = data.get("path", "dashboard.yaml")
            source = data.get("source")
            if not isinstance(text, str):
                raise _Reply(400, "invalid_body", "text must be a string")
            if not isinstance(path, str) or (source is not None and not isinstance(source, str)):
                raise _Reply(400, "invalid_body", "path and source must be strings")
            check_document_path(path)
            return await service.validate(text, path, source)

        return await guarded(run)

    @router.get("/documents/{source}/{path}")
    async def get_document(
        source: str, path: str, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> Any:
        async def run() -> Any:
            path_args(source, path)
            doc = await asyncio.to_thread(repository.get_document, source, path)
            if doc is None:
                raise _Reply(404, "not_found", "no such document")
            src = await service._source(source)
            rejected_content, rejected_hash = await service.rejected_text(src, doc)
            return {
                "source": source,
                "path": path,
                "kind": doc["kind"],
                "dashboard_id": doc["dashboard_id"],
                "content": doc["content"],
                "revision": doc["revision"],
                "content_hash": doc["content_hash"] or None,
                "error": leveled(doc["error"]) if doc["error"] else doc["error"],
                "rejected_content": rejected_content,
                "rejected_hash": rejected_hash,
                "error_at": doc["error_at"],
                "updated_at": doc["updated_at"],
                "updated_by": doc["updated_by"],
                # null = never checked (git/path); the save probes, so it may still work
                "writable": True if src["type"] == "db" else src["writable"],
                "editable": doc["kind"] != "legacy",
                "has_history": src["type"] == "db",
            }

        return await guarded(run)

    @router.put("/documents/{source}/{path}")
    async def put_document(
        source: str, path: str, request: Request, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> Any:
        async def run() -> Any:
            path_args(source, path)
            data = await _read_body(request, MAX_DOCUMENT_BODY)
            unknown = set(data) - {"text", "expected_revision", "expected_hash"}
            if unknown:
                raise _Reply(400, "invalid_body", f"unknown field: {sorted(unknown)[0]}")
            if not isinstance(data.get("text"), str):
                raise _Reply(400, "invalid_body", "text must be a string")
            result = await service.save_document(
                source,
                path,
                data["text"],
                identity.username,
                expected_revision=_int_or_none(data, "expected_revision"),
                expected_hash=_hash_or_none(data),
            )
            return _save_response(result, _is_admin(identity))

        return await guarded(run)

    @router.delete("/documents/{source}/{path}")
    async def delete_document(
        source: str,
        path: str,
        expected_revision: int | None = Query(default=None, ge=0),
        expected_hash: str | None = Query(default=None, min_length=64, max_length=64, pattern="^[0-9a-f]{64}$"),
        identity: ApiIdentity = Depends(require_permission(PERM_MANAGE)),
    ) -> Any:
        async def run() -> Any:
            path_args(source, path)
            result = await service.delete_document(
                source, path, identity.username, expected_revision=expected_revision, expected_hash=expected_hash
            )
            return _save_response(result, _is_admin(identity))

        return await guarded(run)

    @router.get("/documents/{source}/{path}/revisions")
    async def list_revisions(
        source: str, path: str, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> Any:
        async def run() -> Any:
            path_args(source, path)
            return {"revisions": await asyncio.to_thread(repository.list_revisions, source, path)}

        return await guarded(run)

    @router.get("/documents/{source}/{path}/revisions/{revision}")
    async def read_revision(
        source: str, path: str, revision: int, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> Any:
        async def run() -> Any:
            path_args(source, path)
            return await asyncio.to_thread(repository.get_revision, source, path, revision)

        return await guarded(run)

    @router.post("/documents/{source}/{path}/revisions/{revision}/restore")
    async def restore_revision(
        source: str,
        path: str,
        revision: int,
        request: Request,
        identity: ApiIdentity = Depends(require_permission(PERM_MANAGE)),
    ) -> Any:
        async def run() -> Any:
            path_args(source, path)
            data = await _read_body(request, MAX_SOURCE_BODY)
            expected = _int_or_none(data, "expected_revision")
            if expected is None:
                raise _Reply(400, "revision_required", "say which revision you are replacing (expected_revision)")
            result = await service.restore_revision(
                source, path, revision, identity.username, expected_revision=expected
            )
            return _save_response(result, _is_admin(identity))

        return await guarded(run)

    return router


def include_source_routes(router: APIRouter) -> None:
    """The one line ``build_plugin_router`` needs."""
    router.include_router(build_sources_router(sources_service))
