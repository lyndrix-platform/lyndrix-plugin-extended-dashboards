"""The host side of the connector contract, wired to the bus.

``ConnectorRuntime`` is the one object H2b talks to. It

* listens to ``dash:hello/accounts/bye/status/state`` and drops anything
  malformed (rate-limited log, never an exception into the bus),
* resolves each session's account per connector and re-resolves when
  accounts, connectors or their declarations change,
* keeps the union of wanted entities per ``(connector, account)`` and sends it
  as ``dash:want`` (debounced; complete set; empty when the last session goes),
* fans validated state changes out to exactly the sessions bound to that
  account, filtered to each session's entities,
* runs calls and queries through ``CallGate``. A call needs no open session:
  it is demand of its own and makes the connector connect (CONTRACTS §3).

Concurrency: everything runs on the core's single event loop. Bus handlers are
synchronous and never await, so each inbound message is applied atomically;
the only suspension points are inside ``call``/``query`` (waiting for the
reply), and those re-resolve nothing afterwards — a request is pinned to the
account resolved when it was sent.

Invariants (each has a test):

* A session only receives states of the account it resolved to, only for its
  own entities. States for an account or entity no session here wants (for
  example after a call without a stream) are neither stored nor delivered.
* A personal account is resolved only for its owner, and is part of
  ``dash:want`` only while one of the owner's sessions is open.
* No account id appears in anything a session sink or ``describe`` returns.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from . import limits
from .accounts import ACCESS_UNAVAILABLE, Resolution, resolve_account
from .bus import BusPort
from .calls import ERRORS, CallGate, ConnectorError
from .plugins import PluginLookup, accounts_api, core_connector_plugin
from .protocol import (
    ACCOUNTS,
    BYE,
    DISCOVER,
    HELLO,
    STATE,
    STATUS,
    WANT,
    parse_accounts,
    parse_bye,
    parse_hello,
    parse_state_batch,
    parse_status,
)
from .registry import ConnectorRegistry, HelloOutcome
from .sanitize import ProtocolError, RateLimitedLog
from .sessions import AccessScope, ConnectorUse, Session, SessionSink, browser_key, make_scope
from .store import AccountKey, StateStores, copy_state

try:  # API 1.15; on older cores the group step of account resolution is skipped
    from core.api import user_group_names as _user_group_names
except ImportError:  # pragma: no cover - depends on the core version
    _user_group_names = None


async def user_groups(username: str) -> frozenset[str]:
    """The user's group names from the core (blocking read, run in a thread).
    Empty on a core older than API 1.15 or when the lookup fails."""
    if _user_group_names is None:
        return frozenset()
    try:
        names = await asyncio.to_thread(_user_group_names, username)
    except Exception:
        return frozenset()
    return frozenset(name for name in names if isinstance(name, str))


class ConnectorRuntime:
    def __init__(
        self,
        bus: BusPort,
        *,
        log: logging.Logger | None = None,
        want_debounce: float = limits.WANT_DEBOUNCE_SECONDS,
        call_timeout: float = limits.CALL_TIMEOUT_SECONDS,
        connect_timeout: float = limits.CONNECT_CALL_TIMEOUT_SECONDS,
        auth_failed_hold: float = limits.AUTH_FAILED_HOLD_SECONDS,
        plugin_lookup: PluginLookup = core_connector_plugin,
    ) -> None:
        self._bus = bus
        self._plugin_lookup = plugin_lookup
        self._log = log or logging.getLogger("Plugin:ExtendedDashboards:connectors")
        self._drops = RateLimitedLog(self._log, limits.LOG_INTERVAL_SECONDS)
        self._debounce = want_debounce
        self.registry = ConnectorRegistry()
        self._stores = StateStores()
        self._sessions: dict[int, Session] = {}
        self._by_key: dict[AccountKey, set[int]] = {}
        self._desired: dict[AccountKey, frozenset[str]] = {}
        self._sent: dict[AccountKey, frozenset[str]] = {}
        self._flush_handle: asyncio.TimerHandle | None = None
        self._running = False
        self._subscribed = False
        self._gate = CallGate(
            bus,
            self.registry,
            self.resolve,
            timeout=call_timeout,
            connect_timeout=connect_timeout,
            auth_failed_hold=auth_failed_hold,
        )

    # ── Lifecycle ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Subscribe (once) and ask every connector to introduce itself."""
        if not self._subscribed:
            self._bus.subscribe(HELLO)(self._on_hello)
            self._bus.subscribe(ACCOUNTS)(self._on_accounts)
            self._bus.subscribe(BYE)(self._on_bye)
            self._bus.subscribe(STATUS)(self._on_status)
            self._bus.subscribe(STATE)(self._on_state)
            self._subscribed = True
        self._running = True
        self._bus.emit(DISCOVER, {})

    def stop(self) -> None:
        """Release every connection this instance asked for. Sessions are
        dropped without events (their streams are closing anyway)."""
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush_handle = None
        for key in sorted(self._sent):
            if self.registry.is_available(key.connector):
                self._emit_want(key, frozenset())
        for session in self._sessions.values():
            session.closed = True
        self._sessions.clear()
        self._by_key.clear()
        self._desired.clear()
        self._sent.clear()
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    # ── Sessions ─────────────────────────────────────────────────────────────

    def scope(
        self,
        user: str,
        groups: Any,
        uses: Mapping[str, ConnectorUse],
        *,
        manage: bool = False,
        personal: bool = True,
    ) -> AccessScope:
        """An access scope without a stream — for a single action or query.
        ``manage=True`` only for a caller who may edit dashboards (it unlocks
        the ``registries`` query); ``personal=False`` for a caller that is no
        user (never resolves a personal account)."""
        return make_scope(user, groups, uses, manage=manage, personal=personal)

    def open_session(self, scope: AccessScope, sink: SessionSink) -> Session:
        """Register a stream. Afterwards send ``snapshot(session)`` first; the
        sink then receives changes. Interest is announced debounced."""
        if not self._running:
            raise RuntimeError("connector runtime is not running")
        session = Session(scope=scope, sink=sink)
        for connector in scope.uses:
            session.bindings[connector] = self.resolve(scope, connector)
        self._sessions[session.id] = session
        self._index(session)
        self._recompute_interest()
        return session

    def close_session(self, session: Session) -> None:
        if session.closed:
            return
        session.closed = True
        self._unindex(session)
        self._sessions.pop(session.id, None)
        self._recompute_interest()

    def snapshot(self, session: Session) -> dict[str, Any]:
        """``{states: {"<connector>/<entity>": state}, connectors: [view]}`` —
        everything a stream needs to (re)start."""
        states: dict[str, Any] = {}
        if session.closed:
            return {"states": states, "connectors": []}
        for connector, use in sorted(session.scope.uses.items()):
            key = session.key(connector)
            if key is None or key not in self._stores:
                continue
            for entity_id, state in self._stores.get(key).snapshot(sorted(use.entities)).items():
                states[browser_key(connector, entity_id)] = state
        return {"states": states, "connectors": self.views(session)}

    def views(self, session: Session) -> list[dict[str, Any]]:
        return [self._view(connector, session.bindings[connector]) for connector in sorted(session.scope.uses)]

    def access_views(self, scope: AccessScope) -> list[dict[str, Any]]:
        """What ``views`` says for an open session, for a scope without one
        (``GET /dashboards/{id}``): per used connector access and phase, no id."""
        return [self._view(connector, self.resolve(scope, connector)) for connector in sorted(scope.uses)]

    def resolve(self, scope: AccessScope, connector: str) -> Resolution:
        use = scope.uses.get(connector)
        return resolve_account(
            connector,
            self.registry.accounts(connector),
            scope.user,
            scope.groups,
            personal_required=bool(use and use.personal_required),
            personal_allowed=scope.personal,
        )

    def _view(self, connector: str, resolution: Resolution) -> dict[str, Any]:
        if not self.registry.is_available(connector):
            reason = "connector_conflict" if self.registry.is_conflicted(connector) else "connector_unavailable"
            # Not "missing": the user cannot fix this by adding an account.
            return {"connector": connector, "access": ACCESS_UNAVAILABLE, "phase": "error", "error": reason}
        if not resolution.ok or resolution.account_id is None:
            return resolution.view("idle")
        status = self.registry.status(connector, resolution.account_id)
        return resolution.view(status.phase if status else "idle", status.error if status else None)

    # ── Calls and queries ────────────────────────────────────────────────────

    async def call(
        self,
        scope: AccessScope | Session,
        connector: str,
        entity_id: Any,
        action: Any,
        data: Any = None,
        *,
        confirmed: bool = False,
    ) -> Any:
        """Run one action; returns the connector's result. Raises
        ``ConnectorError``. Accepts a bare scope (``POST /action`` without a
        stream on this instance) or an open session; a closed session is
        refused. The account need not be connected: the call is demand."""
        return await self._gate.call(_scope_of(scope), connector, entity_id, action, data, confirmed=confirmed)

    async def query(self, scope: AccessScope | Session, connector: str, kind: Any, params: Any) -> Any:
        """Run one query of the closed list (CONTRACTS §3). Raises ``ConnectorError``."""
        return await self._gate.query(_scope_of(scope), connector, kind, params)

    async def states(self, scope: AccessScope | Session, connector: str, entity_ids: Any) -> dict[str, Any]:
        """Host-internal ``states`` query (never over HTTP): ``{entity_id: {s,
        lc?}}``, a missing id is unknown. Raises ``ConnectorError``."""
        return await self._gate.states(_scope_of(scope), connector, entity_ids)

    # ── Read-only views for H2b ──────────────────────────────────────────────

    def describe(self, scope: AccessScope | None = None) -> list[dict[str, Any]]:
        """Connectors on the bus with their declaration; with a scope, also the
        resolved account for that user — kind and label only, never the id.

        ``accounts_api`` says where the accounts of a connector are managed
        (``{plugin, base, permission}``): only for a connector that declares an
        ``account_schema`` and is an active connector plugin (``plugins.py``),
        else None."""
        out = []
        for name in self.registry.names():
            entry = self.registry.describe(name)
            assert entry is not None
            plugin = self._plugin_lookup(name) if entry.get("account_schema") is not None else None
            entry["accounts_api"] = None if plugin is None else accounts_api(plugin)
            if scope is not None:
                resolution = self.resolve(scope, name)
                account = next((a for a in self.registry.accounts(name) if a.id == resolution.account_id), None)
                entry["access"] = self._view(name, resolution)
                entry["account"] = None if account is None else {"label": account.label, "scope": account.scope}
            out.append(entry)
        return out

    def health(self) -> tuple[str, list[str]]:
        """``("ok"|"degraded", details)``. Degraded only when an account this
        instance is using failed; no connectors or no accounts is ``ok``."""
        details: list[str] = []
        failing = 0
        for key in sorted(self._desired):
            status = self.registry.status(key.connector, key.account)
            if status is not None and status.phase in ("auth_failed", "error"):
                failing += 1
                details.append(f"{key.connector}: {status.phase}")
        if not self.registry.names():
            details.append("no connectors")
        return ("degraded" if failing else "ok"), details

    # ── Interest ─────────────────────────────────────────────────────────────

    def _index(self, session: Session) -> None:
        for key in session.keys():
            self._by_key.setdefault(key, set()).add(session.id)

    def _unindex(self, session: Session) -> None:
        for key in session.keys():
            ids = self._by_key.get(key)
            if ids is not None:
                ids.discard(session.id)
                if not ids:
                    del self._by_key[key]

    def _sessions_for(self, key: AccountKey) -> list[Session]:
        return [self._sessions[i] for i in sorted(self._by_key.get(key, ()))]

    def _recompute_interest(self) -> None:
        """Rebuild the wanted entities per account from the open sessions,
        trim the stores and schedule a ``dash:want`` flush."""
        desired: dict[AccountKey, set[str]] = {}
        for key, ids in self._by_key.items():
            owner = self._personal_owner(key)
            for session_id in ids:
                session = self._sessions[session_id]
                if owner is not None and session.user != owner:
                    # Unreachable through resolve_account; kept as a second lock.
                    self._drops.error("want:foreign", "personal account bound to a foreign session; ignored")
                    continue
                desired.setdefault(key, set()).update(session.scope.uses[key.connector].entities)
        self._desired = {}
        for key, entities in desired.items():
            if not entities:
                continue
            if len(entities) > limits.MAX_ENTITIES_PER_ACCOUNT:
                self._drops.error(
                    f"want:cap:{key.connector}",
                    f"connector {key.connector}: more than {limits.MAX_ENTITIES_PER_ACCOUNT} wanted entities, cut",
                )
                entities = set(sorted(entities)[: limits.MAX_ENTITIES_PER_ACCOUNT])
            self._desired[key] = frozenset(entities)
        for key in self._stores.keys():
            wanted = self._desired.get(key)
            if wanted is None:
                self._stores.drop(key)
            else:
                self._stores.get(key).retain(wanted)
        self._schedule_flush()

    def _personal_owner(self, key: AccountKey) -> str | None:
        account = next((a for a in self.registry.accounts(key.connector) if a.id == key.account), None)
        return account.owner if account is not None and account.scope == "personal" else None

    def _schedule_flush(self) -> None:
        if self._flush_handle is None and self._running:
            self._flush_handle = asyncio.get_running_loop().call_later(self._debounce, self.flush_wants)

    def flush_wants(self) -> None:
        """Send ``dash:want`` for every account whose wanted set differs from
        what the connector last heard. Public for tests and shutdown paths."""
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush_handle = None
        for key in sorted(set(self._desired) | set(self._sent)):
            if not self.registry.is_available(key.connector):
                continue
            wanted = self._desired.get(key, frozenset())
            if self._sent.get(key, frozenset()) == wanted:
                continue
            self._emit_want(key, wanted)
            if wanted:
                self._sent[key] = wanted
            else:
                self._sent.pop(key, None)

    def _emit_want(self, key: AccountKey, entities: frozenset[str]) -> None:
        # A fresh payload every time: the bus hands it to every subscriber.
        self._bus.emit(WANT, {"connector": key.connector, "account": key.account, "entities": sorted(entities)})

    # ── Re-resolution ────────────────────────────────────────────────────────

    def _rebind(self, connector: str) -> None:
        """Resolve every session that uses ``connector`` again; tell each one
        what changed for it."""
        resync: list[Session] = []
        restatus: list[Session] = []
        for session in [s for s in self._sessions.values() if connector in s.scope.uses]:
            old = session.bindings[connector]
            new = self.resolve(session.scope, connector)
            if new == old:
                restatus.append(session)
                continue
            self._unindex(session)
            session.bindings[connector] = new
            self._index(session)
            if (old.account_id, old.ok) != (new.account_id, new.ok):
                resync.append(session)
            else:
                restatus.append(session)
        self._recompute_interest()
        for session in resync:
            self._notify(session, "resync")
        for session in restatus:
            self._notify(session, "status", self.views(session))

    def _notify(self, session: Session, kind: str, data: Any = None) -> None:
        if session.closed:
            return
        try:
            if kind == "states":
                session.sink.states(data)
            elif kind == "status":
                session.sink.status(data)
            else:
                session.sink.resync()
        except Exception:
            self._log.exception("connector session sink failed (%s)", kind)

    # ── Bus handlers (synchronous, never raise) ──────────────────────────────

    def _drop(self, topic: str, payload: Any, exc: Exception) -> None:
        name = payload.get("connector") if isinstance(payload, dict) else None
        label = name if limits.valid_connector(name) else "?"
        self._drops.warning(f"{topic}:{label}", f"dropped {topic} from connector {label}: {exc}")

    def _on_hello(self, payload: Any) -> None:
        if not self._running:
            return
        try:
            hello = parse_hello(payload)
        except ProtocolError as exc:
            self._drop(HELLO, payload, exc)
            return
        try:
            self._apply_hello(hello)
        except Exception:
            self._log.exception("connector hello handling failed")

    def _apply_hello(self, hello: Any) -> None:
        was_available = self.registry.is_available(hello.connector)
        outcome = self.registry.on_hello(hello)
        if outcome is HelloOutcome.REJECTED:
            self._drops.error("hello:full", f"connector {hello.connector} refused: too many connectors")
            return
        if outcome is HelloOutcome.CONFLICT:
            self._drops.error(
                f"hello:conflict:{hello.connector}",
                f"connector name {hello.connector} claimed with a different declaration; "
                "the connector is disabled until it says bye",
            )
            if was_available:
                for key in [k for k in self._sent if k.connector == hello.connector]:
                    self._emit_want(key, frozenset())
                    del self._sent[key]
                self._stores.drop_connector(hello.connector)
                self._rebind(hello.connector)
            return
        if hello.ignored_capabilities:
            self._drops.warning(
                f"hello:caps:{hello.connector}",
                f"connector {hello.connector}: unknown capabilities ignored: {', '.join(hello.ignored_capabilities)}",
            )
        if outcome is HelloOutcome.RESTART:
            # It forgot what we asked for: send every current want again.
            for key in [k for k in self._sent if k.connector == hello.connector]:
                del self._sent[key]
        self._rebind(hello.connector)

    def _on_bye(self, payload: Any) -> None:
        if not self._running:
            return
        try:
            connector = parse_bye(payload)
        except ProtocolError as exc:
            self._drop(BYE, payload, exc)
            return
        try:
            was_conflicted = self.registry.is_conflicted(connector)
            if self.registry.on_bye(connector):
                for key in [k for k in self._sent if k.connector == connector]:
                    del self._sent[key]
                self._stores.drop_connector(connector)
                self._rebind(connector)
                if was_conflicted:
                    # The name is free again; whoever still owns it never got
                    # through, so ask everyone to introduce themselves once more.
                    self._bus.emit(DISCOVER, {})
        except Exception:
            self._log.exception("connector bye handling failed")

    def _on_accounts(self, payload: Any) -> None:
        if not self._running:
            return
        name = payload.get("connector") if isinstance(payload, dict) else None
        hello = self.registry.hello(name) if isinstance(name, str) else None
        if hello is None:
            self._drop(ACCOUNTS, payload, ProtocolError("connector unknown or in conflict"))
            return
        if hello.account_schema is None:
            return  # only the implicit default; nothing to replace
        try:
            accounts = parse_accounts(payload, personal_allowed=hello.account_schema.personal)
        except ProtocolError as exc:
            self._drop(ACCOUNTS, payload, exc)
            # Fail closed: an account that may have been revoked must not stay in use.
            changed = self.registry.clear_accounts(hello.connector)
        else:
            changed = self.registry.set_accounts(accounts)
        if changed:
            try:
                self._rebind(hello.connector)
            except Exception:
                self._log.exception("connector account handling failed")

    def _on_status(self, payload: Any) -> None:
        if not self._running:
            return
        try:
            status = parse_status(payload)
        except ProtocolError as exc:
            self._drop(STATUS, payload, exc)
            return
        if not self.registry.set_status(status):
            return
        key = AccountKey(status.connector, status.account)
        for session in self._sessions_for(key):
            self._notify(session, "status", self.views(session))

    def _on_state(self, payload: Any) -> None:
        if not self._running:
            return
        try:
            batch = parse_state_batch(payload)
        except ProtocolError as exc:
            self._drop(STATE, payload, exc)
            return
        key = AccountKey(batch.connector, batch.account)
        wanted = self._desired.get(key)
        if not wanted or not self.registry.has_account(batch.connector, batch.account):
            self._drops.warning(f"state:unwanted:{batch.connector}", f"state for an account not wanted here: {key}")
            return
        unrequested = [e for e in batch.changes if e not in wanted]
        if unrequested:
            self._drops.warning(
                f"state:extra:{batch.connector}",
                f"connector {batch.connector} sent {len(unrequested)} state(s) nobody asked for; ignored",
            )
        changed = self._stores.get(key).apply(batch.full, batch.changes, wanted)
        if not changed:
            return
        for session in self._sessions_for(key):
            entities = session.scope.uses[key.connector].entities
            frame = {
                browser_key(key.connector, entity_id): None if state is None else copy_state(state)
                for entity_id, state in changed.items()
                if entity_id in entities
            }
            if frame:
                self._notify(session, "states", frame)


def _scope_of(target: AccessScope | Session) -> AccessScope:
    if isinstance(target, Session):
        if target.closed:
            raise ConnectorError("session_closed", "the stream is closed", ERRORS["session_closed"])
        return target.scope
    return target
