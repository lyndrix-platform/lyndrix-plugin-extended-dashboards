"""One ingest step for every source: valid, invalid, unchanged-invalid, removed."""

import pytest

from app.logic import repository
from app.logic.ingest import ingest
from app.model.card_schema import CardRegistry
from app.model.migration import content_hash
from app.model.models import Source
from tests.legacy_support import store_legacy
from tests.sources_support import ACCESS, dashboard

REGISTRY = CardRegistry.builtin()


@pytest.fixture()
def src(db):
    repository.create_source("team", "path", {"path": "/srv/x", "has_secret": False})
    return "team"


def sync(files, errors=None, source="team", **kw):
    return ingest(source, files, registry=REGISTRY, file_errors=errors, updated_by="sync:team", **kw)


def test_valid_documents_are_stored_with_their_kind_and_id(src):
    report = sync({"tech.yaml": dashboard(), "access.yaml": ACCESS})
    assert sorted(report.created) == ["access.yaml", "tech.yaml"] and report.changed
    tech = repository.get_document("team", "tech.yaml")
    assert (tech["kind"], tech["dashboard_id"], tech["revision"], tech["error"]) == ("dashboard", "tech", 1, None)
    assert tech["content_hash"] == content_hash(dashboard()) and tech["updated_by"] == "sync:team"
    assert repository.get_document("team", "access.yaml")["kind"] == "access"


def test_unchanged_files_change_nothing(src):
    sync({"tech.yaml": dashboard()})
    report = sync({"tech.yaml": dashboard()})
    assert report.unchanged == ["tech.yaml"] and not report.changed
    assert repository.get_document("team", "tech.yaml")["revision"] == 1


def test_a_changed_valid_file_is_a_new_revision(src):
    sync({"tech.yaml": dashboard()})
    report = sync({"tech.yaml": dashboard(title="Neu")})
    assert report.updated == ["tech.yaml"]
    assert repository.get_document("team", "tech.yaml")["revision"] == 2


def test_an_invalid_newer_version_keeps_the_last_valid_one_and_records_the_error(src):
    sync({"tech.yaml": dashboard()})
    broken = dashboard() + "  bogus: true\n"
    report = sync({"tech.yaml": broken})
    doc = repository.get_document("team", "tech.yaml")
    assert doc["content"] == dashboard() and doc["revision"] == 1
    assert doc["error_hash"] == content_hash(broken) and doc["error_at"] is not None
    assert report.rejected["tech.yaml"] and report.changed
    issue = doc["error"][0]
    assert {"path", "line", "column", "message", "code"} <= set(issue) and issue["line"] is not None


def test_an_unchanged_broken_file_is_not_validated_or_reported_again(src, monkeypatch):
    broken = "id: [unterminated\n"
    first = sync({"tech.yaml": broken})
    assert first.changed
    at = repository.get_document("team", "tech.yaml")["error_at"]

    from app.logic import ingest as ingest_module

    def boom(*_a, **_k):
        raise AssertionError("validated again")

    monkeypatch.setattr(ingest_module, "validate_text", boom)
    second = sync({"tech.yaml": broken})
    assert not second.changed and "tech.yaml" in second.rejected
    assert repository.get_document("team", "tech.yaml")["error_at"] == at


def test_a_new_broken_text_replaces_the_recorded_error(src):
    sync({"tech.yaml": "id: [a\n"})
    sync({"tech.yaml": "id: [b\n"})
    assert repository.get_document("team", "tech.yaml")["error_hash"] == content_hash("id: [b\n")


def test_a_never_valid_document_is_a_placeholder_with_an_error(src):
    sync({"new.yaml": "nonsense: true\n"})
    doc = repository.get_document("team", "new.yaml")
    assert (doc["revision"], doc["content"], doc["dashboard_id"]) == (0, "", None) and doc["error"]
    sync({"new.yaml": dashboard("new")})
    doc = repository.get_document("team", "new.yaml")
    assert (doc["revision"], doc["error"], doc["error_hash"]) == (1, None, None)


def test_fixing_the_file_clears_the_error_and_reverting_to_the_stored_text_too(src):
    sync({"tech.yaml": dashboard()})
    sync({"tech.yaml": "id: [a\n"})
    assert repository.get_document("team", "tech.yaml")["error"]
    report = sync({"tech.yaml": dashboard()})  # back to the stored valid text
    assert report.unchanged == ["tech.yaml"] and report.changed
    doc = repository.get_document("team", "tech.yaml")
    assert doc["error"] is None and doc["revision"] == 1


def test_a_file_that_disappeared_removes_its_document(src):
    sync({"a.yaml": dashboard("a"), "b.yaml": dashboard("b")})
    report = sync({"a.yaml": dashboard("a")})
    assert report.removed == ["b.yaml"] and report.changed
    assert repository.get_document("team", "b.yaml") is None


def test_an_empty_source_never_deletes_everything_implicitly(src):
    sync({"a.yaml": dashboard("a")})
    report = sync({})
    assert report.removed == [] and "delete them explicitly" in report.notes[0]
    assert repository.get_document("team", "a.yaml") is not None


def test_an_unreadable_file_counts_as_present_and_gets_an_error(src):
    sync({"a.yaml": dashboard("a")})
    report = sync({}, {"a.yaml": "is larger than 128 KiB"})
    assert report.removed == [] and "a.yaml" in report.rejected
    doc = repository.get_document("team", "a.yaml")
    assert doc["revision"] == 1 and "larger than 128 KiB" in doc["error"][0]["message"]
    again = sync({}, {"a.yaml": "is larger than 128 KiB"})
    assert not again.changed


def test_the_legacy_document_is_not_touched_by_a_sync_of_its_source(db):
    store_legacy("whatever: 1\n", "tester")
    ingest("local", {}, registry=REGISTRY)
    assert repository.get_document("local", "wall.legacy.yaml") is not None


def test_updated_by_can_be_set_per_path(src):
    sync({"a.yaml": dashboard("a"), "b.yaml": dashboard("b")}, updated_by_for={"b.yaml": "alice"})
    assert repository.get_document("team", "a.yaml")["updated_by"] == "sync:team"
    assert repository.get_document("team", "b.yaml")["updated_by"] == "alice"


def test_the_card_registry_is_what_validates(src):
    only_sensor = CardRegistry({k: v for k, v in REGISTRY.cards.items() if k == "sensor"}, REGISTRY.features)
    text = dashboard().replace("type: sensor", "type: clock").replace("        entity: sensor.power\n", "")
    assert not sync({"x.yaml": text}).rejected
    other = ingest("team", {"y.yaml": text}, registry=only_sensor, updated_by="t")
    assert "y.yaml" in other.rejected


def test_source_rows_are_independent(db):
    repository.create_source("one", "path", {"path": "/srv/1"})
    repository.create_source("two", "path", {"path": "/srv/2"})
    sync({"a.yaml": dashboard("a")}, source="one")
    sync({}, source="two")
    assert repository.get_document("one", "a.yaml") is not None
    assert repository.get_document("two", "a.yaml") is None
    assert Source  # the model import documents what the fixtures create
