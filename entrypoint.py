"""lyndrix-plugin-extended-dashboards — Plugin entrypoint.

A dashboard for wall-mounted tablets: one screen that shows the house as Home
Assistant sees it (rooms, lights, shutters, timers, tasks) and switches it
through a positive list. Tablets talk only to this plugin; the plugin holds
the single Home Assistant connection and the access token.

Architecture
------------
  examples/dashboard.example.yaml — a complete synthetic configuration
  app/model/catalog.py     — allowed services and forwarded attributes
  app/model/config.py      — dashboard YAML → validated model → client view
  app/model/models.py      — sources, documents, meta, tablets, timers, notices
  app/logic/ha_client.py   — Home Assistant WebSocket (subscribe_entities)
  app/logic/state.py       — entity cache + field-level diff
  app/logic/stream.py      — fan-out with 150 ms batching
  app/logic/actions.py     — the positive list for service calls
  app/logic/service.py     — singleton; opens the link only while tablets are on
  app/logic/sources.py     — sources (db/git/path): sync, save, credentials, lease loop
  app/logic/catalog.py     — in-memory view of all validated documents
  app/logic/access/        — rights per dashboard; runtime permissions and roles
  app/logic/connectors/    — the host side of the dash:* connector contract
  app/logic/host/          — wiring: runtime, registration, nav entries, streams
  app/api/router.py        — REST + SSE (both UIs would use only this)
  app/api/dashboards.py    — the dashboard host's routes (/dashboards/…)
  app/ui/react/            — React UI (bundle → app/ui/static/ui_bundle.js; the management UI is a second
                            file, ui_manage.js, which the bundle loads on demand)

Events emitted (all ``cluster=True``)
-------------------------------------
  extended_dashboards:config_changed  — {etag, tablet?} after the configuration or
                                        a tablet's layout changed
  extended_dashboards:timers_changed  — {reason, id?} after a timer was started or
                                        cancelled
  extended_dashboards:notices_changed — after a notice chip was put or removed
  extended_dashboards:documents_changed — {source, version} after stored dashboard
                                        documents changed (new revision, removal, a
                                        source's write capability); every instance
                                        rebuilds its catalog from the database

Events used from the core (in process only, never relayed)
----------------------------------------------------------
  git:sync / git:commit_push / git:check_write → git:status_update — git sources

Connector contract (in process only, see docs/connector-contract.md)
--------------------------------------------------------------------
  dash:discover/want/call/query → connectors; dash:hello/accounts/bye/status/
  state/call_result/query_result ← connectors. The connector side of these
  topics is declared too, for the built-in demo connector (setting
  ``demo_connector``), which runs in this process and uses the bus only.

Card packages (in process only, see docs/card-contract.md)
----------------------------------------------------------
  dash:cards_discover → card packages (plugins of kind ``card``); dash:cards and
  dash:cards_bye ← card packages. The host takes an announcement only from an active
  plugin of kind ``card`` and vets every schema like its own app/cards.json.

Cluster
-------
``placement="any"``: every instance serves the tablets the load balancer sends
it and holds its own Home Assistant connection while it has tablets. All
shared state (configuration, documents, tablets, timers) is in the database;
bootstrap DDL runs under the core bootstrap lock. The periodic source sync runs
on the instance that holds the lease ``extended_dashboards:sources``.
"""

import asyncio
import time

from core.api import ModuleManifest, PluginHealthStatus, db_instance

from .app.api import build_plugin_router
from .app.logic import repository
from .app.logic.access import reserved_from_manifest
from .app.logic.cardpacks import HOST_EMITS as CARDS_EMITS
from .app.logic.cardpacks import HOST_SUBSCRIBES as CARDS_SUBSCRIBES
from .app.logic.connectors.protocol import (
    ACCOUNTS,
    BYE,
    CALL,
    CALL_RESULT,
    DISCOVER,
    HELLO,
    HOST_EMITS,
    HOST_SUBSCRIBES,
    QUERY,
    QUERY_RESULT,
    STATE,
    STATUS,
    WANT,
)
from .app.logic.host import DashboardHost
from .app.logic.service import CONFIG_CHANGED_TOPIC, NOTICES_CHANGED_TOPIC, TIMERS_CHANGED_TOPIC
from .app.logic.service import dashboards_service as svc
from .app.logic.sources import CHANGED_TOPIC as DOCUMENTS_CHANGED_TOPIC
from .app.logic.sources import sources_service

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"

