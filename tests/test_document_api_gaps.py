"""The four gaps of the document API the editor found: unknown write access,
the rejected text of a file that was never valid, ``current`` on every conflict,
and a ``level`` on every message plus the undeclared-permission warning."""

# ruff: noqa: F811
import os

import pytest

from app.logic import repository
from app.logic.ingest import SyncReport
from app.model.issues import ISSUE_CODES, leveled
from app.model.migration import content_hash
from app.model.sources import MAX_FILE_BYTES, repo_id
from tests.conftest import HAVE_CORE
from tests.sources_support import ACCESS, URL, dashboard
from tests.test_sources_api import REGISTRY, api, error_of, login, manager  # noqa: F401

# The fixtures borrowed from test_sources_api log in through the stand-in for core.api auth; a module mark is not
# imported with them, so it is repeated here.
pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")


@pytest.fixture(autouse=True)
def no_background_sync(api, monkeypatch):
    """The sync loop and the catalog rebuild would use the one in-memory SQLite connection from a second thread."""

    async def never(*_a, **_k):
        return []

    monkeypatch.setattr(api.service, "sync_due", never)

    # The catalog rebuild after a change reads on its own thread; on the one shared in-memory
    # connection it must not overlap the next request.
    send = api.client.request

    def settled(*args, **kwargs):
        response = send(*args, **kwargs)
        api.client.portal.call(api.service.catalog.wait_idle)
        return response

    monkeypatch.setattr(api.client, "request", settled)


BROKEN = "id: [x\ntitle: Broken\n"
SYNTHETIC_PERMISSION = "dash.example.view"


def with_access(permission: str = SYNTHETIC_PERMISSION, dashboard_id: str = "tech") -> str:
    return dashboard(dashboard_id) + f"access:\n  view: {permission}\n"


def add_path_source(client, api, name="d"):
    body = {"name": name, "type": "path", "config": {"path": str(api.root)}}
    assert client.post("/sources", json=body).status_code == 201
    return name


def add_git_source(client, api, name="g"):
    config = {"url": URL, "branch": "main", "subdir": ""}
    assert client.post("/sources", json={"name": name, "type": "git", "config": config}).status_code == 201
    return name


def checkout_of(api, name="g"):
    return api.git.checkout(repo_id(name, URL))


# ── 1. writable stays unknown ────────────────────────────────────────────────


def test_writable_is_true_false_or_null_everywhere(api):
    client = manager(api)
    add_path_source(client, api)
    add_git_source(client, api)
    (api.root / "a.yaml").write_text(dashboard("a"))
    api.git.remote.joinpath("b.yaml").write_text(dashboard("b"))
    client.post("/sources/d/sync")
    client.post("/sources/g/sync")
    client.put("/documents/local/mine.yaml", json={"text": dashboard("mine")})

    listed = {s["name"]: s["writable"] for s in client.get("/sources").json()["sources"]}
    assert listed == {"local": True, "d": None, "g": None}
    assert client.get("/documents/local/mine.yaml").json()["writable"] is True
    assert client.get("/documents/d/a.yaml").json()["writable"] is None
    assert client.get("/documents/g/b.yaml").json()["writable"] is None

    api.git.can_push = False
    client.post("/sources/d/check-write")
    client.post("/sources/g/check-write")
    assert client.get("/documents/d/a.yaml").json()["writable"] is True
    assert client.get("/documents/g/b.yaml").json()["writable"] is False


def test_a_save_in_a_source_of_unknown_writability_still_probes(api):
    client = manager(api)
    add_path_source(client, api)
    saved = client.put("/documents/d/new.yaml", json={"text": dashboard("new")})
    assert saved.status_code == 200 and saved.json()["status"] == "saved"
    assert client.get("/documents/d/new.yaml").json()["writable"] is True


# ── 2. the rejected text ─────────────────────────────────────────────────────


def broken_path_doc(api, client):
    (api.root / "broken.yaml").write_text(BROKEN)
    add_path_source(client, api)
    client.post("/sources/d/sync")
    return client.get("/documents/d/broken.yaml").json()


def test_the_text_of_a_never_valid_path_file_comes_back_with_its_hash(api):
    client = manager(api)
    doc = broken_path_doc(api, client)
    assert doc["revision"] == 0 and doc["content"] == "" and doc["error"]
    assert doc["rejected_content"] == BROKEN and doc["rejected_hash"] == content_hash(BROKEN)


def test_the_text_of_a_never_valid_git_file_comes_back(api):
    api.git.remote.joinpath("broken.yaml").write_text(BROKEN)
    client = manager(api)
    add_git_source(client, api)
    client.post("/sources/g/sync")
    doc = client.get("/documents/g/broken.yaml").json()
    assert doc["rejected_content"] == BROKEN and doc["rejected_hash"] == content_hash(BROKEN)
    assert "git:sync" == api.git.calls[-1][0], "reading the document asked git for nothing"


