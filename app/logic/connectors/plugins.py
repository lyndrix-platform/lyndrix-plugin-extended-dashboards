"""Which plugin serves the account routes of a connector.

The bus does not say which plugin sent a ``dash:hello``. The contract fixes the
id instead: the connector ``<name>`` is the plugin ``lyndrix.connector.<name>``
of kind ``connector`` (docs/connector-contract.md). The management page reaches
that plugin's own HTTP routes (``/accounts`` …) to edit accounts, so the host
names them in ``GET /connectors`` — but only after the core's module registry
confirmed an active plugin of that id and kind. A connector announced by
anything else (the built-in demo, a test double) gets no account routes.
"""

from __future__ import annotations

from collections.abc import Callable

CONNECTOR_PLUGIN_PREFIX = "lyndrix.connector."
#: The custom permission every connector declares for its account routes.
ACCOUNTS_PERMISSION = "accounts.manage"

#: connector name → id of the plugin behind it, or None.
PluginLookup = Callable[[str], "str | None"]


def core_connector_plugin(connector: str) -> str | None:
    """Id of the active plugin of kind ``connector`` that is this connector, read
    from the core's module registry (API 1.11). Fails closed: no registry, no
    such plugin, not active or another kind → None."""
    plugin = f"{CONNECTOR_PLUGIN_PREFIX}{connector}"
    try:
        from core.api import module_registry  # type: ignore[attr-defined]
    except (ImportError, AttributeError):
        return None
    try:
        manifest = module_registry.get(plugin)
        if manifest is None or not module_registry.is_active(plugin):
            return None
        return plugin if getattr(manifest, "kind", None) == "connector" else None
    except Exception:
        return None


def accounts_api(plugin: str) -> dict[str, str]:
    """Where the accounts of a connector plugin are managed, and with which permission."""
    return {
        "plugin": plugin,
        "base": f"/api/plugins/{plugin}",
        "permission": f"plugin:{plugin}:{ACCOUNTS_PERMISSION}",
    }