# The built-in demo connector speaks the connector side of the contract.
DEMO_SUBSCRIBES = (DISCOVER, WANT, CALL, QUERY)
DEMO_EMITS = (HELLO, ACCOUNTS, STATUS, STATE, BYE, CALL_RESULT, QUERY_RESULT)

# ── Manifest ──────────────────────────────────────────────────────────────────

manifest = ModuleManifest(
    # id and version stay string literals: the core's installer reads both
    # statically from this file (identity check, recorded version).
    id="lyndrix.plugin.extended_dashboards",
    name="Extended Dashboards",
    version="0.3.0",
    description=(
        "Dashboards from YAML with per-dashboard permissions, data from connector plugins and cards from "
        "card plugins. The wall dashboard for tablets (Home Assistant rooms, lights, shutters, timers) "
        "is its first dashboard."
    ),
    author="Lyndrix",
    icon="dashboard",
    type="PLUGIN",
    # Optional manifest fields since core 1.13; ignored by older cores.
    kind="app",
    tags=["dashboard", "home-assistant"],
    min_core_version="1.13.0",
    # Needs the Home Assistant URL, a token and a dashboard configuration first.
    auto_enable_on_install=False,
    repo_url="https://github.com/lyndrix-platform/lyndrix-plugin-extended-dashboards",
    placement="any",
    ui_route="/dashboards",
    react_ui=True,
    i18n_namespace="extended_dashboards",
    # The page exists, but the plugin has no sidebar entry of its own: the host publishes one entry per
    # dashboard at runtime (app/logic/host, ``nav_entries``), and one for the overview only while no
    # dashboard has an entry. A fixed entry next to them showed the same page twice.
    react_routes=[
        {"path": "/dashboards", "label": "Dashboards", "icon": "dashboard", "sidebar_visible": False},
    ],
    settings_schema=[
        {
            "key": "ha_url",
            "label": "Home Assistant URL",
            "kind": "str",
            "category": "Home Assistant",
            "description": "Base URL of Home Assistant as the core reaches it, e.g. https://homeassistant.example:8123",
        },
        {
            "key": "ha_token",
            "label": "Long-lived access token",
            "kind": "secret",
            "category": "Home Assistant",
            "description": "Token of a dedicated Home Assistant user for this plugin. Stored in Vault.",
        },
        {
            "key": "ha_verify_tls",
            "label": "Verify the TLS certificate",
            "kind": "bool",
            "default": "true",
            "category": "Home Assistant",
            "description": "Turn off only for a self-signed certificate on a trusted network.",
        },
        {
            "key": "demo_mode",
            "label": "Demo mode",
            "kind": "bool",
            "default": "false",
            "category": "Home Assistant",
            "description": (
                "Invent states for every configured entity instead of connecting to Home Assistant. "
                "For previews; nothing is switched."
            ),
        },
        {
            "key": "jarvis_url",
            "label": "Jarvis address",
            "kind": "str",
            "category": "Jarvis",
            "description": (
                "WebSocket address of the voice satellite. One template for all tablets, {client} becomes the "
                "tablet id (wss://voice.example/jarvis/{client}), or per tablet: tablet-a=wss://…, tablet-b=wss://…. "
                "Empty: the Jarvis card stays offline."
            ),
        },
        {
            "key": "jarvis_tokens",
            "label": "Jarvis tokens",
            "kind": "secret",
            "category": "Jarvis",
            "description": "One token per tablet: tablet-a=token, tablet-b=token. Stored in Vault.",
        },
        {
            "key": "vikunja_url",
            "label": "Vikunja address",
            "kind": "str",
            "category": "Admin",
            "description": "Base URL of Vikunja for the Jarvis pipeline in the admin area, e.g. https://vikunja.example",
        },
        {
            "key": "vikunja_token",
            "label": "Vikunja token",
            "kind": "secret",
            "category": "Admin",
            "description": "API token with read access to the Jarvis projects. Stored in Vault.",
        },
        {
            "key": "path_roots",
            "label": "Allowed directories for path sources",
            "kind": "str",
            "category": "Sources",
            "description": (
                "Absolute directories, separated by commas. A path source must lie below one of them "
                "(links that leave them are refused). Empty: only the plugin's own folder below the "
                "core's storage directory. With several core instances the directories must be on shared storage."
            ),
        },
        {
            "key": "path_interval_minutes",
            "label": "Re-read interval for path sources (minutes)",
            "kind": "int",
            "default": "5",
            "category": "Sources",
            "description": (
                "How often the instance holding the sync lease re-reads path sources (1-1440). "
                "Git sources have their own interval."
            ),
        },
        {
            "key": "demo_connector",
            "label": "Demo connector",
            "kind": "bool",
            "default": "false",
            "category": "Connectors",
            "description": (
                "Start the built-in connector 'demo', which invents states for every entity a dashboard asks it for "
                "(reference 'demo/light.kitchen'). For previews and tests; it switches nothing real."
            ),
        },
        {
            "key": "max_streams_per_user",
            "label": "Live streams per user",
            "kind": "int",
            "default": "10",
            "category": "Limits",
            "description": "Open dashboard streams one account may hold on one core instance (1-100).",
        },
        {
            "key": "max_streams_total",
            "label": "Live streams per instance",
            "kind": "int",
            "default": "200",
            "category": "Limits",
            "description": "Open dashboard streams one core instance accepts in total (1-5000).",
        },
        {
            "key": "actions_per_minute",
            "label": "Actions per minute and user",
            "kind": "int",
            "default": "60",
            "category": "Limits",
            "description": (
                "How many dashboard actions (and, separately, queries) one account may send per minute on one "
                "instance; short bursts of up to 10 are fine (1-6000)."
            ),
        },
        {
            "key": "notify_token",
            "label": "Notification token",
            "kind": "secret",
            "category": "Notifications",
            "description": (
                "Token for POST /notify: automations and services send chips to the wall tablets with "
                "'Authorization: Bearer <token>'. Empty: the webhook is off. Stored in Vault."
            ),
        },
    ],
    permissions={
        "subscribe": [
            "db:connected",
            "vault:ready_for_data",
            "plugin:settings_changed",
            DOCUMENTS_CHANGED_TOPIC,
            "git:status_update",
            CONFIG_CHANGED_TOPIC,
            TIMERS_CHANGED_TOPIC,
            NOTICES_CHANGED_TOPIC,
            *HOST_SUBSCRIBES,
            *CARDS_SUBSCRIBES,
            *DEMO_SUBSCRIBES,
        ],
        "emit": [
            CONFIG_CHANGED_TOPIC,
            TIMERS_CHANGED_TOPIC,
            NOTICES_CHANGED_TOPIC,
            DOCUMENTS_CHANGED_TOPIC,
            "git:sync",
            "git:commit_push",
            "git:check_write",
            *HOST_EMITS,
            *CARDS_EMITS,
            *DEMO_EMITS,
        ],
    },
    custom_permissions=[
        {
            "id": "config:manage",
            "label": "Manage the dashboards",
            "description": "Change the dashboard configuration and the tablet registry.",
            "icon": "tune",
        },
    ],
    roles=[
        {
            "id": "admin",
            "label": "Dashboards Administrator",
            "permissions": [
                f"plugin:{PLUGIN_ID}:api:read",
                f"plugin:{PLUGIN_ID}:api:write",
                f"plugin:{PLUGIN_ID}:config:manage",
            ],
            "auto_map_groups": ["INT_ADMIN"],
            "description": "Configure the dashboard and the tablets; switch everything.",
        },
        {
            "id": "tablet",
            "label": "Wall Tablet",
            "permissions": [f"plugin:{PLUGIN_ID}:api:read", f"plugin:{PLUGIN_ID}:api:write"],
            "auto_map_groups": [],
            "description": "What a wall tablet's own account needs: see the dashboard, switch, set timers.",
        },
        {
            "id": "viewer",
            "label": "Dashboards Viewer",
            "permissions": [f"plugin:{PLUGIN_ID}:api:read"],
            "auto_map_groups": [],
            "description": "See the dashboard without switching anything.",
        },
    ],
)


