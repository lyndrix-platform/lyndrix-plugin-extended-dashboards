"""Identifier rules shared by the dashboard and the access document."""

from __future__ import annotations

import re

# Dashboard, view and card ids.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")

# Local permission ids (`dash.technik.view`). The core's rule for permissions
# registered at runtime; a colon is reserved for the `plugin:<id>:` prefix the
# core adds.
PERMISSION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")

# Connector names in entity references and in `connectors:` / `defaults:`.
CONNECTOR_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

# Card and feature type names.
TYPE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")

# `domain.object_id`, lower case as in Home Assistant.
ENTITY_ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
