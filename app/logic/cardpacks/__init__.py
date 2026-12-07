"""Card packages: plugins of kind ``card`` that contribute card types over the bus (CONTRACTS §4).

Public surface::

    from app.logic.cardpacks import CardPackRuntime, CardPackBook, parse_announcement
"""

from .book import CardPackBook
from .protocol import (
    BYE,
    CARDS,
    DISCOVER,
    HOST_EMITS,
    HOST_SUBSCRIBES,
    REFUSAL_CODES,
    Announcement,
    PackRefused,
    core_plugin_check,
    parse_announcement,
)
from .runtime import CardPackRuntime

__all__ = [
    "BYE",
    "CARDS",
    "DISCOVER",
    "HOST_EMITS",
    "HOST_SUBSCRIBES",
    "REFUSAL_CODES",
    "Announcement",
    "CardPackBook",
    "CardPackRuntime",
    "PackRefused",
    "core_plugin_check",
    "parse_announcement",
]