def test_reading_does_not_sync_ask_git_or_take_the_cross_instance_lock(api, monkeypatch):
    api.git.remote.joinpath("broken.yaml").write_text(BROKEN)
    client = manager(api)
    add_git_source(client, api)
    client.post("/sources/g/sync")
    calls = len(api.git.calls)

    def forbidden(*_a, **_k):
        raise AssertionError("the read route must not lock")

    monkeypatch.setattr("app.logic.sources.cluster_lock", forbidden)
    monkeypatch.setattr(type(api.service), "_guard", forbidden)
    assert client.get("/documents/g/broken.yaml").json()["rejected_content"] == BROKEN
    assert len(api.git.calls) == calls


def test_a_file_changed_since_the_sync_gives_no_text_but_keeps_the_hash(api):
    client = manager(api)
    doc = broken_path_doc(api, client)
    (api.root / "broken.yaml").write_text(BROKEN + "# edited later\n")
    changed = client.get("/documents/d/broken.yaml").json()
    assert changed["rejected_content"] is None and changed["rejected_hash"] == doc["rejected_hash"]
    (api.root / "broken.yaml").write_text(BROKEN)
    assert client.get("/documents/d/broken.yaml").json()["rejected_content"] == BROKEN


def test_a_file_replaced_by_a_link_or_removed_gives_no_text(api, tmp_path):
    client = manager(api)
    broken_path_doc(api, client)
    outside = tmp_path / "outside.yaml"
    outside.write_text(BROKEN)
    (api.root / "broken.yaml").unlink()
    os.symlink(outside, api.root / "broken.yaml")
    assert client.get("/documents/d/broken.yaml").json()["rejected_content"] is None
    (api.root / "broken.yaml").unlink()
    assert client.get("/documents/d/broken.yaml").json()["rejected_content"] is None


def test_a_symlinked_or_too_large_file_has_no_text_to_show(api, tmp_path):
    outside = tmp_path / "outside.yaml"
    outside.write_text(BROKEN)
    os.symlink(outside, api.root / "linked.yaml")
    (api.root / "huge.yaml").write_text("a: " + "x" * MAX_FILE_BYTES + "\n")
    client = manager(api)
    add_path_source(client, api)
    client.post("/sources/d/sync")
    for name in ("linked.yaml", "huge.yaml"):
        doc = client.get(f"/documents/d/{name}").json()
        assert doc["error"][0]["code"] == "unreadable"
        assert doc["rejected_content"] is None and doc["rejected_hash"] is None


def test_other_documents_never_carry_rejected_text(api):
    (api.root / "ok.yaml").write_text(dashboard("ok"))
    client = manager(api)
    add_path_source(client, api)
    client.post("/sources/d/sync")
    client.put("/documents/local/mine.yaml", json={"text": dashboard("mine")})
    for url in ("/documents/d/ok.yaml", "/documents/local/mine.yaml"):
        doc = client.get(url).json()
        assert doc["error"] is None and doc["rejected_content"] is None and doc["rejected_hash"] is None


def test_a_file_with_a_valid_revision_and_a_newer_broken_text_shows_both(api):
    (api.root / "tech.yaml").write_text(dashboard("tech"))
    client = manager(api)
    add_path_source(client, api)
    client.post("/sources/d/sync")
    (api.root / "tech.yaml").write_text(BROKEN)
    client.post("/sources/d/sync")
    doc = client.get("/documents/d/tech.yaml").json()
    assert doc["content"] == dashboard("tech") and doc["revision"] == 1
    assert doc["rejected_content"] == BROKEN and doc["error"]


def test_the_rejected_text_needs_config_manage(api):
    client = manager(api)
    broken_path_doc(api, client)
    for user in (login(api), login(api, "plugin:lyndrix.plugin.extended_dashboards:api:read")):
        response = user.get("/documents/d/broken.yaml")
        assert response.status_code in (401, 403) and "Broken" not in response.text


# ── 3. a conflict carries the server's state ─────────────────────────────────


def assert_current(response, revision, digest=None):
    assert response.status_code == 409
    error = error_of(response)
    assert error["code"] == "conflict"
    assert error["current"]["revision"] == revision
    if digest is not None:
        assert error["current"]["content_hash"] == digest
    else:
        assert error["current"]["content_hash"]


