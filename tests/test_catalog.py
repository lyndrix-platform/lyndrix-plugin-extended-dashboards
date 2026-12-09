"""The catalog: complete immutable snapshots, duplicate ids, rebuilds, callbacks."""

import asyncio

import pytest

from app.logic import repository
from app.logic.catalog import Catalog
from app.logic.ingest import ingest
from app.model.card_schema import CardRegistry
from tests.legacy_support import store_legacy
from tests.sources_support import ACCESS, dashboard, run

REGISTRY = CardRegistry.builtin()


def store(source, files):
    ingest(source, files, registry=REGISTRY, updated_by="t")


@pytest.fixture()
def sources(db):
    repository.create_source("team", "path", {"path": "/srv/x"})
    repository.create_source("zeta", "path", {"path": "/srv/z"})


def rebuilt(catalog=None):
    catalog = catalog or Catalog(REGISTRY)
    run(catalog.rebuild())
    return catalog


def test_entries_carry_model_source_and_revision(sources):
    store("team", {"tech.yaml": dashboard(), "access.yaml": ACCESS})
    repository.upsert_document(
        "local", "mine.yaml", kind="dashboard", content=dashboard("mine"), updated_by="a", dashboard_id="mine"
    )
    catalog = rebuilt()
    entry = catalog.get("tech")
    assert (entry.id, entry.source, entry.source_type, entry.path, entry.revision) == (
        "tech",
        "team",
        "path",
        "tech.yaml",
        1,
    )
    assert entry.writable is False and entry.model.title == "Technik" and entry.updated_at is not None
    assert catalog.get("mine").writable is True and catalog.get("mine").source_type == "db"
    assert [e.id for e in catalog.dashboards()] == ["mine", "tech"] or [e.id for e in catalog.dashboards()] == [
        "tech",
        "mine",
    ]
    assert [source for source, _model in catalog.access_documents()] == ["team"]
    assert catalog.access_documents()[0][1].permission_ids == {"dash.tech.view"}
    assert catalog.get("nope") is None


def test_the_legacy_document_is_not_a_dashboard(db):
    store_legacy("whatever: 1\n", "tester")
    assert rebuilt().dashboards() == []


def test_duplicate_ids_first_source_wins_and_the_later_one_is_a_problem(sources):
    store("zeta", {"a.yaml": dashboard("same", "Zeta")})
    store("team", {"b.yaml": dashboard("same", "Team")})
    catalog = rebuilt()
    assert catalog.get("same").source == "team"  # created first = lower source id
    (problem,) = [p for p in catalog.problems() if p.kind == "duplicate_id"]
    assert (problem.source, problem.path) == ("zeta", "a.yaml") and "team/b.yaml" in problem.message


def test_a_rejected_newer_version_is_a_problem_but_the_old_one_is_served(sources):
    store("team", {"tech.yaml": dashboard()})
    store("team", {"tech.yaml": "id: [broken\n"})
    catalog = rebuilt()
    assert catalog.get("tech").model.title == "Technik"
    (problem,) = catalog.problems()
    assert problem.kind == "rejected" and problem.issues and "last valid" in problem.message
    assert problem.as_dict()["since"] is not None


def test_a_never_valid_document_is_only_a_problem(sources):
    store("team", {"new.yaml": "junk: 1\n"})
    catalog = rebuilt()
    assert catalog.dashboards() == [] and [p.kind for p in catalog.problems()] == ["rejected"]


def test_a_stored_document_the_registry_no_longer_knows_is_not_served(sources):
    store("team", {"tech.yaml": dashboard()})

    async def scenario():
        catalog = Catalog(REGISTRY)
        await catalog.rebuild()
        assert catalog.get("tech")
        catalog.set_registry(CardRegistry({}, REGISTRY.features))  # changing it triggers the rebuild
        await catalog.wait_idle()
        return catalog

    catalog = run(scenario())
    assert catalog.get("tech") is None
    (problem,) = catalog.problems()
    assert problem.kind == "invalid" and problem.issues


def test_the_snapshot_is_immutable_and_swapped_whole(sources):
    store("team", {"tech.yaml": dashboard()})
    catalog = rebuilt()
    before = catalog.snapshot
    with pytest.raises(TypeError):
        before.by_id["x"] = None  # type: ignore[index]
    with pytest.raises(AttributeError):
        before.version = 9  # type: ignore[misc]
    store("team", {"tech.yaml": dashboard(), "more.yaml": dashboard("more")})
    repository.bump_version()
    run(catalog.rebuild())
    assert catalog.snapshot is not before
    assert [e.id for e in before.dashboards] == ["tech"]  # readers holding the old one are unaffected
    assert catalog.version == 1 and len(catalog.dashboards()) == 2


def test_readers_never_see_a_half_built_snapshot(sources):
    store("team", {"tech.yaml": dashboard()})
    seen = []

    async def scenario():
        catalog = Catalog(REGISTRY)
        await catalog.rebuild()
        store("team", {"tech.yaml": dashboard(), "more.yaml": dashboard("more")})

        async def reader():
            for _ in range(200):
                snap = catalog.snapshot
                seen.append((len(snap.dashboards), len(snap.by_id)))
                await asyncio.sleep(0)

        await asyncio.gather(catalog.rebuild(), reader())

    run(scenario())
    assert all(a == b for a, b in seen) and {a for a, _ in seen} <= {1, 2}


def test_bursts_of_requests_are_coalesced_into_few_rebuilds(sources):
    async def scenario():
        catalog = Catalog(REGISTRY)
        for _ in range(50):
            catalog.request_rebuild()
            await asyncio.sleep(0)
        await catalog.wait_idle()
        return catalog.rebuilds

    assert 1 <= run(scenario()) <= 2


def test_subscribers_are_called_after_every_rebuild_and_can_unsubscribe(sources):
    calls = []

    async def scenario():
        catalog = Catalog(REGISTRY)
        stop = catalog.subscribe(lambda snap: calls.append(snap.version))
        catalog.subscribe(lambda snap: 1 / 0)  # a failing subscriber must not break the others
        await catalog.rebuild()
        repository.bump_version()
        await catalog.rebuild()
        stop()
        await catalog.rebuild()

    run(scenario())
    assert calls == [0, 1]


def test_a_failing_load_keeps_the_previous_snapshot(sources):
    store("team", {"tech.yaml": dashboard()})
    state = {"fail": False}

    def loader():
        if state["fail"]:
            raise RuntimeError("database away")
        return repository.load_catalog_rows()

    async def scenario():
        catalog = Catalog(REGISTRY, loader=loader)
        await catalog.rebuild()
        state["fail"] = True
        catalog.request_rebuild()
        await catalog.wait_idle()
        return catalog

    catalog = run(scenario())
    assert catalog.get("tech") is not None


def test_unchanged_documents_are_validated_once(sources, monkeypatch):
    store("team", {"tech.yaml": dashboard()})
    from app.logic import catalog as catalog_module

    count = {"n": 0}
    real = catalog_module.validate_full

    def counting(*args, **kwargs):
        count["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(catalog_module, "validate_full", counting)

    async def scenario():
        catalog = Catalog(REGISTRY)
        await catalog.rebuild()
        await catalog.rebuild()
        await catalog.rebuild()

    run(scenario())
    assert count["n"] == 1