# One per process: connector runtime, rights registration, nav entries, live streams.
host = DashboardHost(sources_service.catalog, manifest=manifest)
# The editor's validation decides "declared" like the registration does, so it needs the same reserved ids.
sources_service.reserved_permissions = reserved_from_manifest(manifest)[0]


# ── Health ────────────────────────────────────────────────────────────────────


async def health(ctx) -> PluginHealthStatus:
    start = time.perf_counter()
    if not db_instance.is_connected:
        return PluginHealthStatus(status="error", details={"reason": "db_unavailable"})
    if not svc.is_ready:
        return PluginHealthStatus(status="error", details={"reason": "tables_not_initialized"})
    try:
        counts = await asyncio.to_thread(repository.counts)
    except Exception as exc:
        return PluginHealthStatus(
            status="error",
            details={"reason": "db_query_failed", "error": str(exc)},
            latency_ms=round((time.perf_counter() - start) * 1000, 1),
        )
    view = svc.status_view()
    details = {
        "configured": view["configured"],
        "ha": view["ha"]["phase"],
        "streams": view["streams"],
        **counts,
    }
    # An instance without tablets holds no connection — "idle" is healthy. Nothing
    # set up yet is "ok" with a note (CONTRACTS §5): degraded means a service that
    # is set up is failing, otherwise the shell shows red forever.
    status = "ok"
    if view["config_errors"]:
        status, details["reason"] = "degraded", "stored_configuration_invalid"
    elif not view["configured"]:
        details["reason"], details["note"] = "no_configuration", "not_configured"
    elif not svc.settings.usable:
        details["reason"], details["note"] = "home_assistant_not_configured", "not_configured"
    elif view["ha"]["phase"] == "auth_failed":
        status, details["reason"] = "degraded", "home_assistant_token_rejected"
    elif view["streams"] and view["ha"]["phase"] == "reconnecting":
        status, details["reason"] = "degraded", "home_assistant_unreachable"
    host_status, host_details = host.health()
    details["dashboards"] = host_details
    if host_status != "ok" and status == "ok":
        status, details["reason"] = "degraded", "connector_account_failing"
    return PluginHealthStatus(status=status, details=details, latency_ms=round((time.perf_counter() - start) * 1000, 1))


