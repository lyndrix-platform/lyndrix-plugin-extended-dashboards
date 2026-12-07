"""The dashboard host: wiring of catalog, rights and connector runtime (H2b).

``DashboardHost`` (``host.py``) is the composition; ``attributes`` is the one
attribute filter, ``scopes`` turns grants into runtime input, ``openings`` is the window
check before the away sequence, ``streams`` holds
the open streams, ``ratelimit`` the per-user token bucket. The HTTP side is
``app/api/dashboards.py``.
"""

from .attributes import BASE_ATTRIBUTES, filter_history, filter_state, filter_states
from .host import CARD_DATA_TTL, DashboardHost, HostSettings, dashboard_url, nav_entries, parse_settings
from .openings import Opening, check_openings, openings_to_check, openings_uses
from .scopes import ScopeTooLarge, away_plan, connector_uses, view_entities
from .streams import LiveStream, StreamLimit

__all__ = [
    "BASE_ATTRIBUTES",
    "CARD_DATA_TTL",
    "DashboardHost",
    "HostSettings",
    "LiveStream",
    "Opening",
    "ScopeTooLarge",
    "StreamLimit",
    "away_plan",
    "check_openings",
    "connector_uses",
    "dashboard_url",
    "filter_history",
    "filter_state",
    "filter_states",
    "nav_entries",
    "openings_to_check",
    "openings_uses",
    "parse_settings",
    "view_entities",
]
