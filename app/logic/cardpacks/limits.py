"""Every bound of the card package protocol, in one place.

Like everything on a ``dash:*`` topic, an announcement is untrusted input: the
bus does not say who sent it. ``docs/card-contract.md`` lists these numbers for
package authors.
"""

from __future__ import annotations

import re

# A card package is a plugin of kind ``card`` with this id form (CONTRACTS §4): the
# browser later loads JavaScript from exactly this id, so the shape is strict.
PLUGIN_RE = re.compile(r"^lyndrix\.card\.[a-z][a-z0-9_]{0,47}$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}$")

MAX_CARDS_PER_PACK = 50
MAX_PACKS = 20
MAX_MESSAGE_BYTES = 256 * 1024  # the serialized announcement
MAX_NESTING = 24  # a schema is at most 16 deep; plus payload → cards → type → schema
MAX_NODES = 60_000
KEEP_TYPES_IN_MEMORY = 2000  # types of packages seen in this process (for "missing")

# ── Reporting ────────────────────────────────────────────────────────────────

MAX_PROBLEMS_PER_PACK = 5
MAX_REFUSED_PLUGINS = 20  # refused announcements of plugins that are not registered
MAX_PROBLEM_MESSAGE = 200
MAX_PROBLEM_TYPES = 10

# ── Timing ───────────────────────────────────────────────────────────────────

#: After ``dash:cards_bye`` (or after the host noticed the plugin is gone) the
#: types stay this long, so a plugin reload does not break dashboards.
GRACE_SECONDS = 60.0
#: A package that is still an active card plugin when its grace period ends
#: gets asked once more (``dash:cards_discover``) and this much extra time.
RECONFIRM_SECONDS = 10.0
SWEEP_SECONDS = 5.0
#: A plugin that announces from ``setup()`` is often not "active" yet in the core's
#: registry. The host asks again after these delays (one chain at a time).
ACTIVATION_RETRY_SECONDS = (1.0, 3.0, 8.0, 20.0)
LOG_INTERVAL_SECONDS = 60.0
