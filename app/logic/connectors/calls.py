"""The gate in front of ``dash:call`` and ``dash:query``.

A call is checked in this order, each failure with its own stable code:

1. the scope uses the connector and resolved an account for it,
2. the entity is one of the scope's entities and has a control rule that
   is not read-only, allows the action and — if it asks — got a confirmation,
3. the connector is on the bus and has the capability,
4. the action is declared for the entity's domain,
5. the parameters match the declaration,
6. the account's last known phase does not rule the call out,

then sent with ``ctx.request`` and the reply checked. Queries follow the same
pattern with the closed list of kinds from CONTRACTS §3. The request carries
only values rebuilt from validated input.

``states`` is the one host-internal kind (``HOST_QUERY_KINDS``): ``query``
refuses it like any unknown kind, only ``states`` sends it — after checking
every named entity exactly as a single-entity query checks its one.

A call is demand (CONTRACTS §3): the account need not be connected on this
instance — behind a load balancer the stream that made the connector connect
may live on another one. The phase only decides how long to wait
(``_budget``):

==============================  =============================================
phase on this instance          host
==============================  =============================================
``connected``                   send, wait ``timeout`` (the call alone)
none, ``idle``, ``connecting``  send, wait ``connect_timeout`` (connect + call)
``error``                       same — transient or a full connection cap;
                                the connector answers ``not_connected`` itself
``auth_failed`` (fresh)         refuse ``not_connected`` without a request, so
                                refused credentials are not hammered
``auth_failed`` (older than     send as for ``idle`` — one retry; a connector
``auth_failed_hold``)           that fails again re-reports and renews the hold
==============================  =============================================

A connector that answers ``not_connected`` (it could not connect in time) is
reported as ``not_connected`` (503), not as ``rejected``.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import limits
from .accounts import Resolution
from .actionspec import ParamError, validate_call
from .bus import BusPort
from .protocol import CALL, CALL_RESULT, QUERY, QUERY_KINDS, QUERY_RESULT, Reply, parse_reply, parse_states_result
from .registry import ConnectorRegistry
from .sanitize import ProtocolError, is_number
from .sessions import AccessScope


class ConnectorError(Exception):
    """A call or query that was refused or failed. ``code`` is stable and safe
    to show; ``status`` is the HTTP status H2b should answer with."""

    def __init__(self, code: str, message: str, status: int, detail: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.detail = detail

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "message": str(self)}
        if self.detail:
            out["detail"] = self.detail
        return out


# code → HTTP status
ERRORS: dict[str, int] = {
    "session_closed": 409,
    "connector_not_in_dashboard": 403,
    "no_access": 403,
    "bad_entity": 422,
    "entity_not_in_dashboard": 403,
    "not_controllable": 403,
    "readonly": 403,
    "action_not_allowed": 403,
    "confirmation_required": 409,
    "connector_unavailable": 503,
    "capability_missing": 403,
    "manage_required": 403,
    "action_not_declared": 403,
    "bad_query": 422,
    "bad_parameter": 422,
    "not_connected": 503,
    "timeout": 504,
    "rejected": 502,
    "bad_reply": 502,
    "bus_error": 500,
}


def _fail(code: str, message: str, detail: str | None = None) -> ConnectorError:
    return ConnectorError(code, message, ERRORS[code], detail)


@dataclass(frozen=True)
class Target:
    """Where a checked request goes."""

    connector: str
    account: str


Resolver = Callable[[AccessScope, str], Resolution]


# Connector reply codes that keep their meaning towards the caller. Every other
# refusal after the host's own checks is a disagreement between host and
# connector and stays ``rejected`` (502) with the code in ``detail``.
PASSED_THROUGH = frozenset({"not_connected"})


class CallGate:
    def __init__(
        self,
        bus: BusPort,
        registry: ConnectorRegistry,
        resolve: Resolver,
        *,
        timeout: float = limits.CALL_TIMEOUT_SECONDS,
        connect_timeout: float = limits.CONNECT_CALL_TIMEOUT_SECONDS,
        auth_failed_hold: float = limits.AUTH_FAILED_HOLD_SECONDS,
    ) -> None:
        self._bus = bus
        self._registry = registry
        self._resolve = resolve
        self._timeout = timeout
        self._connect_timeout = max(connect_timeout, timeout)
        self._auth_hold = auth_failed_hold

    # ── Shared checks ────────────────────────────────────────────────────────

    def _access(self, scope: AccessScope, connector: str) -> Target:
        if connector not in scope.uses:
            raise _fail("connector_not_in_dashboard", "this dashboard does not use that connector")
        if self._registry.hello(connector) is None:
            raise _fail("connector_unavailable", "connector is not available")
        resolution = self._resolve(scope, connector)
        if not resolution.ok or resolution.account_id is None:
            raise _fail("no_access", "no account for this connector", resolution.access)
        return Target(connector, resolution.account_id)

    def _entity(self, scope: AccessScope, connector: str, entity_id: Any) -> str:
        if not limits.valid_entity_id(entity_id):
            raise _fail("bad_entity", "entity id is malformed")
        if entity_id not in scope.uses[connector].entities:
            raise _fail("entity_not_in_dashboard", "entity is not part of this dashboard")
        return entity_id

    def _capable(self, connector: str, capability: str) -> None:
        hello = self._registry.hello(connector)
        if hello is None:
            raise _fail("connector_unavailable", "connector is not available")
        if capability not in hello.capabilities:
            raise _fail("capability_missing", f"connector does not offer {capability}")

    def _budget(self, target: Target) -> float:
        """How long to wait for the reply, from the account's last known phase
        here (table in the module docstring). Raises for fresh ``auth_failed``."""
        status = self._registry.status(target.connector, target.account)
        if status is None:
            return self._connect_timeout
        if status.phase == "connected":
            return self._timeout
        if status.phase == "auth_failed":
            age = self._registry.status_age(target.connector, target.account)
            if age is not None and age < self._auth_hold:
                raise _fail("not_connected", "the service refused this account's credentials", "auth_failed")
        return self._connect_timeout

    async def _send(
        self, topic: str, reply_topic: str, payload: dict[str, Any], max_chars: int, timeout: float
    ) -> Reply:
        try:
            raw = await self._bus.request(topic, payload, reply_topic=reply_topic, timeout=timeout)
        except Exception as exc:  # the bus port raised (permissions, shutdown)
            raise _fail("bus_error", "request could not be sent") from exc
        if raw is None:
            raise _fail("timeout", "connector did not answer in time")
        try:
            reply = parse_reply(raw, max_chars=max_chars)
        except ProtocolError as exc:
            raise _fail("bad_reply", "connector sent a malformed reply") from exc
        if not reply.ok:
            if reply.error_code in PASSED_THROUGH:
                raise _fail(reply.error_code, reply.error_message or "connector could not serve the request")
            raise _fail("rejected", reply.error_message or "connector refused the request", reply.error_code)
        return reply

    # ── Calls ────────────────────────────────────────────────────────────────

    async def call(
        self, scope: AccessScope, connector: str, entity_id: Any, action: Any, data: Any, *, confirmed: bool = False
    ) -> Any:
        if not isinstance(action, str) or not 0 < len(action) <= limits.MAX_ACTION_NAME:
            raise _fail("bad_parameter", "action must be a short text")
        target = self._access(scope, connector)
        entity = self._entity(scope, connector, entity_id)
        rule = scope.uses[connector].control.get(entity)
        if rule is None:
            raise _fail("not_controllable", "entity cannot be controlled from this dashboard")
        if rule.readonly:
            raise _fail("readonly", "entity is display only here")
        if rule.actions is not None and action not in rule.actions:
            raise _fail("action_not_allowed", "action is not allowed for this entity on this dashboard")
        if rule.confirm and confirmed is not True:
            raise _fail("confirmation_required", "this entity asks for confirmation before switching")
        self._capable(connector, "actions")
        hello = self._registry.hello(connector)
        assert hello is not None
        domain = entity.split(".", 1)[0]
        specs = hello.actions.get(domain, {}).get(action)
        if specs is None:
            raise _fail("action_not_declared", "action is not declared for this domain")
        try:
            clean = validate_call(specs, data)
        except ParamError as exc:
            raise _fail("bad_parameter", str(exc)) from exc
        budget = self._budget(target)
        payload = {
            "connector": target.connector,
            "account": target.account,
            "entity_id": entity,
            "action": action,
            "data": clean,
            "user": scope.user,
        }
        reply = await self._send(CALL, CALL_RESULT, payload, limits.MAX_RESULT_CHARS, budget)
        return reply.result

    # ── Queries ──────────────────────────────────────────────────────────────

    async def query(self, scope: AccessScope, connector: str, kind: Any, params: Any) -> Any:
        if not isinstance(kind, str) or kind not in QUERY_KINDS:
            raise _fail("bad_query", "unknown query kind")
        if kind == "registries" and scope.manage is not True:
            # The registries list everything the service knows, not just what
            # a dashboard shows: only for those who edit dashboards.
            raise _fail("manage_required", "registries are only available to dashboard editors")
        target = self._access(scope, connector)
        if not isinstance(params, dict):
            raise _fail("bad_parameter", "params must be an object")
        clean = self._query_params(scope, connector, kind, params)
        self._capable(connector, kind)
        budget = self._budget(target)
        payload = {
            "connector": target.connector,
            "account": target.account,
            "kind": kind,
            "params": clean,
            "user": scope.user,
        }
        max_chars = limits.MAX_IMAGE_BYTES * 4 // 3 + 1024 if kind == "image" else limits.MAX_RESULT_CHARS
        reply = await self._send(QUERY, QUERY_RESULT, payload, max_chars, budget)
        try:
            return check_query_result(kind, reply.result)
        except ProtocolError as exc:
            raise _fail("bad_reply", f"connector sent a malformed {kind} result") from exc

    async def states(self, scope: AccessScope, connector: str, entity_ids: Any) -> dict[str, dict[str, Any]]:
        """The current state of up to 50 entities, ``{entity_id: {s, lc?}}``.
        Host-internal (the window check before the away sequence), never
        reachable over HTTP. Every id passes the same check as the one entity of
        a single-entity query; one that fails refuses the whole query. An id
        missing from the result is unknown. Needs the capability ``state``."""
        target = self._access(scope, connector)
        requested = self._states_params(scope, connector, entity_ids)
        self._capable(connector, "state")
        budget = self._budget(target)
        payload = {
            "connector": target.connector,
            "account": target.account,
            "kind": "states",
            "params": {"entity_ids": list(requested)},
            "user": scope.user,
        }
        reply = await self._send(QUERY, QUERY_RESULT, payload, limits.MAX_STATES_RESULT_CHARS, budget)
        try:
            return parse_states_result(reply.result, frozenset(requested))
        except ProtocolError as exc:
            raise _fail("bad_reply", "connector sent a malformed states result") from exc

    def _states_params(self, scope: AccessScope, connector: str, entity_ids: Any) -> tuple[str, ...]:
        if not isinstance(entity_ids, (list, tuple)) or not 0 < len(entity_ids) <= limits.MAX_STATES_PER_QUERY:
            raise _fail("bad_parameter", f"states takes 1-{limits.MAX_STATES_PER_QUERY} entity ids")
        clean = tuple(self._entity(scope, connector, entity_id) for entity_id in entity_ids)
        if len(set(clean)) != len(clean):
            raise _fail("bad_parameter", "states takes every entity id once")
        return clean

    def _query_params(self, scope: AccessScope, connector: str, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        if kind == "registries":
            if params:
                raise _fail("bad_parameter", "registries takes no parameters")
            return {}
        expected = {"entity_id", "from", "to"} if kind in ("history", "calendar") else {"entity_id"}
        if set(params) != expected:
            raise _fail("bad_parameter", f"{kind} takes exactly: {', '.join(sorted(expected))}")
        entity = self._entity(scope, connector, params["entity_id"])
        domain = entity.split(".", 1)[0]
        if kind in ("calendar", "todo", "image") and domain != kind:
            raise _fail("bad_parameter", f"{kind} queries need a {kind} entity")
        if kind not in ("history", "calendar"):
            return {"entity_id": entity}
        start, end = params["from"], params["to"]
        if not is_number(start) or not is_number(end) or not 0 <= start < end:
            raise _fail("bad_parameter", "from/to must be epoch seconds with from < to")
        span = limits.MAX_HISTORY_SPAN_SECONDS if kind == "history" else limits.MAX_CALENDAR_SPAN_SECONDS
        if end - start > span:
            raise _fail("bad_parameter", f"time range longer than {span // 86_400} days")
        return {"entity_id": entity, "from": start, "to": end}


def check_query_result(kind: str, result: Any) -> Any:
    """Shape check per kind (sizes were bounded by ``parse_reply``)."""
    if kind == "image":
        if not isinstance(result, dict) or set(result) != {"content_type", "data"}:
            raise ProtocolError("image result must be {content_type, data}")
        if result["content_type"] not in limits.IMAGE_CONTENT_TYPES:
            raise ProtocolError("image content type not allowed")
        data = result["data"]
        if not isinstance(data, str) or len(data) > limits.MAX_IMAGE_BYTES * 4 // 3 + 4:
            raise ProtocolError("image too large")
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProtocolError("image data is not base64") from exc
        if not raw or len(raw) > limits.MAX_IMAGE_BYTES:
            raise ProtocolError("image empty or too large")
        return {"content_type": result["content_type"], "data": data}
    if kind == "registries":
        if not isinstance(result, dict):
            raise ProtocolError("registries result must be an object")
        return result
    if not isinstance(result, list) or any(not isinstance(item, dict) for item in result):
        raise ProtocolError(f"{kind} result must be a list of objects")
    return result
