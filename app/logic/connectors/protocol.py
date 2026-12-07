"""The ``dash:*`` messages, validated.

Every inbound payload goes through one ``parse_*`` function here before any
other code sees it. They return frozen dataclasses built from fresh copies, or
raise ``ProtocolError``; the caller drops the message and logs (rate-limited).
Shapes are strict: unknown fields are errors, not ignored, so a typo in a
connector shows up at once instead of half-working.

The reference for the shapes is CONTRACTS §3 / §3.1; ``docs/connector-contract.md``
has examples.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from . import limits
from .actionspec import ParamSpec, parse_actions
from .sanitize import ProtocolError, bounded_text, clip_text, copy_json, is_number, require_keys

# ── Topics ───────────────────────────────────────────────────────────────────

DISCOVER = "dash:discover"
HELLO = "dash:hello"
ACCOUNTS = "dash:accounts"
BYE = "dash:bye"
STATUS = "dash:status"
WANT = "dash:want"
STATE = "dash:state"
CALL = "dash:call"
CALL_RESULT = "dash:call_result"
QUERY = "dash:query"
QUERY_RESULT = "dash:query_result"

#: What the host plugin must declare in its manifest (H2b).
HOST_SUBSCRIBES = (HELLO, ACCOUNTS, BYE, STATUS, STATE, CALL_RESULT, QUERY_RESULT)
HOST_EMITS = (DISCOVER, WANT, CALL, QUERY)

CAPABILITIES = frozenset({"state", "actions", "history", "calendar", "todo", "image", "registries"})
#: Query kinds a browser may ask for (``POST /dashboards/{id}/query``).
QUERY_KINDS = frozenset({"history", "calendar", "todo", "image", "registries"})
#: Query kinds only the host itself sends (``states``: the window check before
#: the away sequence). Never reachable over HTTP; ``CallGate.states`` sends it.
HOST_QUERY_KINDS = frozenset({"states"})
#: Everything a connector may receive as ``dash:query`` ``kind``.
ALL_QUERY_KINDS = QUERY_KINDS | HOST_QUERY_KINDS
PHASES = frozenset({"idle", "connecting", "connected", "auth_failed", "error"})
FIELD_TYPES = frozenset({"string", "secret", "url", "bool", "select"})

# ── Messages ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SchemaField:
    key: str
    label: str
    type: str
    required: bool
    label_key: str | None = None
    options: tuple[str, ...] = ()
    help: str | None = None
    help_key: str | None = None


@dataclass(frozen=True)
class AccountSchema:
    fields: tuple[SchemaField, ...]
    personal: bool
    test: bool


@dataclass(frozen=True)
class Hello:
    connector: str
    name: str
    version: str
    domains: frozenset[str]
    capabilities: frozenset[str]
    actions: Mapping[str, Mapping[str, Mapping[str, ParamSpec]]]
    account_schema: AccountSchema | None = None
    i18n_namespace: str | None = None
    ignored_capabilities: tuple[str, ...] = ()


@dataclass(frozen=True)
class Account:
    id: str
    label: str
    scope: str  # "shared" | "personal"
    owner: str | None = None
    groups: frozenset[str] = frozenset()
    default: bool = False


@dataclass(frozen=True)
class AccountList:
    connector: str
    accounts: tuple[Account, ...]


@dataclass(frozen=True)
class Status:
    connector: str
    account: str
    phase: str
    error: str | None = None


@dataclass(frozen=True)
class StateBatch:
    connector: str
    account: str
    full: bool
    changes: Mapping[str, dict[str, Any] | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Reply:
    ok: bool
    result: Any = None
    error_code: str | None = None
    error_message: str | None = None


# ── Common pieces ────────────────────────────────────────────────────────────


def _object(payload: Any, what: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ProtocolError(f"{what}: payload must be an object")
    if "_origin" in payload:
        # Relayed from another core instance. The connector contract is per
        # instance (CONTRACTS §3); a relayed state or account list would describe
        # connections this instance does not hold.
        raise ProtocolError(f"{what}: relayed from another instance")
    return payload


def connector_name(value: Any) -> str:
    if not limits.valid_connector(value):
        raise ProtocolError("connector name malformed")
    return value


def entity_id(value: Any) -> str:
    if not limits.valid_entity_id(value):
        raise ProtocolError("entity id malformed")
    return value


def account_id(value: Any) -> str:
    """Any account id the host could have handed out: shared, personal or the
    implicit ``default``."""
    if not isinstance(value, str) or not (
        limits.SHARED_ACCOUNT_RE.fullmatch(value) or limits.PERSONAL_ACCOUNT_RE.fullmatch(value)
    ):
        raise ProtocolError("account id malformed")
    return value


def _string_list(value: Any, *, max_items: int, max_length: int, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > max_items:
        raise ProtocolError(f"{what} must be a list of at most {max_items} entries")
    items = tuple(bounded_text(item, max_length, what=what) for item in value)
    if len(set(items)) != len(items):
        raise ProtocolError(f"{what} contains duplicates")
    return items


# ── Parsers ──────────────────────────────────────────────────────────────────

_HELLO_REQUIRED = frozenset({"connector", "name", "version", "domains", "capabilities", "actions"})
_HELLO_OPTIONAL = frozenset({"i18n_namespace", "account_schema"})


def parse_hello(payload: Any) -> Hello:
    data = _object(payload, "hello")
    require_keys(data, _HELLO_REQUIRED, _HELLO_OPTIONAL, what="hello")
    connector = connector_name(data["connector"])
    name = bounded_text(data["name"], limits.MAX_LABEL, what="name")
    version = data["version"]
    if not isinstance(version, str) or not limits.VERSION_RE.fullmatch(version):
        raise ProtocolError("version malformed")
    domains = _string_list(data["domains"], max_items=limits.MAX_DOMAINS, max_length=32, what="domains")
    if any(not limits.DOMAIN_RE.fullmatch(domain) for domain in domains):
        raise ProtocolError("domain malformed")
    raw_caps = _string_list(data["capabilities"], max_items=16, max_length=32, what="capabilities")
    # Unknown capabilities are dropped, never granted: a newer connector keeps
    # working on an older host with the capabilities both sides know.
    capabilities = frozenset(cap for cap in raw_caps if cap in CAPABILITIES)
    ignored = tuple(sorted(cap for cap in raw_caps if cap not in CAPABILITIES))
    actions = parse_actions(data["actions"], frozenset(domains))
    namespace = data.get("i18n_namespace")
    if namespace is not None and (not isinstance(namespace, str) or not limits.I18N_NAMESPACE_RE.fullmatch(namespace)):
        raise ProtocolError("i18n_namespace malformed")
    schema = data.get("account_schema")
    return Hello(
        connector=connector,
        name=name,
        version=version,
        domains=frozenset(domains),
        capabilities=capabilities,
        actions=actions,
        account_schema=None if schema is None else _parse_account_schema(schema),
        i18n_namespace=namespace,
        ignored_capabilities=ignored,
    )


_FIELD_REQUIRED = frozenset({"key", "label", "type", "required"})
_FIELD_OPTIONAL = frozenset({"label_key", "options", "help", "help_key"})


def _parse_account_schema(raw: Any) -> AccountSchema:
    if not isinstance(raw, dict):
        raise ProtocolError("account_schema must be an object")
    require_keys(raw, frozenset({"fields", "personal", "test"}), frozenset(), what="account_schema")
    if not isinstance(raw["personal"], bool) or not isinstance(raw["test"], bool):
        raise ProtocolError("account_schema.personal and .test must be booleans")
    fields = raw["fields"]
    if not isinstance(fields, list) or len(fields) > limits.MAX_SCHEMA_FIELDS:
        raise ProtocolError(f"account_schema.fields: at most {limits.MAX_SCHEMA_FIELDS}")
    parsed: list[SchemaField] = []
    for item in fields:
        if not isinstance(item, dict):
            raise ProtocolError("account_schema field must be an object")
        require_keys(item, _FIELD_REQUIRED, _FIELD_OPTIONAL, what="account_schema field")
        key = item["key"]
        if not isinstance(key, str) or not limits.NAME_RE.fullmatch(key):
            raise ProtocolError("account_schema field key malformed")
        if item["type"] not in FIELD_TYPES or not isinstance(item["required"], bool):
            raise ProtocolError("account_schema field type/required malformed")
        options: tuple[str, ...] = ()
        if item["type"] == "select":
            options = _string_list(
                item.get("options"),
                max_items=limits.MAX_ENUM_OPTIONS,
                max_length=limits.MAX_ENUM_OPTION_LENGTH,
                what="options",
            )
            if not options:
                raise ProtocolError("select field needs options")
        elif "options" in item:
            raise ProtocolError("options only for select fields")
        parsed.append(
            SchemaField(
                key=key,
                label=bounded_text(item["label"], limits.MAX_LABEL, what="label"),
                type=item["type"],
                required=item["required"],
                label_key=_optional_i18n_key(item.get("label_key")),
                options=options,
                help=None if item.get("help") is None else bounded_text(item["help"], limits.MAX_HELP, what="help"),
                help_key=_optional_i18n_key(item.get("help_key")),
            )
        )
    if len({f.key for f in parsed}) != len(parsed):
        raise ProtocolError("account_schema field keys must be unique")
    return AccountSchema(fields=tuple(parsed), personal=raw["personal"], test=raw["test"])


def _optional_i18n_key(value: Any) -> str | None:
    if value is None:
        return None
    text = bounded_text(value, 128, what="i18n key")
    if any(ch.isspace() for ch in text):
        raise ProtocolError("i18n key contains whitespace")
    return text


def parse_bye(payload: Any) -> str:
    data = _object(payload, "bye")
    require_keys(data, frozenset({"connector"}), frozenset(), what="bye")
    return connector_name(data["connector"])


_ACCOUNT_REQUIRED = frozenset({"id", "label", "scope", "groups", "default"})
_ACCOUNT_OPTIONAL = frozenset({"owner"})


def parse_accounts(payload: Any, *, personal_allowed: bool) -> AccountList:
    """Validate a complete account list. The list is accepted as a whole or not
    at all: duplicates, two defaults, a personal account with groups or a
    default flag, two personal accounts of one owner — all make it invalid."""
    data = _object(payload, "accounts")
    require_keys(data, frozenset({"connector", "accounts"}), frozenset(), what="accounts")
    connector = connector_name(data["connector"])
    raw = data["accounts"]
    if not isinstance(raw, list) or len(raw) > limits.MAX_ACCOUNTS:
        raise ProtocolError(f"accounts must be a list of at most {limits.MAX_ACCOUNTS}")
    accounts = tuple(_parse_account(item, personal_allowed) for item in raw)
    if len({a.id for a in accounts}) != len(accounts):
        raise ProtocolError("duplicate account id")
    if sum(1 for a in accounts if a.default) > 1:
        raise ProtocolError("more than one default account")
    owners = [a.owner for a in accounts if a.scope == "personal"]
    if len(set(owners)) != len(owners):
        raise ProtocolError("more than one personal account for one owner")
    return AccountList(connector=connector, accounts=accounts)


def _parse_account(item: Any, personal_allowed: bool) -> Account:
    if not isinstance(item, dict):
        raise ProtocolError("account must be an object")
    require_keys(item, _ACCOUNT_REQUIRED, _ACCOUNT_OPTIONAL, what="account")
    scope = item["scope"]
    ident = item["id"]
    label = bounded_text(item["label"], limits.MAX_LABEL, what="account label")
    if not isinstance(item["default"], bool):
        raise ProtocolError("account default must be a boolean")
    groups = _string_list(
        item["groups"], max_items=limits.MAX_GROUPS_PER_ACCOUNT, max_length=limits.MAX_GROUP_NAME, what="groups"
    )
    if not isinstance(ident, str) or ident in limits.RESERVED_ACCOUNT_IDS:
        raise ProtocolError("account id malformed or reserved")
    owner = item.get("owner")
    if scope == "shared":
        if not limits.SHARED_ACCOUNT_RE.fullmatch(ident):
            raise ProtocolError("shared account id malformed")
        if owner is not None:
            raise ProtocolError("shared account must not have an owner")
        return Account(ident, label, "shared", None, frozenset(groups), item["default"])
    if scope == "personal":
        if not personal_allowed:
            raise ProtocolError("personal account, but account_schema.personal is false")
        if not limits.PERSONAL_ACCOUNT_RE.fullmatch(ident):
            raise ProtocolError("personal account id malformed")
        owner = bounded_text(owner, limits.MAX_USERNAME, what="owner")
        if groups or item["default"]:
            raise ProtocolError("personal account cannot have groups or be the default")
        return Account(ident, label, "personal", owner, frozenset(), False)
    raise ProtocolError("account scope must be shared or personal")


def parse_status(payload: Any) -> Status:
    data = _object(payload, "status")
    require_keys(data, frozenset({"connector", "account", "phase"}), frozenset({"error"}), what="status")
    if data["phase"] not in PHASES:
        raise ProtocolError("unknown phase")
    error = data.get("error")
    if error is not None and not isinstance(error, str):
        raise ProtocolError("status error must be a string")
    return Status(
        connector=connector_name(data["connector"]),
        account=account_id(data["account"]),
        phase=data["phase"],
        error=clip_text(error, limits.MAX_ERROR_MESSAGE),
    )


_STATE_KEYS = frozenset({"s", "a", "lc", "lu", "registry_id"})


def parse_state_batch(payload: Any) -> StateBatch:
    data = _object(payload, "state")
    require_keys(data, frozenset({"connector", "account", "full", "changes"}), frozenset(), what="state")
    if not isinstance(data["full"], bool):
        raise ProtocolError("full must be a boolean")
    changes = data["changes"]
    if not isinstance(changes, dict) or len(changes) > limits.MAX_CHANGES_PER_MESSAGE:
        raise ProtocolError(f"changes must be an object with at most {limits.MAX_CHANGES_PER_MESSAGE} entries")
    parsed: dict[str, dict[str, Any] | None] = {}
    for key, value in changes.items():
        parsed[entity_id(key)] = None if value is None else parse_entity_state(value)
    return StateBatch(
        connector=connector_name(data["connector"]),
        account=account_id(data["account"]),
        full=data["full"],
        changes=parsed,
    )


def parse_entity_state(value: Any) -> dict[str, Any]:
    """One entity state ``{s, a, lc, lu?, registry_id?}``, copied and bounded.
    Attributes beyond the budget make the state invalid rather than silently
    truncated — a half state is worse than a missing one."""
    if not isinstance(value, dict):
        raise ProtocolError("state must be an object or null")
    require_keys(value, frozenset({"s", "a", "lc"}), _STATE_KEYS - {"s", "a", "lc"}, what="state")
    state = value["s"]
    if not isinstance(state, str) or len(state) > limits.MAX_STATE_STRING:
        raise ProtocolError("state string malformed")
    attrs = value["a"]
    if not isinstance(attrs, dict) or len(attrs) > limits.MAX_ATTRIBUTES:
        raise ProtocolError(f"attributes must be an object with at most {limits.MAX_ATTRIBUTES} keys")
    if any(not isinstance(k, str) or not 1 <= len(k) <= limits.MAX_ATTRIBUTE_KEY for k in attrs):
        raise ProtocolError("attribute key malformed")
    clean: dict[str, Any] = {
        "s": state,
        "a": copy_json(
            attrs,
            max_depth=limits.MAX_ATTRIBUTE_DEPTH + 1,
            max_nodes=limits.MAX_ATTRIBUTE_NODES,
            max_chars=limits.MAX_ATTRIBUTE_CHARS,
        ),
        "lc": _timestamp(value["lc"], "lc"),
    }
    if value.get("lu") is not None:
        clean["lu"] = _timestamp(value["lu"], "lu")
    registry = value.get("registry_id")
    if registry is not None:
        clean["registry_id"] = bounded_text(registry, 64, what="registry_id")
    return clean


def _timestamp(value: Any, what: str) -> float | int:
    if not is_number(value) or value < 0:
        raise ProtocolError(f"{what} must be epoch seconds")
    return value


def parse_reply(payload: Any, *, max_chars: int = limits.MAX_RESULT_CHARS) -> Reply:
    """A ``dash:call_result`` / ``dash:query_result`` reply. The request id was
    already matched by the bus port; the result is only shape- and
    size-checked here (each query kind checks its own shape)."""
    data = _object(payload, "reply")
    require_keys(data, frozenset({"request_id", "ok"}), frozenset({"result", "error"}), what="reply")
    if not isinstance(data["ok"], bool):
        raise ProtocolError("ok must be a boolean")
    if data["ok"]:
        result = copy_json(
            data.get("result"),
            max_depth=limits.MAX_RESULT_DEPTH,
            max_nodes=limits.MAX_RESULT_NODES,
            max_chars=max_chars,
        )
        return Reply(ok=True, result=result)
    error = data.get("error")
    code, message = "error", None
    if isinstance(error, dict):
        raw_code = error.get("code")
        if isinstance(raw_code, str) and limits.ERROR_CODE_RE.fullmatch(raw_code):
            code = raw_code
        message = clip_text(error.get("message"), limits.MAX_ERROR_MESSAGE)
    return Reply(ok=False, error_code=code, error_message=message)


_STATES_ITEM_KEYS = frozenset({"s"})


def parse_states_result(result: Any, requested: frozenset[str]) -> dict[str, dict[str, Any]]:
    """The result of a ``states`` query: ``{states: {<entity_id>: {s, lc?}}}``.

    Only ``requested`` ids are kept; anything else the connector named is
    dropped unread. A requested entry must be well-formed (``s`` a bounded
    string, ``lc`` epoch seconds, nothing else — no attributes), otherwise the
    whole reply is invalid. A requested id missing from the reply stays
    missing: the caller reads that as "unknown"."""
    if not isinstance(result, dict):
        raise ProtocolError("states result must be an object")
    require_keys(result, frozenset({"states"}), frozenset(), what="states result")
    states = result["states"]
    if not isinstance(states, dict):
        raise ProtocolError("states must be an object")
    clean: dict[str, dict[str, Any]] = {}
    for key, value in states.items():
        if key not in requested:
            continue
        if not isinstance(value, dict):
            raise ProtocolError("a state in a states result must be an object")
        require_keys(value, _STATES_ITEM_KEYS, frozenset({"lc"}), what="states entry")
        state = value["s"]
        if not isinstance(state, str) or len(state) > limits.MAX_STATE_STRING:
            raise ProtocolError("state string malformed")
        item: dict[str, Any] = {"s": state}
        if value.get("lc") is not None:
            item["lc"] = _timestamp(value["lc"], "lc")
        clean[key] = item
    return clean
