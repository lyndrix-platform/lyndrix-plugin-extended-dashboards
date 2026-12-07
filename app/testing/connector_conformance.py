"""Conformance suite for connector authors: the bus side of the contract.

Plays the host on a ``MemoryBus`` and checks what a connector does::

    bus = MemoryBus()
    connector = MyConnector(bus.context("my-connector"))
    connector.start()
    report = await ConnectorConformance(bus, "mine", stop=connector.stop).run()
    report.assert_ok()

Checks, in order: ``hello`` shape after ``dash:discover``; ``accounts`` after
``hello``; no connection and no state before any demand; a call and a query
**without any** ``want`` succeed and connect the account on demand, and send
no state; without ``want`` the account goes back to ``idle`` after the linger
(if you pass ``linger`` — configure your connector with a short one for the
test); a ``full`` state after the first ``want``, only for wanted entities;
``null`` when an entity disappears (if you pass ``remove_entity``); with the
capability ``state``, the host-internal ``states`` query is answered without
any ``want`` and names only requested ids, and more than 50 ids or a malformed
id is refused; calls with
an undeclared action, unknown parameters and on someone else's personal account
and a query or ``states`` on someone else's personal account are refused, the
latter without connecting; a call while the connection cap is
exhausted answers ``not_connected`` (if you pass ``connection_cap`` — your
connector's cap in the test, with at least cap + 1 shared accounts); every
reply echoes ``request_id``; ``bye`` on stop (if you pass ``stop``).

The probe entities default to ``<domain>.conformance_probe``; pass
``entities`` that exist in your test service if your connector refuses
unknown ones.

The HTTP ``/accounts`` routes are not covered here (they come with the Home
Assistant connector).
"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..logic.connectors.limits import MAX_STATES_PER_QUERY
from ..logic.connectors.protocol import (
    ACCOUNTS,
    BYE,
    CALL,
    CALL_RESULT,
    DISCOVER,
    HELLO,
    QUERY,
    QUERY_RESULT,
    STATE,
    STATUS,
    WANT,
    Account,
    Hello,
    parse_accounts,
    parse_hello,
    parse_reply,
    parse_state_batch,
    parse_states_result,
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
        linger: float | None = None,
        connection_cap: int | None = None,
        timeout: float = 2.0,
        quiet_period: float = 0.3,
    ) -> None:
        self._ctx = bus.context("conformance-host")
        self._connector = connector
        self._entities = entities
        self._stop = stop
        self._remove = remove_entity
        self._linger = linger
        self._cap = connection_cap
        self._timeout = timeout
        self._quiet = quiet_period
        self._seen: list[tuple[str, Any]] = []
        self._report = ConformanceReport(connector)
        self._counter = 0

    # ── Plumbing ─────────────────────────────────────────────────────────────

    def _record(self, topic: str) -> Callable[[Any], None]:
        def handler(payload: Any) -> None:
            if topic in (CALL_RESULT, QUERY_RESULT) or (
                isinstance(payload, dict) and payload.get("connector") == self._connector
            ):
                self._seen.append((topic, payload))

        return handler

    def _of(self, topic: str, since: int = 0) -> list[Any]:
        return [payload for name, payload in self._seen[since:] if name == topic]

    async def _wait(self, predicate: Callable[[], Any], timeout: float | None = None) -> Any:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (self._timeout if timeout is None else timeout)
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

    async def _request(self, topic: str, reply_topic: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        self._counter += 1
        request_id = f"conformance-{self._counter}"
        self._ctx.emit(topic, {"connector": self._connector, "request_id": request_id, **fields})
        return await self._wait(
            lambda: next(
                (p for p in self._of(reply_topic) if isinstance(p, dict) and p.get("request_id") == request_id), None
            )
        )

    async def _call(self, account: str, user: str, entity_id: str, action: str, data: Any) -> dict[str, Any] | None:
        fields = {"account": account, "entity_id": entity_id, "action": action, "data": data, "user": user}
        return await self._request(CALL, CALL_RESULT, fields)

    async def _query(self, account: str, user: str, kind: str, params: dict[str, Any]) -> dict[str, Any] | None:
        fields = {"account": account, "kind": kind, "params": params, "user": user}
        return await self._request(QUERY, QUERY_RESULT, fields)

    def _parsed(self, name: str, reply: dict[str, Any] | None) -> Any:
        """The parsed reply, or None after recording why it is unusable."""
        if reply is None:
            self._add(name, False, "no reply echoing request_id")
            return None
        try:
            return parse_reply(reply)
        except ProtocolError as exc:
            self._add(name, False, f"malformed reply: {exc}")
            return None

    async def _expect_refusal(self, name: str, *call: Any) -> None:
        parsed = self._parsed(name, await self._call(*call))
        if parsed is not None:
            self._add(name, not parsed.ok, "" if not parsed.ok else "call was accepted")

    def _phases(self, account: str, since: int = 0) -> list[str]:
        return [p.get("phase") for p in self._of(STATUS, since) if p.get("account") == account]

    def _connected_since(self, account: str, since: int) -> bool:
        return "connected" in self._phases(account, since)

    def _states_with_content(self, account: str, since: int) -> list[Any]:
        return [
            p
            for p in self._of(STATE, since)
            if p.get("account") == account and isinstance(p.get("changes"), dict) and p["changes"]
        ]

    # ── The suite ────────────────────────────────────────────────────────────

    async def run(self) -> ConformanceReport:
        for topic in (HELLO, ACCOUNTS, STATUS, STATE, BYE, CALL_RESULT, QUERY_RESULT):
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

        shared = sorted((a for a in accounts if a.scope == "shared"), key=lambda a: (not a.default, a.id))
        if not shared:
            self._add("full state after first want", None, "no shared account to test with")
            return
        account = shared[0].id
        entities = list(self._entities or [f"{domain}.conformance_probe" for domain in sorted(hello.domains)[:2]])
        # The parameter check needs a wanted entity of a domain with actions, so
        # that a refusal is about the parameters and not about the entity.
        declared = _first_action(hello, entities)
        if declared is not None and declared[0] not in entities:
            entities.append(declared[0])
        await self._check_on_demand(hello, account, entities)

        mark = len(self._seen)
        self._ctx.emit(WANT, {"connector": self._connector, "account": account, "entities": list(entities)})
        await self._check_full_state(account, frozenset(entities), mark)
        await self._check_removal(account, entities[0])
        await self._check_calls(hello, accounts, account, entities[0], declared)
        held = await self._check_cap(hello, [a.id for a in shared], entities)

        for wanted in [account, *held]:
            self._ctx.emit(WANT, {"connector": self._connector, "account": wanted, "entities": []})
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
        # The account may still be connected from the on-demand check: then no
        # new status is due, but the last one reported must be "connected".
        phases = self._phases(account)
        connected = bool(phases) and phases[-1] == "connected"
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

    async def _check_on_demand(self, hello: Hello, account: str, entities: list[str]) -> None:
        """CONTRACTS §3: a call or query is demand of its own — no want needed."""
        user = "conformance-user"
        mark = len(self._seen)
        plain = _plain_action(hello, entities)
        if plain is None:
            self._add("call without want connects on demand", None, "no action without required parameters")
        else:
            parsed = self._parsed("call without want connects on demand", await self._call(account, user, *plain, {}))
            if parsed is not None:
                detail = "" if parsed.ok else f"refused: {parsed.error_code}"
                if parsed.ok and not self._connected_since(account, mark):
                    detail = "no phase=connected for the account"
                self._add("call without want connects on demand", not detail, detail)
        query = _plain_query(hello, entities[0])
        if query is None:
            self._add("query without want succeeds", None, "no history or registries capability")
        else:
            parsed = self._parsed("query without want succeeds", await self._query(account, user, *query))
            if parsed is not None:
                detail = "" if parsed.ok else f"refused: {parsed.error_code}"
                if parsed.ok and not self._connected_since(account, mark):
                    detail = "no phase=connected for the account"
                self._add("query without want succeeds", not detail, detail)
        await self._check_states(hello, account, user, entities, mark)
        await asyncio.sleep(self._quiet)
        leaked = self._states_with_content(account, mark)
        self._add("no state without want", not leaked, "dash:state for an account nobody wants" if leaked else "")
        await self._check_linger(account)

    async def _check_states(self, hello: Hello, account: str, user: str, entities: list[str], mark: int) -> None:
        """``states`` (capability ``state``): answered without a want, only the
        requested ids come back, the parameter limits are the connector's own."""
        names = ("states without want succeeds", "states names only requested ids", "states: over 50 ids refused")
        names += ("states: malformed id refused",)
        if "state" not in hello.capabilities:
            for name in names:
                self._add(name, None, "no state capability")
            return
        requested = entities[:1]
        reply = await self._query(account, user, "states", {"entity_ids": requested})
        parsed = self._parsed(names[0], reply)
        if parsed is not None:
            detail = "" if parsed.ok else f"refused: {parsed.error_code}"
            if parsed.ok:
                try:
                    parse_states_result(parsed.result, frozenset(requested))
                except ProtocolError as exc:
                    detail = f"malformed states result: {exc}"
            if not detail and not self._connected_since(account, mark):
                detail = "no phase=connected for the account"
            self._add(names[0], not detail, detail)
            if parsed.ok:
                raw = parsed.result.get("states") if isinstance(parsed.result, dict) else None
                extra = sorted(set(raw) - set(requested)) if isinstance(raw, dict) else []
                self._add(names[1], isinstance(raw, dict) and not extra, f"unrequested ids: {extra[:5]}")
            else:
                self._add(names[1], None, "states was refused")
        too_many = [f"{entities[0]}_{i}" for i in range(MAX_STATES_PER_QUERY + 1)]
        for name, ids in ((names[2], too_many), (names[3], ["Not An Entity"])):
            parsed = self._parsed(name, await self._query(account, user, "states", {"entity_ids": ids}))
            if parsed is not None:
                self._add(name, not parsed.ok, "" if not parsed.ok else "query was accepted")

    async def _check_linger(self, account: str) -> None:
        if self._linger is None:
            self._add("disconnects after the linger without want", None, "no linger given")
            return
        if "connected" not in self._phases(account):
            self._add("disconnects after the linger without want", None, "the account never connected")
            return

        def released() -> bool:
            phases = self._phases(account)
            return bool(phases) and phases[-1] not in ("connecting", "connected")

        ok = bool(await self._wait(released, self._linger + self._timeout))
        self._add("disconnects after the linger without want", ok, "still connected after the linger")

    async def _check_calls(
        self,
        hello: Hello,
        accounts: tuple[Account, ...],
        account: str,
        entity_id: str,
        declared: tuple[str, str] | None,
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
            self._add("query: foreign personal account refused", None, "no personal account to test with")
            self._add("states: foreign personal account refused", None, "no personal account to test with")
            return
        stranger = f"not-{personal.owner}"[:128]
        mark = len(self._seen)
        target, action = _plain_action(hello, [entity_id]) or declared or (entity_id, "conformance_undeclared")
        await self._expect_refusal("call: foreign personal account refused", personal.id, stranger, target, action, {})
        query = _plain_query(hello, entity_id)
        if query is None:
            self._add("query: foreign personal account refused", None, "no history or registries capability")
        else:
            parsed = self._parsed(
                "query: foreign personal account refused", await self._query(personal.id, stranger, *query)
            )
            if parsed is not None:
                self._add("query: foreign personal account refused", not parsed.ok, "query was accepted")
        name = "states: foreign personal account refused"
        if "state" not in hello.capabilities:
            self._add(name, None, "no state capability")
        else:
            parsed = self._parsed(name, await self._query(personal.id, stranger, "states", {"entity_ids": [entity_id]}))
            if parsed is not None:
                self._add(name, not parsed.ok, "query was accepted")
        await asyncio.sleep(self._quiet)
        phases = self._phases(personal.id, mark)
        self._add(
            "foreign personal account not connected",
            not {"connecting", "connected"} & set(phases),
            "the connector connected someone else's personal account for a refused request",
        )

    async def _check_cap(self, hello: Hello, shared: list[str], entities: list[str]) -> list[str]:
        """Hold ``cap`` connections through wants, then call on one more account.
        Returns the accounts it asked for (the first one is already wanted)."""
        name = "call at the connection cap answers not_connected"
        if self._cap is None:
            self._add(name, None, "no connection_cap given")
            return []
        if len(shared) <= self._cap:
            self._add(name, None, f"needs at least {self._cap + 1} shared accounts")
            return []
        plain = _plain_action(hello, entities)
        if plain is None:
            self._add(name, None, "no action without required parameters")
            return []
        held = shared[1 : self._cap]
        for account in held:
            self._ctx.emit(WANT, {"connector": self._connector, "account": account, "entities": list(entities)})
        await asyncio.sleep(self._quiet)
        extra = shared[self._cap]
        parsed = self._parsed(name, await self._call(extra, "conformance-user", *plain, {}))
        if parsed is not None:
            ok = not parsed.ok and parsed.error_code == "not_connected"
            self._add(name, ok, f"reply: ok={parsed.ok} code={parsed.error_code}")
        return held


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


def _plain_action(hello: Hello, entities: list[str]) -> tuple[str, str] | None:
    """(entity, action) whose action needs no parameter: a wanted entity first,
    else a probe entity of the first domain that has one."""
    candidates = [(entity, entity.split(".", 1)[0]) for entity in entities]
    candidates += [(f"{domain}.conformance_probe", domain) for domain in sorted(hello.actions)]
    for entity, domain in candidates:
        for action, params in sorted(hello.actions.get(domain, {}).items()):
            if not any(spec.required for spec in params.values()):
                return entity, action
    return None


def _plain_query(hello: Hello, entity_id: str) -> tuple[str, dict[str, Any]] | None:
    """(kind, params) of a query any connector with the capability can answer."""
    if "history" in hello.capabilities:
        now = int(time.time())
        return "history", {"entity_id": entity_id, "from": now - 3600, "to": now}
    if "registries" in hello.capabilities:
        return "registries", {}
    return None
