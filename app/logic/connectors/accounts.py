"""Which account of a connector a user's dashboard runs on (CONTRACTS §3.1).

A pure function, so every branch is testable without a bus:

1. the user's own personal account,
2. a shared account assigned to one of the user's groups (several: smallest id),
3. the shared default,
4. none.

``personal_required`` (the dashboard says ``connectors: {x: {account: personal}}``)
keeps step 1 only. Invariant the rest of the runtime relies on: a personal
account is only ever resolved for its owner.

The account id stays in the host. What a browser may learn is ``view()``:
``{connector, access, account_kind?, phase, error?}`` — no id, no label.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from .limits import DEFAULT_ACCOUNT
from .protocol import Account

ACCESS_OK = "ok"
ACCESS_MISSING = "missing"
ACCESS_PERSONAL_REQUIRED = "personal_required"
#: The connector itself is not installed, not loaded or in a name conflict.
#: Set by the runtime, never by ``resolve_account``.
ACCESS_UNAVAILABLE = "unavailable"

#: The single account of a connector without ``account_schema``.
IMPLICIT_DEFAULT = Account(id=DEFAULT_ACCOUNT, label="default", scope="shared", default=True)


@dataclass(frozen=True)
class Resolution:
    connector: str
    access: str  # ok | missing | personal_required
    account_id: str | None = None  # host-internal, never sent to a browser
    account_kind: str | None = None  # shared | personal

    @property
    def ok(self) -> bool:
        return self.access == ACCESS_OK

    def view(self, phase: str = "idle", error: str | None = None) -> dict[str, Any]:
        """The browser-facing description of this resolution."""
        out: dict[str, Any] = {"connector": self.connector, "access": self.access, "phase": phase}
        if self.ok:
            out["account_kind"] = self.account_kind
        if error:
            out["error"] = error
        return out


def resolve_account(
    connector: str,
    accounts: Sequence[Account],
    username: str,
    groups: Iterable[str],
    *,
    personal_required: bool = False,
    personal_allowed: bool = True,
) -> Resolution:
    """Pick the account for ``username`` among ``accounts`` (a validated list,
    see ``protocol.parse_accounts``). Defensive against lists that slipped past
    validation: a personal account is matched on ``owner`` only, and when
    several candidates tie, the smallest id wins deterministically.

    ``personal_allowed=False`` skips step 1 for a caller that is no user (the
    system API key): its name may equal a real user's, whose account it must
    never get."""
    if not username:
        return _none(connector, personal_required)

    own = sorted(
        (a for a in accounts if personal_allowed and a.scope == "personal" and a.owner == username),
        key=lambda a: a.id,
    )
    if own:
        return Resolution(connector, ACCESS_OK, own[0].id, "personal")
    if personal_required:
        return Resolution(connector, ACCESS_PERSONAL_REQUIRED)

    member_of = frozenset(groups)
    assigned = sorted((a for a in accounts if a.scope == "shared" and a.groups & member_of), key=lambda a: a.id)
    if assigned:
        return Resolution(connector, ACCESS_OK, assigned[0].id, "shared")

    defaults = sorted((a for a in accounts if a.scope == "shared" and a.default), key=lambda a: a.id)
    if defaults:
        return Resolution(connector, ACCESS_OK, defaults[0].id, "shared")
    return _none(connector, personal_required)


def _none(connector: str, personal_required: bool) -> Resolution:
    return Resolution(connector, ACCESS_PERSONAL_REQUIRED if personal_required else ACCESS_MISSING)
