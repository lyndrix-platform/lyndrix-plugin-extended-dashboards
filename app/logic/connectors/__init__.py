"""Connector runtime: the host side of the ``dash:*`` bus contract.

Not wired into the service yet (H2b). Public surface::

    from app.logic.connectors import ConnectorRuntime, ConnectorUse, ConnectorError, user_groups
"""

from .calls import ConnectorError
from .runtime import ConnectorRuntime, user_groups
from .sessions import AccessScope, ConnectorUse, ControlRule, Session, SessionSink, browser_key, split_ref

__all__ = [
    "AccessScope",
    "ConnectorError",
    "ConnectorRuntime",
    "ConnectorUse",
    "ControlRule",
    "Session",
    "SessionSink",
    "browser_key",
    "split_ref",
    "user_groups",
]
