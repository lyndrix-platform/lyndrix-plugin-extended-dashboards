"""Document storage: history of db documents, optimistic concurrency, version counter."""

import pytest

from app.logic import repository
from app.logic.repository import REVISIONS_KEPT, Conflict
from tests.legacy_support import store_legacy
from tests.sources_support import dashboard


def put(text, by="alice", **kw):
    return repository.upsert_document(
        "local", "tech.yaml", kind="dashboard", content=text, updated_by=by, dashboard_id="tech", **kw
    )


def test_a_db_document_keeps_a_history(db):
    for number in range(3):
        put(dashboard(title=f"v{number}"), by=f"user{number}")
    revisions = repository.list_revisions("local", "tech.yaml")
    assert [r["revision"] for r in revisions] == [3, 2, 1]
    assert [r["updated_by"] for r in revisions] == ["user2", "user1", "user0"]
    assert "content" not in revisions[0]
    assert "v1" in repository.get_revision("local", "tech.yaml", 2)["content"]


def test_identical_content_adds_no_revision(db):
    put(dashboard())
    put(dashboard(), by="bob")
    assert [r["revision"] for r in repository.list_revisions("local", "tech.yaml")] == [1]


def test_only_the_newest_twenty_revisions_are_kept(db):
    for number in range(REVISIONS_KEPT + 5):
        put(dashboard(title=f"v{number}"))
    revisions = [r["revision"] for r in repository.list_revisions("local", "tech.yaml")]
    assert revisions == list(range(REVISIONS_KEPT + 5, 5, -1)) and len(revisions) == REVISIONS_KEPT
    with pytest.raises(repository.NotFound):
        repository.get_revision("local", "tech.yaml", 5)
    assert repository.get_document("local", "tech.yaml")["revision"] == REVISIONS_KEPT + 5


def test_git_and_path_sources_keep_no_history(db):
    repository.create_source("g", "git", {"url": "https://git.example.invalid/t/x.git"})
    repository.upsert_document("g", "a.yaml", kind="dashboard", content=dashboard("a"), updated_by="sync:g")
    assert repository.list_revisions("g", "a.yaml") == []
    with pytest.raises(repository.NotFound):
        repository.get_revision("g", "a.yaml", 1)


def test_a_document_older_than_the_history_still_lists_its_current_revision(db):
    store_legacy("a: 1\n", "tester")  # goes through upsert, so it has a row...
    from sqlalchemy import delete

    from app.model.models import DocumentRevision

    with repository.database.get_session() as session:  # ...remove it: the takeover wrote none
        session.execute(delete(DocumentRevision))
        session.commit()
    revisions = repository.list_revisions("local", "wall.legacy.yaml")
    assert [r["revision"] for r in revisions] == [1]
    assert repository.get_revision("local", "wall.legacy.yaml", 1)["content"] == "a: 1\n"


def test_deleting_a_document_removes_its_history(db):
    put(dashboard())
    put(dashboard(title="x"))
    assert repository.delete_document("local", "tech.yaml") is True
    assert repository.delete_document("local", "tech.yaml") is False
    from sqlalchemy import func, select

    from app.model.models import DocumentRevision

    with repository.database.get_session() as session:
        assert session.scalar(select(func.count()).select_from(DocumentRevision)) == 0


def test_a_stale_revision_is_a_conflict_not_an_overwrite(db):
    put(dashboard(title="one"))
    put(dashboard(title="two"), expected_revision=1)
    with pytest.raises(Conflict) as info:
        put(dashboard(title="mine"), expected_revision=1)
    assert info.value.revision == 2
    assert "two" in repository.get_document("local", "tech.yaml")["content"]


def test_the_hash_can_be_the_precondition_too(db):
    first = put(dashboard(title="one"))
    with pytest.raises(Conflict):
        put(dashboard(title="x"), expected_hash="0" * 64)
    put(dashboard(title="x"), expected_hash=first["content_hash"])


def test_creating_requires_that_the_document_does_not_exist(db):
    put(dashboard(), require_expected=True)
    with pytest.raises(Conflict):
        put(dashboard(title="again"), require_expected=True)
    with pytest.raises(Conflict):
        put(dashboard(title="again"), expected_revision=0)
    with pytest.raises(Conflict):
        repository.upsert_document(
            "local", "other.yaml", kind="dashboard", content="x", updated_by="a", expected_revision=3
        )


def test_the_version_counter_rises_and_is_shared(db):
    assert repository.documents_version() == 0
    assert [repository.bump_version() for _ in range(3)] == [1, 2, 3]
    assert repository.documents_version() == 3


def test_deleting_a_source_takes_its_documents_and_history_along(db):
    repository.create_source("t", "db", {})
    repository.upsert_document("t", "a.yaml", kind="dashboard", content=dashboard("a"), updated_by="x")
    assert repository.delete_source("t") == 1
    assert repository.get_document("t", "a.yaml") is None
    with pytest.raises(repository.Invalid):
        repository.delete_source("local")
    with pytest.raises(repository.NotFound):
        repository.delete_source("nope")


def test_source_names_are_unique(db):
    repository.create_source("t", "db", {})
    with pytest.raises(repository.Invalid):
        repository.create_source("t", "db", {})


def test_the_error_column_is_added_to_an_older_table(db):
    from sqlalchemy import text

    from app.model import database

    with database.db_instance.engine.begin() as connection:
        connection.execute(text("ALTER TABLE extended_dashboards_documents DROP COLUMN error_hash"))
    database.ensure_tables()
    database.ensure_tables()  # idempotent
    assert repository.record_document_error("local", "x.yaml", kind="dashboard", issues=[], rejected_hash="h")
