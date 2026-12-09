"""Sources and documents: revisions, uniqueness, bootstrap of the built-in source."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.logic import repository
from app.model import database
from app.model.models import Document, Source
from tests.legacy_support import legacy_doc, store_legacy


def test_local_source_is_bootstrapped_once(db):
    database.ensure_tables()
    database.ensure_tables()
    with database.get_session() as session:
        sources = session.scalars(select(Source)).all()
    assert [(s.name, s.type, s.config) for s in sources] == [("local", "db", "{}")]
    assert repository.get_source("local")["type"] == "db"
    assert repository.get_source("nope") is None


def test_revision_rises_only_when_the_content_changes(db):
    first = repository.upsert_document("local", "a.yaml", kind="dashboard", content="a: 1\n", updated_by="alex")
    assert (first["revision"], first["changed"]) == (1, True)

    same = repository.upsert_document("local", "a.yaml", kind="dashboard", content="a: 1\n", updated_by="sam")
    assert (same["revision"], same["changed"], same["updated_by"]) == (1, False, "alex")

    changed = repository.upsert_document("local", "a.yaml", kind="dashboard", content="a: 2\n", updated_by="sam")
    assert (changed["revision"], changed["changed"], changed["updated_by"]) == (2, True, "sam")
    assert changed["content_hash"] != first["content_hash"]
    assert repository.get_document("local", "a.yaml")["content"] == "a: 2\n"


def test_a_stored_error_is_cleared_by_the_next_accepted_change(db):
    repository.upsert_document("local", "a.yaml", kind="dashboard", content="a: 1\n", updated_by="x")
    with database.get_session() as session:
        doc = session.scalar(select(Document))
        doc.error = '{"message": "bad"}'
        session.commit()
    assert repository.get_document("local", "a.yaml")["error"] == {"message": "bad"}
    repository.upsert_document("local", "a.yaml", kind="dashboard", content="a: 2\n", updated_by="x")
    assert repository.get_document("local", "a.yaml")["error"] is None


def test_documents_are_unique_per_source_and_path(db):
    with database.get_session() as session:
        other = Source(name="second", type="path", config="{}")
        session.add(other)
        session.flush()
        local_id = session.scalar(select(Source.id).where(Source.name == "local"))
        for source_id in (local_id, other.id):  # the same path in two sources is fine
            session.add(Document(source_id=source_id, path="d.yaml", kind="dashboard", content="x", content_hash="h"))
        session.commit()
        session.add(Document(source_id=local_id, path="d.yaml", kind="dashboard", content="y", content_hash="h2"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_deleting_a_source_removes_its_documents(db):
    repository.upsert_document("local", "a.yaml", kind="dashboard", content="a", updated_by="x")
    with database.get_session() as session:
        session.delete(session.scalar(select(Source).where(Source.name == "local")))
        session.commit()
    assert repository.list_documents() == []


def test_upsert_into_an_unknown_source_is_refused(db):
    with pytest.raises(repository.NotFound):
        repository.upsert_document("missing", "a.yaml", kind="dashboard", content="a", updated_by="x")


def test_list_documents_filters(db):
    repository.upsert_document("local", "b.yaml", kind="dashboard", content="b", updated_by="x", dashboard_id="b")
    repository.upsert_document("local", "access.yaml", kind="access", content="c", updated_by="x")
    assert [d["path"] for d in repository.list_documents(kind="dashboard")] == ["b.yaml"]
    assert [d["path"] for d in repository.list_documents(source="local")] == ["access.yaml", "b.yaml"]
    assert repository.list_documents(source="other") == []


def test_long_content_is_stored_whole(db):
    big = "k: " + "x" * 200_000 + "\n"
    repository.upsert_document("local", "big.yaml", kind="dashboard", content=big, updated_by="x")
    assert repository.get_document("local", "big.yaml")["content"] == big


def test_legacy_configuration_lives_in_one_document(db):
    assert legacy_doc() is None
    saved = store_legacy("version: 1\n", "alex")
    doc = repository.get_document("local", "wall.legacy.yaml")
    assert (doc["kind"], doc["dashboard_id"], doc["revision"]) == ("legacy", "wall", 1)
    assert saved["content_hash"] == legacy_doc()["content_hash"]
