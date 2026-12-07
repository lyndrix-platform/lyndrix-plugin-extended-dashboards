"""The wall dashboard as a dashboard document, kept in step with the legacy one."""

import pytest

from app.logic import repository, wall
from app.logic.catalog import Catalog
from app.logic.sources import SourcesService
from app.model.card_schema import CardRegistry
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


def test_the_legacy_configuration_becomes_local_wall_yaml_once(make, example_yaml):
    repository.save_config_doc(example_yaml, "operator")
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
    assert wall.is_derived()
    assert service.catalog.get("wall").path == "wall.yaml"
    assert repository.get_document("local", "wall.legacy.yaml")["content"] == example_yaml  # the original stays

    # Deleted on purpose: a later start does not bring it back.
    repository.delete_document("local", "wall.yaml")
    repository.delete_meta(wall.FLAG_KEY)
    second, _ = make()
    run(second.start("again"))
    assert wall_doc() is None


def test_nothing_to_convert_without_a_legacy_document(make):
    service, _ = make()
    run(service.start("test"))
    assert wall_doc() is None and not wall.is_derived()


def test_an_existing_dashboard_wall_is_not_replaced(make, example_yaml):
    repository.create_source("team", "path", {"path": "/srv/x"})
    repository.upsert_document(
        "team", "wall.yaml", kind="dashboard", content=dashboard("wall"), updated_by="x", dashboard_id="wall"
    )
    repository.save_config_doc(example_yaml, "operator")
    service, _ = make()
    run(service.start("test"))
    assert wall_doc() is None and not wall.is_derived()


def test_while_derived_every_legacy_save_regenerates_the_dashboard(make, example_yaml):
    repository.save_config_doc(example_yaml, "operator")
    service, ctx = make()
    run(service.start("test"))
    ctx.events.clear()
    version = repository.documents_version()

    repository.save_config_doc(example_yaml.replace("Musterhaus", "Neuhaus"), "alice")  # what today's UI does
    doc = wall_doc()
    assert "title: Neuhaus" in doc["content"] and doc["revision"] == 2 and doc["updated_by"] == "alice"
    assert repository.documents_version() == version + 1
    (event,) = [e for e in ctx.events if e[0] == "extended_dashboards:documents_changed"]
    assert event[1] == {"source": "local", "version": version + 1} and event[2] is True

    repository.save_config_doc(example_yaml.replace("Musterhaus", "Neuhaus"), "alice")  # no change: no event
    assert len(ctx.events) == 1


def test_saving_wall_yaml_by_hand_ends_the_derivation(make, example_yaml):
    repository.save_config_doc(example_yaml, "operator")
    service, _ = make()

    async def scenario():
        await service.start("test")
        current = wall_doc()
        hand = current["content"].replace("Musterhaus", "Von Hand")
        return await service.save_document("local", "wall.yaml", hand, "alice", expected_revision=current["revision"])

    assert run(scenario()).ok and not wall.is_derived()
    repository.save_config_doc(example_yaml.replace("Musterhaus", "Legacy neu"), "bob")
    assert "title: Von Hand" in wall_doc()["content"]  # the legacy document no longer feeds it


def test_deleting_wall_yaml_through_the_editor_also_ends_the_derivation(make, example_yaml):
    repository.save_config_doc(example_yaml, "operator")
    service, _ = make()

    async def scenario():
        await service.start("test")
        return await service.delete_document("local", "wall.yaml", "alice", expected_revision=1)

    assert run(scenario()).ok and not wall.is_derived()
    repository.save_config_doc(example_yaml.replace("Musterhaus", "X"), "bob")
    assert wall_doc() is None


def test_a_failed_conversion_never_blocks_the_legacy_save_and_is_visible_in_status(make, example_yaml):
    repository.save_config_doc(example_yaml, "operator")
    service, _ = make()
    run(service.start("test"))
    before = wall_doc()["content"]

    saved = repository.save_config_doc("title: [not a configuration\n", "alice")  # the legacy save itself works
    assert saved["changed"] and repository.get_document("local", "wall.legacy.yaml")["content"].startswith(
        "title: [not"
    )
    assert wall_doc()["content"] == before and wall.is_derived()

    extra = run(service.status_extra())
    assert extra["wall_derivation"]["error"]

    repository.save_config_doc(example_yaml.replace("Musterhaus", "Fixed"), "alice")  # fixed: error clears
    assert "title: Fixed" in wall_doc()["content"]
    assert run(service.status_extra())["wall_derivation"]["error"] is None


def test_a_failed_first_conversion_does_not_block_the_start_and_is_retried(make, example_yaml):
    repository.save_config_doc("title: [broken\n", "operator")
    service, _ = make()
    run(service.start("test"))
    assert service.is_ready and wall_doc() is None and not wall.is_derived()
    assert run(service.status_extra())["wall_derivation"]["error"]

    repository.save_config_doc(example_yaml, "operator")  # operator repairs the legacy document
    again, _ = make()
    run(again.start("next start"))
    assert wall_doc() is not None and wall.is_derived()
    assert run(again.status_extra())["wall_derivation"]["error"] is None
