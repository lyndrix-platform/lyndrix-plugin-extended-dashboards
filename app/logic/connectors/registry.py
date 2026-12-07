"""Which connectors are on the bus, what they declared, their accounts and
the connection phase of each account.

Identity rule. The core's event bus does not tell a subscriber which plugin
emitted an event, so a connector name is all the host has to go by. The rule
is therefore about *declarations*:

* The first ``hello`` for a name claims it.
* A later ``hello`` with the identical declaration is the same connector
  restarting (or answering ``dash:discover``): the host re-sends its wants.
* A later ``hello`` with a *different* declaration, without a ``bye`` in
  between, is a name collision (or an upgrade that skipped ``bye``). The host
  cannot tell which is which, so it fails closed: the name goes into
  ``conflict``, its accounts and states are dropped and nothing is sent to it
  or accepted from it until a ``bye`` frees the name.

This makes accidental collisions loud. It does not stop a malicious plugin
that copies a declaration verbatim — see the trust notes in
``docs/connector-contract.md``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from . import limits
from .accounts import IMPLICIT_DEFAULT
from .protocol import Account, AccountList, Hello, Status


class HelloOutcome(Enum):
    NEW = "new"
    RESTART = "restart"
    CONFLICT = "conflict"
    REJECTED = "rejected"  # registry full


@dataclass
class ConnectorRecord:
    hello: Hello
    accounts: tuple[Account, ...] = ()
    statuses: dict[str, Status] = field(default_factory=dict)
    reported_at: dict[str, float] = field(default_factory=dict)  # account → last report (monotonic)
    conflict: bool = False


class ConnectorRegistry:
    def __init__(
        self, max_connectors: int = limits.MAX_CONNECTORS, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._records: dict[str, ConnectorRecord] = {}
        self._max = max_connectors
        self._clock = clock

    # ── Updates from the bus (already validated) ─────────────────────────────

    def on_hello(self, hello: Hello) -> HelloOutcome:
        record = self._records.get(hello.connector)
        if record is None:
            if len(self._records) >= self._max:
                return HelloOutcome.REJECTED
            self._records[hello.connector] = ConnectorRecord(hello=hello)
            return HelloOutcome.NEW
        if record.conflict:
            return HelloOutcome.CONFLICT
        if record.hello != hello:
            record.conflict = True
            record.accounts = ()
            _forget_statuses(record)
            return HelloOutcome.CONFLICT
        # Restarted: whatever connection state we knew is gone with it.
        _forget_statuses(record)
        return HelloOutcome.RESTART

    def on_bye(self, connector: str) -> bool:
        return self._records.pop(connector, None) is not None

    def set_accounts(self, accounts: AccountList) -> bool:
        """Replace the account list. Returns True when it changed."""
        record = self._usable(accounts.connector)
        if record is None or record.hello.account_schema is None:
            return False
        if record.accounts == accounts.accounts:
            return False
        record.accounts = accounts.accounts
        known = {a.id for a in accounts.accounts}
        for account in [a for a in record.statuses if a not in known]:
            del record.statuses[account]
            record.reported_at.pop(account, None)
        return True

    def clear_accounts(self, connector: str) -> bool:
        """Fail closed after an invalid account list."""
        record = self._usable(connector)
        if record is None or record.hello.account_schema is None or not record.accounts:
            return False
        record.accounts = ()
        _forget_statuses(record)
        return True

    def set_status(self, status: Status) -> bool:
        """Record a phase. False when the account is unknown or nothing changed.
        A repeated identical report still renews its time (``status_age``): a
        connector that failed again just now says ``auth_failed`` again."""
        record = self._usable(status.connector)
        if record is None or status.account not in {a.id for a in self.accounts(status.connector)}:
            return False
        record.reported_at[status.account] = self._clock()
        if record.statuses.get(status.account) == status:
            return False
        record.statuses[status.account] = status
        return True

    # ── Reads ────────────────────────────────────────────────────────────────

    def _usable(self, connector: str) -> ConnectorRecord | None:
        record = self._records.get(connector)
        return None if record is None or record.conflict else record

    def names(self) -> list[str]:
        return sorted(self._records)

    def is_available(self, connector: str) -> bool:
        return self._usable(connector) is not None

    def is_conflicted(self, connector: str) -> bool:
        record = self._records.get(connector)
        return record is not None and record.conflict

    def hello(self, connector: str) -> Hello | None:
        record = self._usable(connector)
        return None if record is None else record.hello

    def accounts(self, connector: str) -> tuple[Account, ...]:
        """The accounts resolution may pick from. A connector without
        ``account_schema`` has exactly the implicit ``default``; an unknown or
        conflicted connector has none."""
        record = self._usable(connector)
        if record is None:
            return ()
        if record.hello.account_schema is None:
            return (IMPLICIT_DEFAULT,)
        return record.accounts

    def has_account(self, connector: str, account: str) -> bool:
        return any(a.id == account for a in self.accounts(connector))

    def status(self, connector: str, account: str) -> Status | None:
        record = self._usable(connector)
        return None if record is None else record.statuses.get(account)

    def status_age(self, connector: str, account: str) -> float | None:
        """Seconds since the account's phase was last reported; None without one."""
        record = self._usable(connector)
        reported = None if record is None else record.reported_at.get(account)
        return None if reported is None else max(0.0, self._clock() - reported)

    def describe(self, connector: str) -> dict[str, Any] | None:
        """Declaration and state of one connector, without accounts."""
        record = self._records.get(connector)
        if record is None:
            return None
        hello = record.hello
        schema = hello.account_schema
        return {
            "connector": hello.connector,
            "name": hello.name,
            "version": hello.version,
            "state": "conflict" if record.conflict else "ready",
            "i18n_namespace": hello.i18n_namespace,
            "domains": sorted(hello.domains),
            "capabilities": sorted(hello.capabilities),
            "actions": {
                domain: {action: {p: s.to_dict() for p, s in params.items()} for action, params in actions.items()}
                for domain, actions in hello.actions.items()
            },
            "account_schema": (
                None
                if schema is None
                else {
                    "personal": schema.personal,
                    "test": schema.test,
                    "fields": [
                        {
                            key: value
                            for key, value in {
                                "key": f.key,
                                "label": f.label,
                                "label_key": f.label_key,
                                "type": f.type,
                                "required": f.required,
                                "options": list(f.options) if f.options else None,
                                "help": f.help,
                                "help_key": f.help_key,
                            }.items()
                            if value is not None
                        }
                        for f in schema.fields
                    ],
                }
            ),
        }


def _forget_statuses(record: ConnectorRecord) -> None:
    record.statuses.clear()
    record.reported_at.clear()
