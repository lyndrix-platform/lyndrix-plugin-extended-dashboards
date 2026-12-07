"""Account resolution (CONTRACTS §3.1) — every branch."""

import json

from app.logic.connectors.accounts import IMPLICIT_DEFAULT, resolve_account
from app.logic.connectors.protocol import Account

DEFAULT = Account("house", "House", "shared", default=True)
FAMILY = Account("grp-b", "Family", "shared", groups=frozenset({"family"}))
FAMILY_TOO = Account("grp-a", "Family too", "shared", groups=frozenset({"family", "kids"}))
ALICE = Account("p-x91", "Alice", "personal", owner="alice")
BOB = Account("p-y22", "Bob", "personal", owner="bob")
ALL = (DEFAULT, FAMILY, FAMILY_TOO, ALICE, BOB)


def test_own_personal_first():
    result = resolve_account("ha", ALL, "alice", ["family"])
    assert (result.access, result.account_id, result.account_kind) == ("ok", "p-x91", "personal")


def test_someone_elses_personal_is_never_selected():
    for user in ("carol", "Alice", "alice ", "p-x91", ""):
        result = resolve_account("ha", (ALICE,), user, [])
        assert result.account_id is None
    result = resolve_account("ha", (ALICE,), "carol", [], personal_required=True)
    assert result.access == "personal_required" and result.account_id is None


def test_group_assignment_smallest_id_wins():
    assert resolve_account("ha", ALL, "carol", ["family"]).account_id == "grp-a"
    assert resolve_account("ha", ALL, "carol", ["kids"]).account_id == "grp-a"
    assert resolve_account("ha", (DEFAULT, FAMILY), "carol", ["family"]).account_id == "grp-b"


def test_default_then_none():
    assert resolve_account("ha", ALL, "carol", ["other"]).account_id == "house"
    missing = resolve_account("ha", (FAMILY, ALICE), "carol", [])
    assert (missing.access, missing.account_id) == ("missing", None)
    assert resolve_account("ha", (), "carol", []).access == "missing"


def test_personal_required_skips_shared():
    assert resolve_account("ha", ALL, "alice", ["family"], personal_required=True).account_id == "p-x91"
    result = resolve_account("ha", ALL, "carol", ["family"], personal_required=True)
    assert (result.access, result.account_id) == ("personal_required", None)


def test_malformed_lists_resolve_deterministically_and_safely():
    # Lists that slipped past validation: two defaults, duplicates, two personal ones.
    two_defaults = (Account("z", "Z", "shared", default=True), Account("b", "B", "shared", default=True))
    assert resolve_account("ha", two_defaults, "carol", []).account_id == "b"
    dup = (Account("p-2", "A2", "personal", owner="alice"), Account("p-1", "A1", "personal", owner="alice"))
    assert resolve_account("ha", dup, "alice", []).account_id == "p-1"
    # A "personal" account with groups (invalid) still only ever goes to its owner.
    sneaky = (Account("p-3", "X", "personal", owner="alice", groups=frozenset({"family"}), default=True),)
    assert resolve_account("ha", sneaky, "carol", ["family"]).account_id is None


def test_account_removed_while_in_use():
    before = resolve_account("ha", ALL, "alice", ["family"])
    after = resolve_account("ha", tuple(a for a in ALL if a is not ALICE), "alice", ["family"])
    assert before.account_id == "p-x91" and after.account_id == "grp-a"


def test_implicit_default_for_connectors_without_schema():
    assert resolve_account("checks", (IMPLICIT_DEFAULT,), "anyone", []).account_id == "default"


def test_view_never_carries_the_account_id():
    view = resolve_account("ha", ALL, "alice", []).view("connected")
    assert view == {"connector": "ha", "access": "ok", "account_kind": "personal", "phase": "connected"}
    assert "p-x91" not in json.dumps(view)
    missing = resolve_account("ha", (), "alice", []).view("idle")
    assert missing == {"connector": "ha", "access": "missing", "phase": "idle"}
    assert resolve_account("ha", ALL, "alice", []).view("error", "boom")["error"] == "boom"
