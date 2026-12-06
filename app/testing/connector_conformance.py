"""Conformance suite for connector authors: the bus side of the contract.

Plays the host on a ``MemoryBus`` and checks what a connector does::

    bus = MemoryBus()
    connector = MyConnector(bus.context("my-connector"))
    connector.start()
    report = await ConnectorConformance(bus, "mine", stop=connector.stop).run()
    report.assert_ok()

Checks, in order: ``hello`` shape after ``dash:discover``; ``accounts`` after
``hello``; no connection and no state before a ``want``; a ``full`` state
after the first ``want``, only for wanted entities; ``null`` when an entity
disappears (if you pass ``remove_entity``); calls with an undeclared action,
unknown parameters and on someone else's personal account are refused; every
reply echoes ``request_id``; ``bye`` on stop (if you pass ``stop``).

The HTTP ``/accounts`` routes are not covered here (they come with the Home
Assistant connector).
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..logic.connectors.protocol import (
    ACCOUNTS,
    BYE,
    CALL,
    CALL_RESULT,
    DISCOVER,
    HELLO,
    STATE,
    STATUS,
    WANT,
    Account,
    Hello,
    parse_accounts,
    parse_hello,
    parse_reply,
    parse_state_batch,
)
from ..logic.connectors.sanitize import ProtocolError
from .bus import MemoryBus


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool | None  # None = skipped
    detail: str = ""


@dataclass
class ConformanceReport:
    connector: str
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(check.passed is not False for check in self.checks)

    def failures(self) -> list[Check]:
        return [check for check in self.checks if check.passed is False]

    def assert_ok(self) -> None:
        if not self.ok:
            lines = [f"- {c.name}: {c.detail}" for c in self.failures()]
            raise AssertionError(f"connector {self.connector} is not conformant:\n" + "\n".join(lines))


class ConnectorConformance:
    def __init__(
        self,
        bus: MemoryBus,
        connector: str,
        *,
        entities: list[str] | None = None,
        stop: Callable[[], Any] | None = None,
        remove_entity: Callable[[str, str], Any] | None = None,
        timeout: float = 2.0,
        quiet_period: float = 0.3,
    ) -> None:
        self._ctx = bus.context("conformance-host")
        self._connector = connector
        self._entities = entities
        self._stop = stop
        self._remove = remove_entity
        self._timeout = timeout
        self._quiet = quiet_period
        self._seen: list[tuple[str, Any]] = []
        self._report = ConformanceReport(connector)
        self._counter = 0

    # ── Plumbing ─────────────────────────────────────────────────────────────

    def _record(self, topic: str) -> Callable[[Any], None]:
        def handler(payload: Any) -> None:
            if topic in (CALL_RESULT,) or (isinstance(payload, dict) and payload.get("connector") == self._connector):
                self._seen.append((topic, payload))

        return handler

    def _of(self, topic: str, since: int = 0) -> list[Any]:
        return [payload for name, payload in self._seen[since:] if name == topic]

    async def _wait(self, predicate: Callable[[], Any]) -> Any:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout
        while True:
            value = predicate()
            if value:
                return value
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(0.01)

    def _add(self, name: str, passed: bool | None, detail: str = "") -> bool:
        self._report.checks.append(Check(name, passed, "" if passed is True else detail))
        return bool(passed)

    async def _call(self, account: str, user: str, entity_id: str, action: str, data: Any) -> dict[str, Any] | None:
        self._counter += 1
        request_id = f"conformance-{self._counter}"
        payload = {
            "connector": self._connector,
            "account": account,
            "request_id": request_id,
            "entity_id": entity_id,
            "action": action,
            "data": data,
            "user": user,
        }
        self._ctx.emit(CALL, payload)
        return await self._wait(
            lambda: next(
                (p for p in self._of(CALL_RESULT) if isinstance(p, dict) and p.get("request_id") == request_id), None
            )
        )

    async def _expect_refusal(self, name: str, *call: Any) -> None:
        reply = await self._call(*call)
        if reply is None:
            self._add(name, False, "no reply echoing request_id")
            return
        try:
            parsed = parse_reply(reply)
        except ProtocolError as exc:
            self._add(name, False, f"malformed reply: {exc}")
            return
        self._add(name, not parsed.ok, "" if not parsed.ok else "call was accepted")

    # ── The suite ────────────────────────────────────────────────────────────

    async def run(self) -> ConformanceReport:
        for topic in (HELLO, ACCOUNTS, STATUS, STATE, BYE, CALL_RESULT):
            self._ctx.subscribe(topic)(self._record(topic))
        try:
            await self._run()
        finally:
            self._ctx.close()
        return self._report

    async def _run(self) -> None:
        self._ctx.emit(DISCOVER, {})
        raw_hello = await self._wait(lambda: self._of(HELLO))
        if not raw_hello:
            self._add("hello", False, "no dash:hello after dash:discover")
            return
        try:
            hello = parse_hello(raw_hello[-1])
        except ProtocolError as exc:
            self._add("hello", False, str(exc))
            return
        self._add("hello", True)
        accounts = await self._check_accounts(hello)
        if accounts is None:
            return

        await asyncio.sleep(self._quiet)
        early_states = self._of(STATE)
        early_connect = [p for p in self._of(STATUS) if p.get("phase") in ("connecting", "connected")]
        self._add(
            "connects only on demand",
            not early_states and not early_connect,
            "state or connection before any dash:want" if early_states or early_connect else "",
        )

        shared = [a for a in accounts if a.scope == "shared"]
        if not shared:
            self._add("full state after first want", None, "no shared account to test with")
            return
        account = sorted(shared, key=lambda a: (not a.default, a.id))[0].id
        entities = list(self._entities or [f"{domain}.conformance_probe" for domain in sorted(hello.domains)[:2]])
        # The parameter check needs a wanted entity of a domain with actions, so
        # that a refusal is about the parameters and not about the entity.
        declared = _first_action(hello, entities)
        if declared is not None and declared[0] not in entities:
            entities.append(declared[0])
        mark = len(self._seen)
        self._ctx.emit(WANT, {"connector": self._connector, "account": account, "entities": list(entities)})
        await self._check_full_state(account, frozenset(entities), mark)
        await self._check_removal(account, entities[0])
        await self._check_calls(accounts, account, entities[0], declared)

        self._ctx.emit(WANT, {"connector": self._connector, "account": account, "entities": []})
        if self._stop is None:
            self._add("bye on stop", None, "no stop hook given")
            return
        mark = len(self._seen)
        result = self._stop()
        if inspect.isawaitable(result):
            await result
        self._add("bye on stop", bool(await self._wait(lambda: self._of(BYE, mark))), "no dash:bye")

    async def _check_accounts(self, hello: Hello) -> tuple[Account, ...] | None:
        raw = await self._wait(lambda: self._of(ACCOUNTS))
        personal_allowed = bool(hello.account_schema and hello.account_schema.personal)
        if not raw:
            if hello.account_schema is None:
                self._add("accounts after hello", None, "no account_schema: implicit account 'default'")
                return (Account("default", "default", "shared", default=True),)
            self._add("accounts after hello", False, "no dash:accounts after hello")
            return None
        if hello.account_schema is None:
            # Optional for such connectors; if sent, the only account is the implicit "default".
            items = raw[-1].get("accounts") if isinstance(raw[-1], dict) else None
            only_default = (
                isinstance(items, list)
                and len(items) == 1
                and isinstance(items[0], dict)
                and items[0].get("id") == "default"
                and items[0].get("scope") == "shared"
            )
            self._add("accounts after hello", only_default, "without account_schema the only account is 'default'")
            return (Account("default", "default", "shared", default=True),) if only_default else None
        try:
            parsed = parse_accounts(raw[-1], personal_allowed=personal_allowed)
        except ProtocolError as exc:
            self._add("accounts after hello", False, str(exc))
            return None
        self._add("accounts after hello", True)
        return parsed.accounts

    async def _check_full_state(self, account: str, wanted: frozenset[str], mark: int) -> None:
        def full_state() -> Any:
            return next(
                (p for p in self._of(STATE, mark) if p.get("account") == account and p.get("full") is True), None
            )

        raw = await self._wait(full_state)
        if raw is None:
            self._add("full state after first want", False, "no dash:state with full=true")
            return
        try:
            batch = parse_state_batch(raw)
        except ProtocolError as exc:
            self._add("full state after first want", False, str(exc))
            return
        extra = sorted(set(batch.changes) - wanted)
        self._add("full state after first want", not extra, f"unrequested entities: {extra[:5]}" if extra else "")
        connected = any(p.get("account") == account and p.get("phase") == "connected" for p in self._of(STATUS, mark))
        self._add("status connected after want", connected, "" if connected else "no phase=connected")

    async def _check_removal(self, account: str, entity_id: str) -> None:
        if self._remove is None:
            self._add("null on removal", None, "no remove_entity hook given")
            return
        mark = len(self._seen)
        result = self._remove(account, entity_id)
        if inspect.isawaitable(result):
            await result

        def removed() -> bool:
            return any(
                isinstance(p.get("changes"), dict) and entity_id in p["changes"] and p["changes"][entity_id] is None
                for p in self._of(STATE, mark)
            )

        self._add("null on removal", bool(await self._wait(removed)), f"no null for {entity_id}")

    async def _check_calls(
        self, accounts: tuple[Account, ...], account: str, entity_id: str, declared: tuple[str, str] | None
    ) -> None:
        user = "conformance-user"
        await self._expect_refusal(
            "call: undeclared action refused", account, user, entity_id, "conformance_undeclared", {}
        )
        if declared is None:
            self._add("call: bad parameters refused", None, "connector declares no actions")
        else:
            await self._expect_refusal(
                "call: bad parameters refused", account, user, *declared, {"conformance_unknown": 1}
            )
        personal = next((a for a in accounts if a.scope == "personal"), None)
        if personal is None:
            self._add("call: foreign personal account refused", None, "no personal account to test with")
        else:
            stranger = f"not-{personal.owner}"[:128]
            target, action = declared or (entity_id, "conformance_undeclared")
            await self._expect_refusal(
                "call: foreign personal account refused", personal.id, stranger, target, action, {}
            )


def _first_action(hello: Hello, entities: list[str]) -> tuple[str, str] | None:
    """(entity, action): a wanted entity whose domain declares an action, else a
    probe entity of the first domain with actions."""
    for entity in entities:
        actions = hello.actions.get(entity.split(".", 1)[0])
        if actions:
            return entity, sorted(actions)[0]
    for domain, actions in sorted(hello.actions.items()):
        return f"{domain}.conformance_probe", sorted(actions)[0]
    return None
