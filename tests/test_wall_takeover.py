"""An old wall configuration becomes a dashboard document once; after that it is left alone."""

import pytest

from app.logic import repository
from app.logic.catalog import Catalog
from app.logic.sources import SourceError, SourcesService
from app.model.card_schema import CardRegistry
from tests.legacy_support import legacy_doc, store_legacy
from tests.sources_support import SourcesCtx, dashboard, run

REGISTRY = CardRegistry.builtin()


@pytest.fixture()
def make(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))

    def build():
        ctx = SourcesCtx()
        service = SourcesService(Catalog(REGISTRY))
        service.set_context(ctx)
        return service, ctx

    return build


def wall_doc():
    return repository.get_document("local", "wall.yaml")


def test_an_installation_with_only_the_old_document_gets_its_dashboard_once(make, example_yaml):
    """The upgrade case: nothing but ``wall.legacy.yaml`` is stored."""
    store_legacy(example_yaml)
    service, _ctx = make()
    run(service.start("test"))
    doc = wall_doc()
    assert (doc["kind"], doc["dashboard_id"], doc["updated_by"], doc["revision"]) == (
        "dashboard",
        "wall",
        "migration",
        1,
    )
    assert "title: Musterhaus" in doc["content"]
    assert service.catalog.get("wall").path == "wall.yaml"
    assert legacy_doc()["content"] == example_yaml  # the original stays; nothing deletes it

    # Deleted on purpose: a later start does not bring it back.
    repository.delete_document("local", "wall.yaml")
    second, _ = make()
    run(second.start("again"))
    assert wall_doc() is None


def test_nothing_to_convert_without_an_old_document(make):
    service, _ = make()
    run(service.start("test"))
    assert wall_doc() is None and legacy_doc() is None


def test_an_existing_dashboard_wall_is_not_replaced(make, example_yaml):
    repository.create_source("team", "path", {"path": "/srv/x"})
    repository.upsert_document(
        "team", "wall.yaml", kind="dashboard", content=dashboard("wall"), updated_by="x", dashboard_id="wall"
    )
    store_legacy(example_yaml)
    service, _ = make()
    run(service.start("test"))
    assert wall_doc() is None


def test_the_converted_dashboard_is_an_ordinary_document(make, example_yaml):
    """Editing ``wall.yaml`` works like any document, and the old one no longer feeds it."""
    store_legacy(example_yaml)
    service, _ = make()

    async def scenario():
        await service.start("test")
        current = wall_doc()
        hand = current["content"].replace("Musterhaus", "Von Hand")
        return await service.save_document("local", "wall.yaml", hand, "alice", expected_revision=current["revision"])

    assert run(scenario()).ok
    again, _ = make()
    run(again.start("next start"))
    assert "title: Von Hand" in wall_doc()["content"]


def test_the_old_document_cannot_be_written_or_restored_but_deleted(make, example_yaml):
    store_legacy(example_yaml)
    service, ctx = make()
    run(service.start("test"))
    revision = legacy_doc()["revision"]

    with pytest.raises(SourceError) as refused:
        run(service.save_document("local", "wall.legacy.yaml", example_yaml, "alice", expected_revision=revision))
    assert refused.value.code == "invalid_path" and "no longer supported" in str(refused.value)
    with pytest.raises(SourceError):
        run(service.restore_revision("local", "wall.legacy.yaml", 1, "alice", expected_revision=revision))
    with pytest.raises(SourceError):  # and none can be created
        run(service.save_document("local", "other.legacy.yaml", example_yaml, "alice"))

    # A wrong revision is a conflict like for any document; the right one deletes it.
    assert (
        run(service.delete_document("local", "wall.legacy.yaml", "alice", expected_revision=revision + 1)).ok is False
    )
    assert legacy_doc() is not None
    ctx.events.clear()
    result = run(service.delete_document("local", "wall.legacy.yaml", "alice", expected_revision=revision))
    assert result.ok and legacy_doc() is None
    assert [e[0] for e in ctx.events] == ["extended_dashboards:documents_changed"]
    # The dashboard made from it stays, also across the next start.
    again, _ = make()
    run(again.start("next start"))
    assert wall_doc() is not None and again.catalog.get("wall") is not None


def test_a_failed_first_conversion_does_not_block_the_start_and_is_retried(make, example_yaml):
    store_legacy("title: [broken\n")
    service, _ = make()
    run(service.start("test"))
    assert service.is_ready and wall_doc() is None
    assert run(service.status_extra())["wall_derivation"]["error"]

    # Repaired (by hand in the database, or by a restored backup): the next start converts it.
    store_legacy(example_yaml)
    again, _ = make()
    run(again.start("next start"))
    assert wall_doc() is not None
    assert run(again.status_extra())["wall_derivation"]["error"] is None