def test_every_conflict_of_a_db_source_names_the_current_state(api):
    client = manager(api)
    first = client.put("/documents/local/tech.yaml", json={"text": dashboard()}).json()
    second = client.put(
        "/documents/local/tech.yaml", json={"text": dashboard(title="x"), "expected_revision": 1}
    ).json()
    digest = second["content_hash"]
    assert first["revision"] == 1 and second["revision"] == 2

    assert_current(client.put("/documents/local/tech.yaml", json={"text": dashboard(title="y")}), 2, digest)
    stale = client.put("/documents/local/tech.yaml", json={"text": dashboard(title="y"), "expected_revision": 1})
    assert_current(stale, 2, digest)
    assert_current(client.delete("/documents/local/tech.yaml?expected_revision=1"), 2, digest)
    assert_current(client.delete(f"/documents/local/tech.yaml?expected_hash={'0' * 64}"), 2, digest)
    restore = client.post("/documents/local/tech.yaml/revisions/1/restore", json={"expected_revision": 1})
    assert_current(restore, 2, digest)


def test_a_conflict_on_a_path_source_names_the_current_state(api):
    (api.root / "tech.yaml").write_text(dashboard("tech"))
    client = manager(api)
    add_path_source(client, api)
    client.post("/sources/d/sync")
    doc = client.get("/documents/d/tech.yaml").json()
    # Someone edits the file outside; the save refreshes first and sees it.
    (api.root / "tech.yaml").write_text(dashboard("tech", title="Outside"))
    save = client.put(
        "/documents/d/tech.yaml", json={"text": dashboard("tech", title="Mine"), "expected_revision": doc["revision"]}
    )
    assert_current(save, 2)
    now = client.get("/documents/d/tech.yaml").json()
    assert error_of(save)["current"] == {"revision": now["revision"], "content_hash": now["content_hash"]}
    assert_current(client.delete("/documents/d/tech.yaml?expected_revision=1"), now["revision"], now["content_hash"])


def test_a_conflict_on_a_git_source_names_the_current_state(api):
    client = manager(api)
    add_git_source(client, api)
    client.post("/sources/g/sync")
    doc = client.get("/documents/g/tech.yaml").json()
    api.git.remote.joinpath("tech.yaml").write_text(dashboard("tech", title="Remote"))
    save = client.put(
        "/documents/g/tech.yaml", json={"text": dashboard("tech", title="Mine"), "expected_revision": doc["revision"]}
    )
    assert_current(save, 2)
    now = client.get("/documents/g/tech.yaml").json()
    assert error_of(save)["current"] == {"revision": now["revision"], "content_hash": now["content_hash"]}
    assert_current(client.delete("/documents/g/tech.yaml?expected_revision=1"), 2, now["content_hash"])


def test_creating_over_an_existing_file_is_a_conflict_with_current(api):
    client = manager(api)
    client.put("/documents/local/tech.yaml", json={"text": dashboard()})
    assert_current(client.put("/documents/local/tech.yaml", json={"text": dashboard(title="x")}), 1)


# ── 4. a level on every message, and the warnings ────────────────────────────


def test_leveled_keeps_fields_and_defaults_stored_issues_to_error():
    stored = [{"path": "a", "line": 1, "column": 2, "message": "m", "code": "type"}]
    out = leveled(stored)
    assert out == [{**stored[0], "level": "error"}] and "level" not in stored[0]
    assert leveled(stored, "warning")[0]["level"] == "warning"
    assert leveled([{"code": "type", "level": "warning"}])[0]["level"] == "warning"
    assert leveled(None) == []


def test_validate_marks_errors_and_returns_warnings_in_the_same_list(api):
    client = manager(api)
    broken = client.post("/documents/validate", json={"text": "id: [x\n"}).json()
    assert broken["ok"] is False and {i["level"] for i in broken["issues"]} == {"error"}
    assert {"path", "line", "column", "message", "code"} <= set(broken["issues"][0])

    good = client.post("/documents/validate", json={"text": with_access()}).json()
    assert good["ok"] is True and good["summary"]["id"] == "tech"
    (warning,) = good["issues"]
    assert warning["level"] == "warning" and warning["code"] == "permission_undeclared"
    assert warning["path"] == "access.view" and warning["line"] == 11 and warning["column"] is not None
    assert SYNTHETIC_PERMISSION in warning["message"] and "automatically" in warning["message"]
    assert "generated label" in warning["message"]
    assert warning["code"] in ISSUE_CODES

    plain = client.post("/documents/validate", json={"text": dashboard()}).json()
    assert plain["ok"] is True and plain["issues"] == []


