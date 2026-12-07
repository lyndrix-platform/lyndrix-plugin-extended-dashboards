"""The built-in ``demo`` connector — written as if it were its own plugin.

It talks to the host only through the bus contract (``dash:*`` topics), so it
is the reference for connector authors and the fixture for the conformance
suite. It invents a plausible state for whatever entity it is asked for (the
same ideas as the legacy demo backend), switches lights and covers on calls,
and answers every query kind with a small synthetic result.

What a real connector does, this one does too:

* ``hello`` on start and on ``dash:discover``; ``accounts`` right after,
* connect an account when ``dash:want`` names entities for it **or** a
  ``dash:call`` / ``dash:query`` arrives for it (a call is demand of its own —
  behind a load balancer the stream and the action land on different
  instances), at most ``max_connections`` at once; a call that cannot get a
  connection is answered ``not_connected``,
* disconnect ``idle_seconds`` (the contract's 60 s linger) after the want is
  empty and no call is running,
* ``full`` state after a (re)connect, then changes, batched at most every
  ``batch_interval`` seconds per connector, only for wanted entities — never a
  state for an account whose want is empty; ``null`` when an entity vanishes,
* answer the host-internal ``states`` query (capability ``state``) from the
  same invented states, without a want — no attributes in that reply,
* check every call and query again before connecting — account known, the
  personal account's owner is the calling user, entity id well-formed, action
  declared, parameters valid,
* ``bye`` on stop.

Without ``accounts`` it has no ``account_schema`` and exactly the account
``default``. With ``accounts`` (tests, demos of shared/personal access) it
declares a schema and reports that list; states differ per account (the
``friendly_name`` names the account) so isolation is visible.

Not a bug: the demo invents its states per process. Two core instances run
two demo connectors, so the same entity can show different states on each (a
switch on instance B is not seen by a stream on instance A). A real connector
reads its states from the device, which both instances share.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import time
from collections.abc import Callable, Iterable
from typing import Any

from ...model.catalog import DISPLAY_DOMAINS, DOMAIN_ACTIONS
from ..demo import initial_state
from . import limits
from .actionspec import ParamError, parse_actions, validate_call
from .bus import BusPort
from .protocol import (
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
)

DEMO_NAME = "demo"
VERSION = "1.0.0"
# A 1×1 transparent PNG — enough for an image card to show something.
PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def catalog_actions() -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """The built-in positive list (``model/catalog.py``) as an action spec.
    Also proves that the spec vocabulary can say everything that list says."""
    kinds = {"int": "int", "float": "float", "rgb": "rgb", "str": "string"}
    table: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for domain, actions in DOMAIN_ACTIONS.items():
        table[domain] = {}
        for action, params in actions.items():
            specs: dict[str, dict[str, Any]] = {}
            for name, param in params.items():
                spec: dict[str, Any] = {"type": kinds[param.kind], "required": param.required}
                if param.kind in ("int", "float"):
                    spec.update(min=param.min, max=param.max)
                elif param.kind == "str":
                    spec.update(min_length=int(param.min), max_length=int(param.max))
                specs[name] = spec
            table[domain][action] = specs
    return table


ACCOUNT_SCHEMA = {
    "fields": [{"key": "token", "label": "Token", "type": "secret", "required": True}],
    "personal": True,
    "test": False,
}


class DemoConnector:
    def __init__(
        self,
        bus: BusPort,
        *,
        name: str = DEMO_NAME,
        accounts: Iterable[dict[str, Any]] | None = None,
        clock: Callable[[], float] = time.time,
        seed: int = 0,
        batch_interval: float = 0.1,
        idle_seconds: float = limits.CONNECTION_LINGER_SECONDS,
        tick: float | None = None,
        max_connections: int = 20,
    ) -> None:
        self._bus = bus
        self.name = name
        self._clock = clock
        self._seed = seed
        self._batch_interval = batch_interval
        self._idle_seconds = idle_seconds
        self._tick = tick
        self._max_connections = max_connections
        self._schema = None if accounts is None else ACCOUNT_SCHEMA
        self._account_list = (
            [{"id": "default", "label": "Demo", "scope": "shared", "groups": [], "default": True}]
            if accounts is None
            else [dict(a) for a in accounts]
        )
        self._actions = catalog_actions()
        self._specs = parse_actions(self._actions, frozenset(self._domains()))
        self._subscribed = False
        self._running = False
        # Test hook (``override_states``): entity → state string, or None for
        # "missing from a ``states`` reply". Survives reconnects.
        self._states_override: dict[str, str | None] = {}
        self._reset()

    def _reset(self) -> None:
        self._wants: dict[str, frozenset[str]] = {}
        self._connected: set[str] = set()
        self._states: dict[str, dict[str, dict[str, Any]]] = {}
        self._pending: dict[str, dict[str, dict[str, Any] | None]] = {}
        self._pending_full: set[str] = set()
        self._flush_handle: asyncio.TimerHandle | None = None
        self._idle: dict[str, asyncio.TimerHandle] = {}
        self._busy: dict[str, int] = {}  # account → calls/queries running
        self._ticker: asyncio.Task[None] | None = None

    # ── Declaration ──────────────────────────────────────────────────────────

    def _domains(self) -> list[str]:
        return sorted(set(DOMAIN_ACTIONS) | DISPLAY_DOMAINS)

    def hello_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "connector": self.name,
            "name": "Demo",
            "version": VERSION,
            "domains": self._domains(),
            "capabilities": ["state", "actions", "history", "calendar", "todo", "image", "registries"],
            "actions": self._actions,
        }
        if self._schema is not None:
            payload["account_schema"] = self._schema
        return payload

    def _account(self, account_id: Any) -> dict[str, Any] | None:
        return next((a for a in self._account_list if a["id"] == account_id), None)

    # ── Lifecycle ────────────────────────────────────────────────────────────

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        if not self._subscribed:
            self._bus.subscribe(DISCOVER)(self._on_discover)
            self._bus.subscribe(WANT)(self._on_want)
            self._bus.subscribe(CALL)(self._on_call)
            self._bus.subscribe(QUERY)(self._on_query)
            self._subscribed = True
        self._running = True
        if self._tick and self._ticker is None:
            self._ticker = asyncio.get_running_loop().create_task(self._run_ticker())
        self._announce()

    def stop(self) -> None:
        self._cancel_timers()
        self._running = False
        self._bus.emit(BYE, {"connector": self.name})
        self._reset()

    def crash_restart(self) -> None:
        """Test hook: forget everything and introduce yourself again without a
        ``bye`` — what a connector does after an unclean reload."""
        self._cancel_timers()
        self._reset()
        self._announce()

    def set_accounts(self, accounts: Iterable[dict[str, Any]]) -> None:
        """Test hook: an admin changed the accounts."""
        self._account_list = [dict(a) for a in accounts]
        known = {a["id"] for a in self._account_list}
        for account in [a for a in set(self._wants) | self._connected if a not in known]:
            self._cancel_idle(account)
            self._disconnect(account)
            self._wants.pop(account, None)
        self._emit_accounts()

    def _cancel_timers(self) -> None:
        if self._flush_handle is not None:
            self._flush_handle.cancel()
        for handle in self._idle.values():
            handle.cancel()
        if self._ticker is not None:
            self._ticker.cancel()

    def _announce(self) -> None:
        self._bus.emit(HELLO, self.hello_payload())
        self._emit_accounts()

    def _emit_accounts(self) -> None:
        self._bus.emit(ACCOUNTS, {"connector": self.name, "accounts": [dict(a) for a in self._account_list]})

    def _status(self, account: str, phase: str, error: str | None = None) -> None:
        payload: dict[str, Any] = {"connector": self.name, "account": account, "phase": phase}
        if error:
            payload["error"] = error
        self._bus.emit(STATUS, payload)

    def _on_discover(self, _payload: Any) -> None:
        if self._running:
            self._announce()

    # ── Interest ─────────────────────────────────────────────────────────────

    def _on_want(self, payload: Any) -> None:
        if not self._running or not isinstance(payload, dict) or payload.get("connector") != self.name:
            return
        account = payload.get("account")
        entities = payload.get("entities")
        if self._account(account) is None or not isinstance(entities, list):
            return
        assert isinstance(account, str)
        wanted = frozenset(e for e in entities if limits.valid_entity_id(e))
        if len(wanted) > limits.MAX_ENTITIES_PER_ACCOUNT:
            return
        previous = self._wants.get(account, frozenset())
        self._wants[account] = wanted
        if not wanted:
            self._schedule_idle(account)
            return
        self._cancel_idle(account)
        fresh = account not in self._connected
        if fresh and not self._connect(account):
            return
        if fresh or not previous:
            # New connection, or the first want for one a call opened: full state.
            self._queue(account, {e: self._state(account, e) for e in sorted(wanted)}, full=True)
            return
        added = sorted(wanted - previous)
        if added:
            self._queue(account, {e: self._state(account, e) for e in added})

    def _connect(self, account: str) -> bool:
        """Open the account's connection (a real connector would log in here).
        False when the connection cap is reached."""
        if account in self._connected:
            return True
        if len(self._connected) >= self._max_connections:
            self._status(account, "error", "too many connections")
            return False
        self._status(account, "connecting")
        self._connected.add(account)
        self._status(account, "connected")
        return True

    def _begin(self, account: str) -> bool:
        """A call or query starts: it is demand of its own. Connects on demand;
        False (→ ``not_connected``) when no connection can be had."""
        self._cancel_idle(account)
        if not self._connect(account):
            return False
        self._busy[account] = self._busy.get(account, 0) + 1
        return True

    def _end(self, account: str) -> None:
        left = self._busy.get(account, 0) - 1
        if left > 0:
            self._busy[account] = left
            return
        self._busy.pop(account, None)
        self._schedule_idle(account)

    def _cancel_idle(self, account: str) -> None:
        idle = self._idle.pop(account, None)
        if idle is not None:
            idle.cancel()

    def _schedule_idle(self, account: str) -> None:
        """Linger: disconnect ``idle_seconds`` after the want is empty and the
        last call finished (whichever is later)."""
        if (
            account in self._connected
            and account not in self._idle
            and not self._wants.get(account)
            and not self._busy.get(account)
        ):
            loop = asyncio.get_running_loop()
            self._idle[account] = loop.call_later(self._idle_seconds, self._disconnect, account)

    def _disconnect(self, account: str) -> None:
        self._idle.pop(account, None)
        if account in self._connected:
            self._connected.discard(account)
            self._states.pop(account, None)
            self._pending.pop(account, None)
            self._pending_full.discard(account)
            self._status(account, "idle")

    # ── States ───────────────────────────────────────────────────────────────

    def _state(self, account: str, entity_id: str) -> dict[str, Any]:
        states = self._states.setdefault(account, {})
        if entity_id not in states:
            state = initial_state(entity_id, self._clock())
            label = (self._account(account) or {}).get("label", account)
            state["a"]["friendly_name"] = f"{entity_id.split('.', 1)[1]} ({label})"
            state["lc"] = max(0.0, float(state["lc"]))
            states[entity_id] = state
        return states[entity_id]

    def _queue(self, account: str, changes: dict[str, dict[str, Any] | None], *, full: bool = False) -> None:
        if full:
            self._pending[account] = {}
            self._pending_full.add(account)
        pending = self._pending.setdefault(account, {})
        for entity_id, state in changes.items():
            pending[entity_id] = None if state is None else _copy(state)
        if self._flush_handle is None:
            self._flush_handle = asyncio.get_running_loop().call_later(self._batch_interval, self.flush)

    def flush(self) -> None:
        """Send everything pending, one ``dash:state`` per account."""
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush_handle = None
        pending, self._pending = self._pending, {}
        full, self._pending_full = self._pending_full, set()
        for account, changes in sorted(pending.items()):
            wanted = self._wants.get(account, frozenset())
            if account not in self._connected:
                continue
            changes = {e: s for e, s in changes.items() if e in wanted}
            if changes or account in full:
                self._bus.emit(
                    STATE, {"connector": self.name, "account": account, "full": account in full, "changes": changes}
                )

    def change(self, account: str, entity_id: str, state: str | None = None, **attrs: Any) -> None:
        """Change an entity as if the service did (also used by calls)."""
        current = self._state(account, entity_id)
        if state is not None:
            current["s"] = state
        current["a"].update(attrs)
        current["lc"] = self._clock()
        if entity_id in self._wants.get(account, ()):
            self._queue(account, {entity_id: current})

    def override_states(self, overrides: dict[str, str | None]) -> None:
        """Test hook for ``states`` replies only: an entity mapped to a string
        reports that state (e.g. ``unavailable``), one mapped to ``None`` is
        left out of the reply. Replaces earlier overrides; ``{}`` clears."""
        self._states_override = dict(overrides)

    def remove_entity(self, account: str, entity_id: str) -> None:
        """Test hook: the entity was deleted at the service → ``null``."""
        self._states.get(account, {}).pop(entity_id, None)
        if entity_id in self._wants.get(account, ()):
            self._queue(account, {entity_id: None})

    async def _run_ticker(self) -> None:
        step = 0
        while True:
            await asyncio.sleep(self._tick or 5.0)
            step += 1
            for account in sorted(self._connected):
                for entity_id in sorted(e for e in self._wants.get(account, ()) if e.startswith("sensor.")):
                    if "power" in entity_id:
                        self.change(account, entity_id, str(600 + (step * 137 + self._seed) % 500))

    # ── Calls and queries ────────────────────────────────────────────────────

    def _reply(self, topic: str, request_id: str, result: Any = None, error: tuple[str, str] | None = None) -> None:
        if error is None:
            self._bus.emit(topic, {"request_id": request_id, "ok": True, "result": result})
        else:
            self._bus.emit(
                topic, {"request_id": request_id, "ok": False, "error": {"code": error[0], "message": error[1]}}
            )

    def _check_request(self, payload: Any) -> tuple[str, str, str] | None:
        """Common checks; returns (request_id, account, user) or None when the
        request is not for us or cannot be answered."""
        if not self._running or not isinstance(payload, dict) or payload.get("connector") != self.name:
            return None
        request_id = payload.get("request_id")
        if not isinstance(request_id, str) or not 0 < len(request_id) <= 64:
            return None
        return request_id, payload.get("account"), payload.get("user")  # type: ignore[return-value]

    def _refuse(self, account: Any, user: Any) -> tuple[str, str] | None:
        """Account checks — before anything connects."""
        record = self._account(account)
        if record is None:
            return ("unknown_account", "no such account")
        if record["scope"] == "personal" and record.get("owner") != user:
            return ("forbidden", "personal account of another user")
        return None

    def _on_call(self, payload: Any) -> None:
        checked = self._check_request(payload)
        if checked is None:
            return
        request_id, account, user = checked
        entity_id = payload.get("entity_id")
        refusal = self._refuse(account, user)
        if refusal is None and not limits.valid_entity_id(entity_id):
            refusal = ("bad_entity", "entity id is malformed")
        if refusal is not None:
            self._reply(CALL_RESULT, request_id, error=refusal)
            return
        domain = entity_id.split(".", 1)[0]
        specs = self._specs.get(domain, {}).get(payload.get("action"))  # type: ignore[arg-type]
        if specs is None:
            self._reply(CALL_RESULT, request_id, error=("action_not_declared", "action not declared"))
            return
        try:
            data = validate_call(specs, payload.get("data"))
        except ParamError as exc:
            self._reply(CALL_RESULT, request_id, error=("bad_parameter", str(exc)))
            return
        # Every check passed: only now is the call demand. The entity need not
        # be wanted — the demo knows every well-formed entity.
        if not self._begin(account):
            self._reply(CALL_RESULT, request_id, error=("not_connected", "account could not be connected"))
            return
        try:
            self._apply(account, entity_id, payload["action"], data)
            self._reply(CALL_RESULT, request_id)
        finally:
            self._end(account)

    def _apply(self, account: str, entity_id: str, action: str, data: dict[str, Any]) -> None:
        domain = entity_id.split(".", 1)[0]
        current = self._state(account, entity_id)
        if domain in ("light", "switch", "input_boolean", "fan"):
            turn_on = action == "turn_on" or (action == "toggle" and current["s"] != "on")
            attrs: dict[str, Any] = {}
            if turn_on and domain == "light":
                if "brightness_pct" in data:
                    attrs["brightness"] = round(data["brightness_pct"] * 2.55)
                if "color_temp_kelvin" in data:
                    attrs.update(color_temp_kelvin=data["color_temp_kelvin"], color_mode="color_temp")
                if "rgb_color" in data:
                    attrs.update(rgb_color=data["rgb_color"], color_mode="hs")
            self.change(account, entity_id, "on" if turn_on else "off", **attrs)
        elif domain == "cover":
            position = {"open_cover": 100, "close_cover": 0}.get(action, data.get("position"))
            if position is not None:
                self.change(account, entity_id, "closed" if position == 0 else "open", current_position=position)
        elif domain in ("input_select", "select"):
            self.change(account, entity_id, data["option"])
        elif domain == "climate":
            self.change(account, entity_id, temperature=data["temperature"])
        elif domain == "media_player" and action == "volume_set":
            self.change(account, entity_id, volume_level=data["volume_level"])
        elif domain == "vacuum":
            self.change(account, entity_id, {"start": "cleaning", "pause": "paused"}.get(action, "docked"))
        else:
            self.change(account, entity_id)

    def _on_query(self, payload: Any) -> None:
        checked = self._check_request(payload)
        if checked is None:
            return
        request_id, account, user = checked
        kind, params = payload.get("kind"), payload.get("params")
        refusal = self._refuse(account, user)
        if refusal is None and not isinstance(params, dict):
            refusal = ("bad_parameter", "params must be an object")
        if refusal is None:
            refusal = _query_refusal(kind, params)
        if refusal is not None:
            self._reply(QUERY_RESULT, request_id, error=refusal)
            return
        if not self._begin(account):
            self._reply(QUERY_RESULT, request_id, error=("not_connected", "account could not be connected"))
            return
        try:
            self._reply(QUERY_RESULT, request_id, self._answer(account, kind, params))
        finally:
            self._end(account)

    def _answer(self, account: str, kind: str, params: dict[str, Any]) -> Any:
        now = self._clock()
        if kind == "states":
            return {"states": self._states_reply(account, params["entity_ids"])}
        if kind == "registries":
            return {"areas": [{"id": "living_room", "name": "Wohnzimmer"}]}
        if kind == "history":
            start, end = params["from"], params["to"]
            step = max((end - start) / 4, 1)
            current = self._state(account, params["entity_id"])["s"]
            return [{"s": current, "lc": start + i * step} for i in range(4)]
        if kind == "calendar":
            return [{"summary": "Beispieltermin", "start": now + 7200, "end": now + 10800, "all_day": False}]
        if kind == "todo":
            items = ["Beispielaufgabe eins", "Beispielaufgabe zwei"]
            return [{"summary": s, "uid": f"demo-{i}", "status": "needs_action"} for i, s in enumerate(items)]
        return {"content_type": "image/png", "data": base64.b64encode(PIXEL_PNG).decode("ascii")}

    def _states_reply(self, account: str, entity_ids: list[str]) -> dict[str, dict[str, Any]]:
        """``{entity_id: {s, lc}}`` for the requested ids — never attributes,
        never an id that was not asked for."""
        out: dict[str, dict[str, Any]] = {}
        for entity_id in entity_ids:
            if entity_id in self._states_override:
                forced = self._states_override[entity_id]
                if forced is not None:
                    out[entity_id] = {"s": forced, "lc": self._clock()}
                continue
            state = self._state(account, entity_id)
            out[entity_id] = {"s": state["s"], "lc": state["lc"]}
        return out

    async def aclose(self) -> None:
        """Stop and wait for the ticker task (tests)."""
        ticker = self._ticker
        self.stop()
        if ticker is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await ticker


def _query_refusal(kind: Any, params: dict[str, Any]) -> tuple[str, str] | None:
    """The connector's own parameter check for a query (the host checked too)."""
    if kind == "registries":
        return None if not params else ("bad_parameter", "registries takes no parameters")
    if kind == "states":
        return _states_refusal(params)
    if kind not in ("history", "calendar", "todo", "image"):
        return ("bad_query", "unknown query kind")
    if not limits.valid_entity_id(params.get("entity_id")):
        return ("bad_entity", "entity id is malformed")
    if kind in ("history", "calendar"):
        start, end = params.get("from"), params.get("to")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (start, end)):
            return ("bad_parameter", "from/to must be numbers")
    return None


def _states_refusal(params: dict[str, Any]) -> tuple[str, str] | None:
    ids = params.get("entity_ids")
    if set(params) != {"entity_ids"} or not isinstance(ids, list):
        return ("bad_parameter", "states takes exactly: entity_ids")
    if not 0 < len(ids) <= limits.MAX_STATES_PER_QUERY:
        return ("bad_parameter", f"states takes 1-{limits.MAX_STATES_PER_QUERY} entity ids")
    if not all(limits.valid_entity_id(e) for e in ids):
        return ("bad_parameter", "entity id is malformed")
    if len(set(ids)) != len(ids):
        return ("bad_parameter", "states takes every entity id once")
    return None


def _copy(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "s": state["s"],
        "a": {k: list(v) if isinstance(v, list) else v for k, v in state["a"].items()},
        **{k: v for k, v in state.items() if k not in ("s", "a")},
    }
