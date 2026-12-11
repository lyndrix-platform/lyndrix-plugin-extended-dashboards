"""Routes for sources and documents: guards, error format, secrets, admin-only detail."""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.router import PERM_MANAGE, PERM_READ, PERM_WRITE, build_plugin_router
from app.api.sources import MAX_DOCUMENT_BODY, MAX_SOURCE_BODY, build_sources_router
from app.api.sources import PERM_MANAGE as SOURCES_PERM
from app.logic import repository
from app.logic.catalog import Catalog
from app.logic.service import DashboardsService
from app.logic.sources import GIT_FAILED_MESSAGE, SourceError, SourcesService
from app.model.card_schema import CardRegistry
from app.model.sources import SourceConfigError
from tests.conftest import HAVE_CORE
from tests.core_stub import FakeIdentity
from tests.legacy_support import store_legacy
from tests.sources_support import ACCESS, PEM, TOKEN, URL, SourcesCtx, dashboard, make_git

pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")

REGISTRY = CardRegistry.builtin()


class AdminIdentity(FakeIdentity):
    is_superadmin = True


@pytest.fixture()
def api(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    root = tmp_path / "roots" / "dash"
    root.mkdir(parents=True)
    git = make_git(tmp_path, monkeypatch, {"tech.yaml": dashboard()})
    ctx = SourcesCtx(git, {"path_roots": str(tmp_path / "roots")})
    service = SourcesService(Catalog(REGISTRY))
    service.set_context(ctx)
    app = FastAPI()
    app.include_router(build_sources_router(service))

    class Api:
        pass

    a = Api()
    a.app, a.service, a.ctx, a.git, a.root = app, service, ctx, git, root
    with TestClient(app) as client:
        client.portal.call(service.start, "test")
        a.client = client
        yield a


def login(api, *permissions, admin=False, username="alice"):
    cls = AdminIdentity if admin else FakeIdentity
    api.app.state.identity = cls(username, permissions) if permissions else None
    return api.client


def manager(api, **kw):
    return login(api, SOURCES_PERM, **kw)


def error_of(response):
    body = response.json()
    assert set(body) == {"error"} and {"code", "message"} <= set(body["error"])
    return body["error"]


ROUTES = [
    ("get", "/sources"),
    ("post", "/sources"),
    ("put", "/sources/x"),
    ("delete", "/sources/x"),
    ("post", "/sources/x/sync"),
    ("post", "/sources/x/check-write"),
    ("get", "/documents"),
    ("get", "/documents/local/a.yaml"),
    ("put", "/documents/local/a.yaml"),
    ("delete", "/documents/local/a.yaml"),
    ("post", "/documents/validate"),
    ("get", "/documents/local/a.yaml/revisions"),
    ("get", "/documents/local/a.yaml/revisions/1"),
    ("post", "/documents/local/a.yaml/revisions/1/restore"),
]


def test_the_permission_is_the_one_of_the_existing_router():
    assert SOURCES_PERM == PERM_MANAGE


def test_every_route_needs_config_manage(api):
    declared = {(m.lower(), r.path) for r in api.app.routes if getattr(r, "dependant", None) for m in r.methods}
    assert len(declared) == len(ROUTES)
    for route in api.app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        guards = [
            d.call.__lyndrix_permission__ for d in dependant.dependencies if hasattr(d.call, "__lyndrix_permission__")
        ]
        assert guards == [PERM_MANAGE], route.path
    for method, path in ROUTES:
        assert getattr(login(api), method)(path).status_code == 401, (method, path)
        client = login(api, PERM_READ, PERM_WRITE)  # everything but manage
        assert getattr(client, method)(path).status_code == 403, (method, path)


def test_the_full_router_includes_them_and_status_carries_problems_and_the_version(api):
    app = FastAPI()
    app.include_router(build_plugin_router(DashboardsService()))
    paths = {r.path for r in app.routes}
    assert {"/sources", "/documents/validate", "/documents/{source}/{path}/revisions/{revision}/restore"} <= paths
    app.state.identity = FakeIdentity("t", [PERM_READ])
    with TestClient(app) as client:
        body = client.get("/status").json()
    assert body["problems"] == [] and body["catalog_version"] == 0 and "ready" in body  # old fields intact


def test_not_ready_is_a_clean_503(api):
    api.service.is_ready = False
    response = manager(api).get("/sources")
    assert response.status_code == 503 and error_of(response)["code"] == "not_ready"


# ── sources ──


def test_list_shows_the_builtin_source(api):
    body = manager(api).get("/sources").json()
    (local,) = body["sources"]
    assert (local["name"], local["type"], local["config"], local["has_secret"], local["writable"]) == (
        "local",
        "db",
        {},
        False,
        True,
    )
    assert body["leader"] is False


def test_create_git_source_the_secret_is_write_only_everywhere(api, caplog):
    caplog.set_level(logging.DEBUG)
    client = manager(api)
    created = client.post(
        "/sources", json={"name": "g", "type": "git", "config": {"url": URL, "auth_type": "token"}, "secret": TOKEN}
    )
    assert created.status_code == 201
    body = created.json()
    assert body["has_secret"] is True and "secret" not in body and "has_secret" not in body["config"]
    for response in (created, client.get("/sources"), client.get("/documents"), client.get("/status")):
        assert TOKEN not in response.text
    assert TOKEN not in caplog.text and TOKEN not in repr(repository.list_sources())
    assert api.ctx.secrets == {"edash_source_secret.g": TOKEN}


def test_update_keeps_replaces_and_deletes_the_secret(api):
    client = manager(api)
    client.post(
        "/sources", json={"name": "g", "type": "git", "config": {"url": URL, "auth_type": "token"}, "secret": TOKEN}
    )
    kept = client.put("/sources/g", json={"config": {"url": URL, "auth_type": "token", "branch": "dev"}})
    assert kept.status_code == 200 and kept.json()["has_secret"] is True and kept.json()["config"]["branch"] == "dev"
    assert api.ctx.secrets["edash_source_secret.g"] == TOKEN
    deleted = client.put("/sources/g", json={"secret": None})
    assert deleted.json()["has_secret"] is False and api.ctx.secrets["edash_source_secret.g"] == ""
    replaced = client.put("/sources/g", json={"secret": "another-secret"})
    assert replaced.json()["has_secret"] is True and "another-secret" not in replaced.text


def test_ssh_key_secret_and_bad_secrets(api):
    client = manager(api)
    ok = client.post(
        "/sources",
        json={
            "name": "k",
            "type": "git",
            "config": {"url": "git@git.example.invalid:t/x.git", "auth_type": "ssh"},
            "secret": PEM,
        },
    )
    assert ok.status_code == 201 and "PRIVATE KEY" not in ok.text
    bad = client.put("/sources/k", json={"secret": "not a key"})
    assert bad.status_code == 400 and error_of(bad)["code"] == "invalid_secret"


def test_bad_sources_get_the_error_format(api):
    client = manager(api)
    cases = [
        ({"name": "x", "type": "git", "config": {"url": "file:///etc/passwd"}}, 400, "invalid_source"),
        ({"name": "x", "type": "git", "config": {"url": "ext::sh -c id"}}, 400, "invalid_source"),
        (
            {"name": "x", "type": "git", "config": {"url": "https://u:p@git.example.invalid/x.git"}},
            400,
            "invalid_source",
        ),
        ({"name": "Bad Name", "type": "db"}, 400, "invalid_source"),
        ({"name": "x", "type": "nope"}, 400, "invalid_source"),
        ({"name": "local", "type": "db"}, 409, "conflict"),
        ({"name": "x", "type": "db", "extra": 1}, 400, "invalid_body"),
        ({"name": "x", "type": "git", "config": {"url": URL, "token": "abc"}}, 400, "invalid_source"),
    ]
    for body, status, code in cases:
        response = client.post("/sources", json=body)
        assert (response.status_code, error_of(response)["code"]) == (status, code), body


def test_the_type_of_a_source_cannot_change_and_local_cannot_be_touched(api):
    client = manager(api)
    client.post("/sources", json={"name": "d", "type": "path", "config": {"path": str(api.root)}})
    assert client.put("/sources/d", json={"type": "git"}).status_code == 400
    assert client.put("/sources/local", json={"type": "path", "config": {"path": str(api.root)}}).status_code == 400
    assert client.delete("/sources/local").status_code == 400
    assert client.put("/sources/nope", json={}).status_code == 404
    assert client.delete("/sources/nope").status_code == 404
    assert error_of(client.delete("/sources/local"))["code"] == "invalid_source"


def test_bodies_are_size_capped_and_must_be_json_objects(api):
    client = manager(api)
    big = client.post(
        "/sources", content=b"{" + b" " * (MAX_SOURCE_BODY + 10) + b"}", headers={"content-type": "application/json"}
    )
    assert big.status_code == 413 and error_of(big)["code"] == "too_large"
    huge = client.put("/documents/local/a.yaml", json={"text": "x" * (MAX_DOCUMENT_BODY + 10)})
    assert huge.status_code == 413
    for content in (b"not json", b"[1]", b"null", b""):
        response = client.post("/sources", content=content, headers={"content-type": "application/json"})
        assert response.status_code == 400 and error_of(response)["code"] == "invalid_body"


def test_sync_a_path_source_and_report(api):
    (api.root / "tech.yaml").write_text(dashboard())
    (api.root / "bad.yaml").write_text("id: [x\n")
    client = manager(api)
    client.post("/sources", json={"name": "d", "type": "path", "config": {"path": str(api.root)}})
    report = client.post("/sources/d/sync").json()
    assert report["created"] == ["tech.yaml"] and list(report["rejected"]) == ["bad.yaml"] and report["changed"]
    assert client.post("/sources/nope/sync").status_code == 404


def test_git_error_texts_are_for_superadmins_only(api):
    client = manager(api)
    client.post("/sources", json={"name": "g", "type": "git", "config": {"url": URL}})
    api.git.sync_error = "fatal: could not read from remote as account jdoe"
    plain = client.post("/sources/g/sync")
    assert plain.status_code == 502 and "jdoe" not in plain.text and error_of(plain)["code"] == "sync_failed"
    assert error_of(plain) == {"code": "sync_failed", "message": GIT_FAILED_MESSAGE}
    assert "jdoe" not in client.get("/sources").text
    admin = manager(api, admin=True)
    shown = error_of(admin.post("/sources/g/sync"))
    assert shown["message"] == GIT_FAILED_MESSAGE and "jdoe" in shown["detail"]  # raw text only in `detail`
    assert "jdoe" in admin.get("/sources").text


def test_check_write_detail_is_admin_only(api):
    api.git.can_push = False
    client = manager(api)
    client.post("/sources", json={"name": "g", "type": "git", "config": {"url": URL}})
    plain = client.post("/sources/g/check-write").json()
    assert plain == {"writable": False}
    assert "jdoe" in manager(api, admin=True).post("/sources/g/check-write").json()["detail"]


# ── documents ──


def test_create_read_update_conflict_delete_over_http(api):
    client = manager(api)
    created = client.put("/documents/local/tech.yaml", json={"text": dashboard()})
    assert created.status_code == 200 and created.json()["revision"] == 1 and created.json()["status"] == "saved"
    digest = created.json()["content_hash"]

    doc = client.get("/documents/local/tech.yaml").json()
    assert doc["content"] == dashboard() and doc["revision"] == 1 and doc["editable"] and doc["writable"]
    assert doc["has_history"] and doc["dashboard_id"] == "tech" and isinstance(doc["updated_at"], int)

    no_rev = client.put("/documents/local/tech.yaml", json={"text": dashboard(title="x")})
    assert no_rev.status_code == 409 and error_of(no_rev)["current"]["revision"] == 1

    two = client.put("/documents/local/tech.yaml", json={"text": dashboard(title="x"), "expected_hash": digest})
    assert two.status_code == 200 and two.json()["revision"] == 2
    stale = client.put("/documents/local/tech.yaml", json={"text": dashboard(title="y"), "expected_revision": 1})
    assert stale.status_code == 409 and error_of(stale)["code"] == "conflict"

    assert client.delete("/documents/local/tech.yaml").status_code == 400
    assert client.delete("/documents/local/tech.yaml?expected_revision=1").status_code == 409
    gone = client.delete("/documents/local/tech.yaml?expected_revision=2")
    assert gone.status_code == 200 and gone.json()["status"] == "deleted"
    assert client.get("/documents/local/tech.yaml").status_code == 404


def test_an_invalid_document_is_422_with_issues_and_stores_nothing(api):
    response = manager(api).put("/documents/local/tech.yaml", json={"text": "id: [x\n"})
    error = error_of(response)
    assert response.status_code == 422 and error["code"] == "invalid_document"
    assert error["issues"] and {"path", "line", "column", "message", "code"} <= set(error["issues"][0])
    assert repository.get_document("local", "tech.yaml") is None


def test_bad_bodies_and_paths_for_documents(api):
    client = manager(api)
    assert client.put("/documents/local/tech.yaml", json={"text": 5}).status_code == 400
    assert client.put("/documents/local/tech.yaml", json={"text": "", "expected_revision": -1}).status_code == 400
    assert client.put("/documents/local/tech.yaml", json={"text": "", "expected_revision": True}).status_code == 400
    assert client.put("/documents/local/tech.yaml", json={"text": "", "expected_hash": "zz"}).status_code == 400
    assert client.put("/documents/local/tech.yaml", json={"text": "", "x": 1}).status_code == 400
    for path in ("..%2Fx.yaml", "x.txt", "wall.legacy.yaml"):
        assert client.put(f"/documents/local/{path}", json={"text": dashboard()}).status_code in (400, 404)
    assert client.put("/documents/Bad%20Name/x.yaml", json={"text": dashboard()}).status_code == 404
    assert client.put("/documents/nosuch/x.yaml", json={"text": dashboard()}).status_code == 404


def test_a_document_of_the_old_wall_view_is_listed_read_only_and_can_be_deleted(api):
    revision = store_legacy("version: 1\ntitle: Musterhaus\n")["revision"]
    client = manager(api)
    listed = {(d["source"], d["path"]): d for d in client.get("/documents").json()["documents"]}
    assert listed[("local", "wall.legacy.yaml")]["kind"] == "legacy"
    shown = client.get("/documents/local/wall.legacy.yaml").json()
    assert shown["editable"] is False and shown["content"].startswith("version: 1")
    # It cannot be written, whatever the body says ...
    refused = client.put("/documents/local/wall.legacy.yaml", json={"text": dashboard(), "expected_revision": revision})
    assert refused.status_code == 400 and refused.json()["error"]["code"] == "invalid_path"
    assert "no longer supported" in refused.json()["error"]["message"]
    # ... only deleted, by the manager and with the revision like any other document.
    assert login(api, PERM_READ).delete("/documents/local/wall.legacy.yaml").status_code == 403
    client = manager(api)
    assert client.delete(f"/documents/local/wall.legacy.yaml?expected_revision={revision + 1}").status_code == 409
    assert client.delete(f"/documents/local/wall.legacy.yaml?expected_revision={revision}").status_code == 200
    assert repository.get_document("local", "wall.legacy.yaml") is None
    assert ("local", "wall.legacy.yaml") not in {
        (d["source"], d["path"]) for d in client.get("/documents").json()["documents"]
    }


def test_the_listing_shows_errors_and_duplicates(api):
    (api.root / "a.yaml").write_text(dashboard("same"))
    (api.root / "broken.yaml").write_text("id: [x\n")
    client = manager(api)
    client.put("/documents/local/mine.yaml", json={"text": dashboard("same")})
    client.post("/sources", json={"name": "d", "type": "path", "config": {"path": str(api.root)}})
    client.post("/sources/d/sync")
    api.client.portal.call(api.service.catalog.wait_idle)
    docs = {(d["source"], d["path"]): d for d in client.get("/documents").json()["documents"]}
    assert docs[("d", "broken.yaml")]["error"] and docs[("d", "broken.yaml")]["revision"] == 0
    assert docs[("d", "broken.yaml")]["problems"][0]["kind"] == "rejected"
    assert docs[("d", "a.yaml")]["problems"][0]["kind"] == "duplicate_id"
    assert docs[("local", "mine.yaml")]["problems"] == []
    only = client.get("/documents?source=local").json()["documents"]
    assert {d["source"] for d in only} == {"local"}


def test_status_lists_problems_after_a_sync(api):
    (api.root / "broken.yaml").write_text("id: [x\n")
    client = manager(api)
    client.post("/sources", json={"name": "d", "type": "path", "config": {"path": str(api.root)}})
    client.post("/sources/d/sync")
    api.client.portal.call(api.service.catalog.wait_idle)
    extra = api.client.portal.call(api.service.status_extra)
    assert extra["problems"][0]["path"] == "broken.yaml" and "issues" not in extra["problems"][0]


def test_validate_stores_nothing_and_reports_issues(api):
    client = manager(api)
    ok = client.post("/documents/validate", json={"text": dashboard()}).json()
    assert ok["ok"] and ok["summary"]["id"] == "tech"
    bad = client.post("/documents/validate", json={"text": "id: [x\n"}).json()
    assert not bad["ok"] and bad["issues"]
    access = client.post("/documents/validate", json={"text": ACCESS, "path": "access.yaml"}).json()
    assert access["ok"] and access["summary"]["permissions"] == 1
    assert client.post("/documents/validate", json={"text": 1}).status_code == 400
    assert client.post("/documents/validate", json={"text": "x", "path": "../a.yaml"}).status_code == 400
    assert repository.list_documents() == []


def test_revisions_list_read_and_restore(api):
    client = manager(api)
    client.put("/documents/local/tech.yaml", json={"text": dashboard(title="one")})
    client.put("/documents/local/tech.yaml", json={"text": dashboard(title="two"), "expected_revision": 1})
    revisions = client.get("/documents/local/tech.yaml/revisions").json()["revisions"]
    assert [r["revision"] for r in revisions] == [2, 1] and "content" not in revisions[0]
    assert "one" in client.get("/documents/local/tech.yaml/revisions/1").json()["content"]
    assert client.get("/documents/local/tech.yaml/revisions/9").status_code == 404

    no_body = client.post("/documents/local/tech.yaml/revisions/1/restore", json={})
    assert no_body.status_code == 400 and error_of(no_body)["code"] == "revision_required"
    stale = client.post("/documents/local/tech.yaml/revisions/1/restore", json={"expected_revision": 1})
    assert stale.status_code == 409
    restored = client.post("/documents/local/tech.yaml/revisions/1/restore", json={"expected_revision": 2})
    assert restored.status_code == 200 and restored.json()["revision"] == 3
    assert "title: one" in client.get("/documents/local/tech.yaml").json()["content"]


def test_git_save_failure_hides_the_remote_text_from_non_admins(api):
    client = manager(api)
    client.post("/sources", json={"name": "g", "type": "git", "config": {"url": URL}})
    api.client.portal.call(api.service.sync_source, "g")
    api.client.portal.call(api.service.check_write, "g")
    api.git.push_error = "remote: denied to account jdoe"
    plain = client.put("/documents/g/tech.yaml", json={"text": dashboard(title="x"), "expected_revision": 1})
    assert plain.status_code == 502 and error_of(plain)["code"] == "write_failed" and "jdoe" not in plain.text
    admin = manager(api, admin=True).put(
        "/documents/g/tech.yaml", json={"text": dashboard(title="x"), "expected_revision": 1}
    )
    assert error_of(admin)["detail"] == "remote: denied to account jdoe"


def test_read_only_source_is_403_read_only(api):
    api.git.can_push = False
    client = manager(api)
    client.post("/sources", json={"name": "g", "type": "git", "config": {"url": URL}})
    api.client.portal.call(api.service.sync_source, "g")
    response = client.put("/documents/g/tech.yaml", json={"text": dashboard(title="x"), "expected_revision": 1})
    assert response.status_code == 403 and error_of(response)["code"] == "read_only"
    assert "jdoe" not in response.text


def test_an_aborted_upload_is_a_quiet_400_not_a_traceback():
    """The caller closes the connection mid-body: the route must end with an
    ordinary refusal instead of an unhandled ClientDisconnect in the log."""
    import asyncio

    from starlette.requests import ClientDisconnect

    from app.api import sources as api_sources

    class Aborted:
        def __init__(self):
            self.headers: dict[str, str] = {}

        async def stream(self):
            yield b'{"te'
            raise ClientDisconnect()

    try:
        asyncio.run(api_sources._read_body(Aborted(), 1024))
    except api_sources._Reply as reply:
        assert (reply.status, reply.code) == (400, "invalid_body")
    else:
        raise AssertionError("expected a refusal")


# ── Error texts: the client sees curated messages, never the text of an exception ──

SECRET_TEXT = "Traceback (most recent call last): /srv/lyndrix/storage/git_repos/x password=hunter2"


def _raising(exc):
    async def raiser(*args, **kwargs):
        raise exc

    return raiser


@pytest.mark.parametrize(
    "exc, status, code, message",
    [
        (
            SourceError("invalid_source", "path: directory is outside the allowed roots"),
            400,
            "invalid_source",
            "path: directory is outside the allowed roots",
        ),
        (
            repository.NotFound("document 'local/a.yaml' does not exist"),
            404,
            "not_found",
            "document 'local/a.yaml' does not exist",
        ),
        (
            repository.Invalid("the built-in source 'local' cannot be deleted"),
            400,
            "invalid",
            "the built-in source 'local' cannot be deleted",
        ),
        (
            SourceConfigError("source name must be 1-48 characters"),
            400,
            "invalid_path",
            "source name must be 1-48 characters",
        ),
    ],
)
def test_error_messages_are_the_curated_text_and_not_the_cause(api, monkeypatch, exc, status, code, message):
    """Whatever an exception was raised from (a chained cause with a trace, a path, a
    password), the body carries its curated ``message`` and nothing else."""
    try:
        raise exc from RuntimeError(SECRET_TEXT)
    except type(exc) as chained:
        monkeypatch.setattr(api.service, "delete_source", _raising(chained))
    response = manager(api, admin=True).delete("/sources/x")
    assert response.status_code == status
    assert error_of(response) == {"code": code, "message": message}
    assert "hunter2" not in response.text and "Traceback" not in response.text and "/srv/" not in response.text


def test_the_raw_detail_of_a_source_error_is_shown_on_sync_only_and_to_administrators_only(api, monkeypatch):
    failing = SourceError("sync_failed", GIT_FAILED_MESSAGE, 502, detail="git: " + SECRET_TEXT)
    monkeypatch.setattr(api.service, "sync_source", _raising(failing))
    plain = manager(api).post("/sources/g/sync")
    assert plain.status_code == 502 and error_of(plain) == {"code": "sync_failed", "message": GIT_FAILED_MESSAGE}
    assert "hunter2" not in plain.text
    assert error_of(manager(api, admin=True).post("/sources/g/sync"))["detail"] == "git: " + SECRET_TEXT
    # any other route drops the detail, administrator or not
    monkeypatch.setattr(api.service, "delete_source", _raising(failing))
    other = manager(api, admin=True).delete("/sources/g")
    assert error_of(other) == {"code": "sync_failed", "message": GIT_FAILED_MESSAGE} and "hunter2" not in other.text


def test_the_exceptions_keep_their_message_apart_from_the_representation():
    for cls in (repository.NotFound, repository.Invalid, SourceConfigError):
        exc = cls("a curated text")
        assert exc.message == str(exc) == "a curated text"
    error = SourceError("sync_failed", GIT_FAILED_MESSAGE, 502, detail="git: raw")
    assert (error.message, str(error), error.detail, error.full_text) == (
        GIT_FAILED_MESSAGE,
        GIT_FAILED_MESSAGE,
        "git: raw",
        "git: raw",
    )
    assert SourceError("not_found", "no such source", 404).full_text == "no such source"
