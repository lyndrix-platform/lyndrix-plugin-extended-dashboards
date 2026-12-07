"""Every bound the connector runtime enforces, in one place.

The event bus is shared by every plugin in the process, so everything that
arrives on a ``dash:*`` topic is untrusted input. These numbers keep one
misbehaving plugin from growing the host's memory or pushing oversized data
into a browser. They are generous for real dashboards and small enough that
the worst case stays harmless; ``docs/connector-contract.md`` lists them for
connector authors.
"""

from __future__ import annotations

import re

# ── Names and identifiers ────────────────────────────────────────────────────

# Both patterns are shared with the dashboard document model (H3).
CONNECTOR_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
# §2: ``domain.object_id``, lower case. The slash never occurs (it separates the
# connector prefix in browser keys).
ENTITY_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
MAX_ENTITY_ID = 255
DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")  # actions, parameters, schema field keys
SHARED_ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
# Personal ids are chosen by the connector and opaque to the host; they only
# have to be safe to echo back on the bus.
PERSONAL_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
RESERVED_ACCOUNT_IDS = frozenset({"me", "default"})
DEFAULT_ACCOUNT = "default"
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}$")
I18N_NAMESPACE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
ERROR_CODE_RE = re.compile(r"^[a-z0-9_]{1,40}$")

MAX_LABEL = 80
MAX_HELP = 300
MAX_USERNAME = 128
MAX_GROUP_NAME = 128
MAX_ERROR_MESSAGE = 200

# ── Registry ─────────────────────────────────────────────────────────────────

MAX_CONNECTORS = 64
MAX_DOMAINS = 64
MAX_ACTIONS_PER_DOMAIN = 32
MAX_ACTION_NAME = 64
MAX_PARAMS_PER_ACTION = 16
MAX_ENUM_OPTIONS = 64
MAX_ENUM_OPTION_LENGTH = 64
MAX_STRING_PARAM_LENGTH = 1024
MAX_SCHEMA_FIELDS = 32
MAX_ACCOUNTS = 500
MAX_GROUPS_PER_ACCOUNT = 64

# ── State ────────────────────────────────────────────────────────────────────

MAX_STATE_STRING = 255  # Home Assistant's own limit for a state
MAX_ATTRIBUTES = 64
MAX_ATTRIBUTE_KEY = 64
MAX_ATTRIBUTE_DEPTH = 4
MAX_ATTRIBUTE_NODES = 512  # per entity, all attribute values together
MAX_ATTRIBUTE_CHARS = 16_384  # per entity, all strings and keys together
MAX_CHANGES_PER_MESSAGE = 2000
MAX_ENTITIES_PER_ACCOUNT = 2000  # the want set, and so the store
MAX_ENTITIES_PER_SESSION = 1000  # per connector

# ── Calls and queries ────────────────────────────────────────────────────────

CALL_TIMEOUT_SECONDS = 10.0  # account already connected: the call alone
# Account not connected here (a call is demand, CONTRACTS §3): the connector
# gets CONNECT_BUDGET_SECONDS to connect, then the call's own time.
CONNECT_BUDGET_SECONDS = 15.0
CONNECT_CALL_TIMEOUT_SECONDS = CONNECT_BUDGET_SECONDS + CALL_TIMEOUT_SECONDS
# A reported ``auth_failed`` is trusted this long; afterwards the next call is
# sent again so the connector retries once (stale phases never stick).
AUTH_FAILED_HOLD_SECONDS = 60.0
MAX_RESULT_NODES = 20_000
MAX_RESULT_CHARS = 512 * 1024
MAX_RESULT_DEPTH = 8
MAX_IMAGE_BYTES = 2 * 1024 * 1024
IMAGE_CONTENT_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})  # never SVG
MAX_HISTORY_SPAN_SECONDS = 7 * 86_400
MAX_CALENDAR_SPAN_SECONDS = 62 * 86_400
# ``states`` (host-internal, CONTRACTS §3): ids per query and the reply budget —
# 50 × (id + state string + overhead) fits comfortably.
MAX_STATES_PER_QUERY = 50
MAX_STATES_RESULT_CHARS = 64 * 1024

# ── Timing ───────────────────────────────────────────────────────────────────

WANT_DEBOUNCE_SECONDS = 0.05
CONNECTION_LINGER_SECONDS = 60.0  # connector side: empty want and no call running → disconnect after this
LOG_INTERVAL_SECONDS = 60.0


def valid_entity_id(value: object) -> bool:
    return isinstance(value, str) and len(value) <= MAX_ENTITY_ID and ENTITY_RE.fullmatch(value) is not None


def valid_connector(value: object) -> bool:
    return isinstance(value, str) and CONNECTOR_RE.fullmatch(value) is not None