# ── Setup ─────────────────────────────────────────────────────────────────────


def setup(ctx):
    ctx.log.info("Extended Dashboards: setup started")
    svc.set_context(ctx)
    host.set_context(ctx)
    # public=True: the SSE routes authenticate by ticket; every other route
    # carries its own require_permission (see app/api/router.py).
    ctx.register_routes(build_plugin_router(svc, host), public=True)
    # Connector runtime, registration of rights and nav entries; never blocks setup.
    ctx.create_task(host.start(), name="extended_dashboards:host")

    # Both events fire before plugin activation on a running system, so start
    # now when possible and keep listening for reconnects / unseals.
    sources_service.set_context(ctx)
    sources_service.register()  # the sync lease; never work in setup itself

    async def _init(reason):
        await svc.init_db(reason)
        if svc.is_ready:
            await host.load_card_memory()  # before the first catalog build: package types are "missing", not "unknown"
            await sources_service.start(reason)

    if db_instance.is_connected:
        ctx.create_task(_init("DB already connected"), name="extended_dashboards:db_init")
    ctx.create_task(svc.apply_settings(), name="extended_dashboards:settings")

    @ctx.subscribe("db:connected")
    async def _on_db_connected(payload):
        await _init("db:connected")

    @ctx.subscribe("vault:ready_for_data")
    async def _on_vault_ready(payload):
        await svc.apply_settings()
        await sources_service.apply_settings()
        await host.apply_settings()

    @ctx.subscribe(DOCUMENTS_CHANGED_TOPIC)
    async def _on_documents_changed(payload):
        # Own change or a peer's: rebuild the catalog from the database. Never re-emit.
        sources_service.on_documents_changed(payload)

    @ctx.subscribe("plugin:settings_changed")
    async def _on_settings_changed(payload):
        # Bridged topic: every instance re-reads the values from Vault.
        if isinstance(payload, dict) and payload.get("plugin_id") == PLUGIN_ID:
            await svc.apply_settings()
            await sources_service.apply_settings()
            await host.apply_settings()

    @ctx.subscribe(CONFIG_CHANGED_TOPIC)
    async def _on_config_changed(payload):
        # Without _origin it is our own announcement — already applied here.
        if isinstance(payload, dict) and payload.get("_origin") and svc.is_ready:
            try:
                await svc.reload_config()
            except Exception as exc:
                ctx.log.error(f"Extended Dashboards: reloading the configuration from a peer failed — {exc}")
                return
        svc.announce_config()

    @ctx.subscribe(TIMERS_CHANGED_TOPIC)
    async def _on_timers_changed(payload):
        await svc.broadcast_timers()

    @ctx.subscribe(NOTICES_CHANGED_TOPIC)
    async def _on_notices_changed(payload):
        await svc.broadcast_notices()

    ctx.log.info("Extended Dashboards: setup complete")


async def teardown(ctx):
    await host.stop()
    await sources_service.shutdown()
    await svc.shutdown()
