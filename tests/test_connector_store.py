"""Per-account state store."""

from app.logic.connectors.store import AccountKey, AccountStates, StateStores


def s(value, **attrs):
    return {"s": value, "a": attrs, "lc": 1}


def test_changes_full_and_null():
    store = AccountStates()
    wanted = frozenset({"light.a", "light.b", "light.c"})
    assert store.apply(False, {"light.a": s("on"), "light.b": s("off")}, wanted) == {
        "light.a": s("on"),
        "light.b": s("off"),
    }
    assert store.apply(False, {"light.a": s("on")}, wanted) == {}  # unchanged → nothing
    assert store.apply(False, {"light.a": None, "light.c": None}, wanted) == {"light.a": None}
    # full replaces: b is missing from the batch → removed
    assert store.apply(True, {"light.c": s("on")}, wanted) == {"light.c": s("on"), "light.b": None}
    assert store.snapshot(["light.a", "light.b", "light.c"]) == {"light.c": s("on")}


def test_unwanted_entities_are_ignored_and_retain_trims():
    store = AccountStates()
    assert store.apply(False, {"light.a": s("on"), "lock.door": s("unlocked")}, frozenset({"light.a"})) == {
        "light.a": s("on")
    }
    assert store.snapshot(["lock.door"]) == {}
    store.retain(frozenset())
    assert len(store) == 0


def test_snapshot_returns_copies():
    store = AccountStates()
    store.apply(False, {"light.a": s("on", rgb=[1, 2, 3])}, frozenset({"light.a"}))
    snap = store.snapshot(["light.a"])
    snap["light.a"]["a"]["rgb"].append(4)
    assert store.snapshot(["light.a"])["light.a"]["a"]["rgb"] == [1, 2, 3]


def test_stores_are_separate_per_account():
    stores = StateStores()
    a, b = AccountKey("ha", "one"), AccountKey("ha", "two")
    stores.get(a).apply(False, {"light.x": s("on")}, frozenset({"light.x"}))
    assert stores.get(b).snapshot(["light.x"]) == {}
    stores.drop_connector("ha")
    assert a not in stores and b not in stores