def test_a_declaration_in_any_source_or_a_reserved_permission_is_no_warning(api):
    client = manager(api)
    text = with_access()
    assert client.post("/documents/validate", json={"text": text}).json()["issues"]

    # Declared by the access document of the built-in source.
    access = f"permissions:\n  - {{id: {SYNTHETIC_PERMISSION}, label: Example}}\nroles: []\n"
    assert client.put("/documents/local/access.yaml", json={"text": access}).status_code == 200
    api.client.portal.call(api.service.catalog.wait_idle)
    assert client.post("/documents/validate", json={"text": text}).json()["issues"] == []

    # Declared in a path source's access document.
    other = "dash.other.view"
    (api.root / "access.yaml").write_text(f"permissions:\n  - {{id: {other}, label: Other}}\nroles: []\n")
    add_path_source(client, api)
    client.post("/sources/d/sync")
    api.client.portal.call(api.service.catalog.wait_idle)
    assert client.post("/documents/validate", json={"text": with_access(other)}).json()["issues"] == []

    # A reserved manifest permission counts as declared.
    api.service.reserved_permissions = frozenset({"example.reserved"})
    assert client.post("/documents/validate", json={"text": with_access("example.reserved")}).json()["issues"] == []


def test_every_undeclared_reference_gets_its_own_warning_with_position(api):
    text = dashboard("tech") + "access:\n  view: dash.example.a\n  control: dash.example.b\n"
    body = manager(api).post("/documents/validate", json={"text": text}).json()
    found = [(w["path"], w["level"]) for w in body["issues"]]
    assert found == [("access.view", "warning"), ("access.control", "warning")]
    assert all(w["line"] and w["column"] for w in body["issues"])


def test_a_save_returns_the_warnings_and_a_refusal_only_levelled_issues(api):
    client = manager(api)
    saved = client.put("/documents/local/tech.yaml", json={"text": with_access()})
    assert saved.status_code == 200
    body = saved.json()
    assert [(w["code"], w["level"]) for w in body["warnings"]] == [("permission_undeclared", "warning")]
    clean = client.put("/documents/local/two.yaml", json={"text": dashboard("two")}).json()
    assert clean["warnings"] == []
    again = client.put("/documents/local/two.yaml", json={"text": dashboard("two"), "expected_revision": 1}).json()
    assert again["status"] == "unchanged" and again["warnings"] == []

    refused = client.put("/documents/local/bad.yaml", json={"text": "id: [x\n"})
    error = error_of(refused)
    assert refused.status_code == 422 and "warnings" not in refused.json()
    assert {i["level"] for i in error["issues"]} == {"error"}


def test_a_file_source_save_returns_warnings_too(api):
    client = manager(api)
    add_path_source(client, api)
    saved = client.put("/documents/d/tech.yaml", json={"text": with_access()}).json()
    assert saved["status"] == "saved" and saved["warnings"][0]["code"] == "permission_undeclared"


def test_stored_errors_and_the_sync_report_carry_levels(api):
    (api.root / "broken.yaml").write_text(BROKEN)
    client = manager(api)
    add_path_source(client, api)
    report = client.post("/sources/d/sync").json()
    assert {i["level"] for i in report["rejected"]["broken.yaml"]} == {"error"}
    doc = client.get("/documents/d/broken.yaml").json()
    assert {i["level"] for i in doc["error"]} == {"error"}
    listed = {(d["source"], d["path"]): d for d in client.get("/documents").json()["documents"]}
    entry = listed[("d", "broken.yaml")]
    assert {i["level"] for i in entry["error"]} == {"error"}
    assert {i["level"] for p in entry["problems"] for i in p["issues"]} <= {"error"}


def test_issues_stored_before_levels_existed_read_as_errors(api):
    client = manager(api)
    add_path_source(client, api)
    old = [{"path": "id", "line": 1, "column": 1, "message": "old", "code": "required"}]
    repository.record_document_error("d", "old.yaml", kind="dashboard", issues=old, rejected_hash="a" * 64)
    doc = client.get("/documents/d/old.yaml").json()
    assert doc["error"] == [{**old[0], "level": "error"}]
    assert repository.get_document("d", "old.yaml")["error"] == old, "nothing is migrated"


def test_a_report_without_rejections_stays_empty():
    assert SyncReport("x").as_dict()["rejected"] == {}


def test_every_code_the_api_emits_is_a_known_issue_code(api):
    client = manager(api)
    seen = set()
    for text in ("id: [x\n", "", "- 1\n", with_access(), dashboard() + "bogus: 1\n"):
        seen |= {i["code"] for i in client.post("/documents/validate", json={"text": text}).json()["issues"]}
    assert seen and seen <= ISSUE_CODES


def test_validate_does_not_block_the_event_loop(api, monkeypatch):
    import threading

    names = []
    real = repository.list_sources

    def spy():
        names.append(threading.current_thread() is threading.main_thread())
        return real()

    monkeypatch.setattr(repository, "list_sources", spy)
    manager(api).post("/documents/validate", json={"text": with_access()})
    assert names and not any(names), "the sources are read off the loop"


def test_access_document_validation_has_no_permission_warnings(api):
    body = manager(api).post("/documents/validate", json={"text": ACCESS, "path": "access.yaml"}).json()
    assert body["ok"] is True and body["issues"] == []
