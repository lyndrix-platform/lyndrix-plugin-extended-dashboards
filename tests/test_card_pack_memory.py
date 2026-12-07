"""The memory of card package types in the shared database: after a restart a type that a package
once brought is "missing" (card omitted, dashboard served) instead of "unknown" (dashboard not
served), until the package announces itself again."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

from app.logic import repository
from app.logic.cardpacks import CARDS, CardPackBook, CardPackRuntime, limits
from app.logic.catalog import Catalog
from app.logic.host import DashboardHost
from app.model.card_schema import CardRegistry
from app.model.dashboard import validate_dashboard_text
from app.testing.bus import MemoryBus
from tests.host_support import HostCtx
from tests.test_card_packs import Clock, entry, message
from tests.test_card_packs_dashboards import GAUGE, MIXED, THERMO, THERMOSTAT, announcement

BUILTIN = CardRegistry.builtin()
KEY = limits.MEMORY_KEY


def stored(**packs):
    return {"v": 1, "packs": packs}


def put(db_value: dict | str) -> None:
    repository.set_meta(KEY, db_value if isinstance(db_value, str) else json.dumps(db_value))


def types_of(snapshot):
    return [c.type for c in snapshot.dashboards[0].model.cards]


class Instance:
    """One core instance: a host with its own catalog, bus and plugin world, on the shared database."""

    def __init__(self, active=(), **options):
        self.bus = MemoryBus()
        self.active = set(active)
        self.catalog = Catalog(BUILTIN)
        self.options = {
            "plugin_check": lambda p: None if p in self.active else "plugin_not_active",
            "clock": Clock(),
            "sweep_seconds": 3600.0,
            "memory_retry": (0.01,),
            "memory_write_retry": 0.01,
            **options,
        }
        self.host = DashboardHost(self.catalog, recheck_seconds=3600, card_pack_options=self.options)
        self.host.set_context(HostCtx(self.bus, {}))

    @property
    def runtime(self):
        return self.host.cardpacks

    async def flush(self):
        for _ in range(5):
            task = self.runtime._persist_task
            if task is not None and not task.done():
                await task
            await self.catalog.wait_idle()
            await asyncio.sleep(0)


def store_mixed():
    repository.upsert_document(
        "local", "mixed.yaml", kind="dashboard", content=MIXED, updated_by="t", dashboard_id="mixed"
    )


# ── A restart ────────────────────────────────────────────────────────────────


def test_after_a_restart_a_package_card_is_missing_not_unknown_until_the_package_announces(db):
    store_mixed()

    async def scenario():
        first = Instance(active={THERMO})
        await first.host.start()
        await first.host.load_card_memory()
        first.bus.emit(CARDS, announcement())
        await first.flush()
        assert json.loads(repository.get_meta(KEY)) == stored(**{THERMO: ["gauge", "thermostat"]})
        await first.host.stop()

        # The core restarts: a new instance, the package has not announced, the plugin is not even loaded (yet)
        second = Instance(active=set())
        await second.host.start()
        await second.host.load_card_memory()  # what the entrypoint does before the first catalog build
        snapshot = await second.catalog.rebuild()
        assert [e.id for e in snapshot.dashboards] == ["mixed"] and types_of(snapshot) == ["light"]
        (problem,) = snapshot.problems
        assert problem.kind == "card_pack_missing" and problem.as_dict()["issues"][0]["level"] == "warning"
        assert [(p["plugin"], p["state"], p["version"], p["types"]) for p in second.host.card_packs()] == [
            (THERMO, "missing", None, ["gauge", "thermostat"])
        ]
        assert second.host.status_view(manage=False)["dashboards_host"]["card_packs"]["missing"] == 1

        # the package comes up and announces: a full card again, the warning is gone
        second.active.add(THERMO)
        second.bus.emit(CARDS, announcement())
        await second.flush()
        assert types_of(second.catalog.snapshot) == ["light", "thermostat"] and second.catalog.snapshot.problems == ()
        assert second.host.card_packs()[0]["state"] == "active"
        await second.host.stop()
        assert first.bus.errors == [] and second.bus.errors == []

    asyncio.run(scenario())


def test_without_a_memory_the_dashboard_is_unknown_type_as_before(db):
    store_mixed()

    async def scenario():
        fresh = Instance()
        await fresh.host.start()
        await fresh.host.load_card_memory()
        snapshot = await fresh.catalog.rebuild()
        assert snapshot.dashboards == () and [p.kind for p in snapshot.problems] == ["invalid"]
        await fresh.host.stop()

    asyncio.run(scenario())


def test_a_disabled_package_stays_missing_and_the_dashboard_stays_served(db):
    store_mixed()
    put(stored(**{THERMO: ["thermostat"]}))

    async def scenario():
        instance = Instance(active=set())
        await instance.host.start()
        await instance.host.load_card_memory()
        await instance.catalog.rebuild()
        for _ in range(3):
            instance.options["clock"].now += 1000
            instance.runtime._sweep()
        assert types_of(instance.catalog.snapshot) == ["light"]
        assert instance.runtime.view()[0]["state"] == "missing"
        await instance.host.stop()

    asyncio.run(scenario())


def test_the_behaviour_per_state_of_a_type():
    # never seen | remembered and absent | leaving | active  ->  what a dashboard with that card does
    def outcome(registry):
        result = validate_dashboard_text(MIXED, registry)
        return (
            [e.code for e in result.errors],
            [w.code for w in result.warnings],
            [c.type for c in result.model.cards] if result.model else None,
        )

    clock = Clock()
    book = CardPackBook(lambda _p: None, clock=clock, grace=60.0)
    assert outcome(book.registry) == (["unknown_type"], [], None)
    book.remember(stored(**{THERMO: ["thermostat"]}))
    assert outcome(book.registry) == ([], ["card_pack_missing"], ["light"])
    book.announce(message(THERMO, {"thermostat": THERMOSTAT}))
    assert outcome(book.registry) == ([], [], ["light", "thermostat"])
    book.bye(THERMO)
    assert outcome(book.registry) == ([], [], ["light", "thermostat"])
    clock.now += 200
    book.sweep()  # alive: asked once more
    clock.now += 20
    book.sweep()
    assert outcome(book.registry) == ([], ["card_pack_missing"], ["light"])


# ── The database is not ready, or fails ──────────────────────────────────────


def test_a_database_that_is_not_ready_at_start_is_read_later_and_the_catalog_rebuilt(db):
    store_mixed()
    put(stored(**{THERMO: ["thermostat"]}))
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] <= 2:
            raise RuntimeError("Database engine not ready")
        return repository.get_meta(KEY)

    async def scenario():
        instance = Instance(memory_load=flaky, memory_save=lambda text: repository.set_meta(KEY, text))
        await instance.host.start()  # the first read fails; the host starts all the same
        await instance.flush()
        first = await instance.catalog.rebuild()
        assert first.dashboards == (), "today's behaviour while nothing is known"
        for _ in range(100):  # the background retry (10 ms) succeeds on the third read
            await asyncio.sleep(0.02)
            if instance.runtime._memory_loaded:
                break
        await instance.flush()
        assert instance.runtime._memory_loaded and calls["n"] == 3
        assert types_of(instance.catalog.snapshot) == ["light"], "rebuilt with the remembered types"
        await instance.host.stop()

    asyncio.run(scenario())


def test_a_failed_read_never_blocks_start_and_never_overwrites_the_stored_memory(db):
    put(stored(**{THERMO: ["thermostat"]}))
    writes = []

    def broken():
        raise OSError("connection lost")

    async def scenario():
        instance = Instance(memory_load=broken, memory_save=writes.append, memory_retry=(3600.0,))
        await instance.host.start()
        instance.active.add(THERMO)
        instance.bus.emit(CARDS, message(THERMO, {"other": entry()}))
        await instance.flush()
        assert "other" in instance.catalog.registry.cards, "announcements work as before"
        assert writes == [], "nothing is written before the memory was read once"
        await instance.host.stop()

    asyncio.run(scenario())
    assert json.loads(repository.get_meta(KEY)) == stored(**{THERMO: ["thermostat"]})


@pytest.mark.parametrize(
    "junk", ["{not json", "[]", '"x"', json.dumps({"v": 2, "packs": {}}), json.dumps({"v": 1, "packs": 5}), ""]
)
def test_an_unreadable_value_is_treated_as_empty_and_healed_by_the_next_write(db, junk):
    put(junk or "x")
    if not junk:
        repository.delete_meta(KEY)

    async def scenario():
        instance = Instance(active={THERMO})
        await instance.host.start()
        await instance.host.load_card_memory()
        assert instance.runtime._memory_loaded and instance.runtime.view() == []
        instance.bus.emit(CARDS, announcement())
        await instance.flush()
        await instance.host.stop()

    asyncio.run(scenario())
    assert json.loads(repository.get_meta(KEY)) == stored(**{THERMO: ["gauge", "thermostat"]})


def test_a_failed_write_is_retried_and_does_not_disturb_anything(db):
    attempts = []

    def save(text):
        attempts.append(text)
        if len(attempts) == 1:
            raise RuntimeError("1213 deadlock")
        repository.set_meta(KEY, text)

    async def scenario():
        instance = Instance(active={THERMO}, memory_load=lambda: repository.get_meta(KEY), memory_save=save)
        await instance.host.start()
        await instance.host.load_card_memory()
        instance.bus.emit(CARDS, announcement())
        for _ in range(100):
            await asyncio.sleep(0.02)
            if len(attempts) >= 2:
                break
        await instance.flush()
        assert len(attempts) == 2 and instance.bus.errors == []
        await instance.host.stop()

    asyncio.run(scenario())
    assert json.loads(repository.get_meta(KEY)) == stored(**{THERMO: ["gauge", "thermostat"]})


# ── Several instances ────────────────────────────────────────────────────────


def test_two_instances_writing_at_once_leave_one_valid_value_and_no_error(db):
    other = "lyndrix.card.other"

    async def scenario():
        guard = threading.Lock()  # one connection in the test setup: the database serializes the two writers

        def save(text):
            with guard:
                repository.set_meta(KEY, text)

        a = Instance(active={THERMO, other}, memory_save=save)
        b = Instance(active={THERMO, other}, memory_save=save)
        for instance in (a, b):
            await instance.host.start()
            await instance.host.load_card_memory()
        # the same plugins everywhere, but heard in another order; both write at the same time
        a.bus.emit(CARDS, announcement())
        a.bus.emit(CARDS, message(other, {"dial": entry()}))
        b.bus.emit(CARDS, message(other, {"dial": entry()}))
        b.bus.emit(CARDS, announcement())
        await asyncio.gather(a.flush(), b.flush())
        assert a.runtime.book.memory() == b.runtime.book.memory()
        await a.host.stop()
        await b.host.stop()
        assert a.bus.errors == [] and b.bus.errors == []

    asyncio.run(scenario())
    assert json.loads(repository.get_meta(KEY)) == stored(**{THERMO: ["gauge", "thermostat"], other: ["dial"]})


def test_set_meta_is_idempotent_and_survives_the_row_vanishing_between_writers(db):
    # The row is created by whichever instance writes first, replaced by the next one, and may be
    # deleted by an operator; none of these is an error (the real race needs two connections, which
    # the single in-memory SQLite connection of the test setup cannot offer).
    for n in range(3):
        repository.set_meta(KEY, json.dumps(stored(**{THERMO: [f"t{n}"]})))
        repository.set_meta(KEY, json.dumps(stored(**{THERMO: [f"t{n}"]})))
    repository.delete_meta(KEY)
    repository.set_meta(KEY, json.dumps(stored(**{THERMO: ["last"]})))
    assert json.loads(repository.get_meta(KEY))["packs"] == {THERMO: ["last"]}


def test_a_peer_that_wrote_in_between_does_not_confuse_this_instance(db):
    async def scenario():
        instance = Instance(active={THERMO})
        await instance.host.start()
        await instance.host.load_card_memory()
        instance.bus.emit(CARDS, announcement())
        await instance.flush()
        put(stored(**{"lyndrix.card.peer": ["zeta"]}))  # another instance overwrote the row
        instance.bus.emit(CARDS, announcement("1.1.0", {"thermostat": THERMOSTAT, "gauge": GAUGE, "dial": GAUGE}))
        await instance.flush()
        await instance.host.stop()

    asyncio.run(scenario())
    assert json.loads(repository.get_meta(KEY))["packs"] == {
        THERMO: ["dial", "gauge", "thermostat"]
    }, "last writer wins"


# ── A memory is only a memory ────────────────────────────────────────────────


def test_a_remembered_type_never_makes_a_card_valid_or_controllable():
    book = CardPackBook(lambda _p: None)
    book.remember(stored(**{THERMO: ["thermostat"]}))
    registry = book.registry
    assert "thermostat" not in registry.cards, "no schema is kept, so no card can be built from it"
    assert registry.missing == {"thermostat": THERMO}
    result = validate_dashboard_text(MIXED, registry)
    assert [c.type for c in result.model.cards] == ["light"]
    assert all(not use.control or use.entity == "demo/light.kitchen" for c in result.model.cards for use in c.uses)
    assert {e for c in result.model.cards for e in c.entities} == {"demo/light.kitchen"}
    # a card of that type with a config the (unknown) schema would reject is not looked at either
    text = MIXED.replace("label: Hall", "label: 5, bogus: [")
    assert validate_dashboard_text(text, registry).model is None  # a YAML error is still an error
    odd = MIXED.replace("{type: thermostat, entity: light.kitchen, label: Hall}", "{type: thermostat, nonsense: 1}")
    result = validate_dashboard_text(odd, registry)
    assert result.errors == [] and [w.code for w in result.warnings] == ["card_pack_missing"]


def test_a_built_in_name_can_never_be_shadowed_by_a_remembered_entry():
    book = CardPackBook(lambda _p: None)
    assert book.remember(stored(**{THERMO: ["light", "clock", "thermostat"]})) is True
    assert book.registry.missing == {"thermostat": THERMO}
    assert book.registry.cards["light"].plugin is None and book.memory() == {THERMO: ["thermostat"]}
    text = (
        "id: x\ntitle: X\ndefaults: {connector: demo}\n"
        "views:\n  - id: m\n    title: M\n    cards:\n      - {type: light, entity: light.kitchen}\n"
    )
    result = validate_dashboard_text(text, book.registry)
    assert result.errors == [] and result.warnings == []


def test_a_type_taken_by_another_package_is_dropped_from_the_memory():
    book = CardPackBook(lambda _p: None)
    book.remember(stored(**{"lyndrix.card.old": ["gauge", "dial"]}))
    book.announce(message("lyndrix.card.new", {"gauge": entry()}))
    assert book.registry.cards["gauge"].plugin == "lyndrix.card.new"
    assert book.registry.missing == {"dial": "lyndrix.card.old"}
    assert book.memory() == {"lyndrix.card.new": ["gauge"], "lyndrix.card.old": ["dial"]}


def test_what_this_process_heard_wins_over_the_database():
    book = CardPackBook(lambda _p: None)
    book.announce(message("lyndrix.card.new", {"gauge": entry()}))
    book.remember(stored(**{"lyndrix.card.old": ["gauge"]}))
    assert book.registry.cards["gauge"].plugin == "lyndrix.card.new" and book.registry.missing == {}
    assert book.memory() == {"lyndrix.card.new": ["gauge"]}


def test_the_memory_is_bounded_and_malformed_entries_are_skipped():
    huge = {f"lyndrix.card.p{i:03d}": [f"t{j:03d}-{i}" for j in range(200)] for i in range(100)}
    huge.update(
        {
            "lyndrix.plugin.bad": ["x"],
            5: ["x"],
            "lyndrix.card.notalist": "x",
            "lyndrix.card.mixed": [1, None, "Bad", "ok"],
        }
    )
    book = CardPackBook(lambda _p: None)
    book.remember({"v": 1, "packs": huge})
    memory = book.memory()
    assert (
        sum(map(len, memory.values())) <= limits.KEEP_TYPES_IN_MEMORY and len(memory) <= limits.KEEP_PLUGINS_IN_MEMORY
    )
    assert all(limits.PLUGIN_RE.fullmatch(p) for p in memory) and "lyndrix.plugin.bad" not in memory
    assert all(len(t) <= 40 for types in memory.values() for t in types)
    size = len(json.dumps({"v": 1, "packs": memory}))
    assert size < 60_000, "stays far below a MariaDB TEXT"
    for bad in (None, 5, [], "x", {"v": 1}, {"v": 1, "packs": []}, {"v": 9, "packs": {}}):
        assert CardPackBook(lambda _p: None).remember(bad) is False


def test_the_worst_case_value_fits_a_text_column():
    book = CardPackBook(lambda _p: None)
    packs = {
        f"lyndrix.card.{'p' * 40}{i:02d}": [f"{'t' * 35}{i:02d}{j:03d}"[-40:] for j in range(25)] for i in range(40)
    }
    book.remember({"v": 1, "packs": packs})
    assert sum(map(len, book.memory().values())) == 1000
    assert len(json.dumps({"v": 1, "packs": book.memory()}, separators=(",", ":"))) < 65_535 * 0.8


def test_the_runtime_without_a_store_persists_nothing_and_needs_no_loop():
    bus = MemoryBus()
    runtime = CardPackRuntime(bus.context("host"), Catalog(BUILTIN), plugin_check=lambda _p: None)
    runtime.start()
    bus.emit(CARDS, message())
    assert runtime.book.memory() == {THERMO: ["thermostat"]} and bus.errors == []
    runtime.stop()
