"""Where the accounts of a connector are managed: the plugin behind a connector name."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

from app.logic.connectors import ConnectorRuntime
from app.logic.connectors.demo import DemoConnector
from app.logic.connectors.plugins import accounts_api, core_connector_plugin
from app.testing.bus import MemoryBus

SHARED = {"id": "shared-1", "label": "House", "scope": "shared", "groups": [], "default": True}


class FakeModuleRegistry:
    def __init__(self, kinds, active):
        self.kinds, self.active = kinds, active

    def get(self, plugin):
        return SimpleNamespace(kind=self.kinds[plugin]) if plugin in self.kinds else None

    def is_active(self, plugin):
        return plugin in self.active


def test_the_plugin_is_an_active_plugin_of_kind_connector_with_the_fixed_id(monkeypatch):
    import core.api as core_api

    kinds = {"lyndrix.connector.ha": "connector", "lyndrix.connector.fake": "app", "lyndrix.connector.off": "connector"}
    active = {"lyndrix.connector.ha", "lyndrix.connector.fake"}
    monkeypatch.setattr(core_api, "module_registry", FakeModuleRegistry(kinds, active), raising=False)
    assert core_connector_plugin("ha") == "lyndrix.connector.ha"
    assert core_connector_plugin("fake") is None, "another kind under the connector id"
    assert core_connector_plugin("off") is None, "loaded but disabled"
    assert core_connector_plugin("demo") is None, "no such plugin (the built-in demo)"


def test_without_a_module_registry_no_connector_has_account_routes(monkeypatch):
    import core.api as core_api

    monkeypatch.delattr(core_api, "module_registry", raising=False)
    assert core_connector_plugin("ha") is None
    monkeypatch.setitem(sys.modules, "core.api", None)  # the import itself fails
    assert core_connector_plugin("ha") is None


def test_a_registry_that_raises_fails_closed(monkeypatch):
    import core.api as core_api

    class Broken:
        def get(self, plugin):
            raise RuntimeError("registry not ready")

    monkeypatch.setattr(core_api, "module_registry", Broken(), raising=False)
    assert core_connector_plugin("ha") is None


def test_the_account_routes_of_a_plugin():
    assert accounts_api("lyndrix.connector.ha") == {
        "plugin": "lyndrix.connector.ha",
        "base": "/api/plugins/lyndrix.connector.ha",
        "permission": "plugin:lyndrix.connector.ha:accounts.manage",
    }


def _describe(accounts, lookup):
    async def scenario():
        bus = MemoryBus()
        runtime = ConnectorRuntime(bus.context("host"), plugin_lookup=lookup)
        demo = DemoConnector(bus.context("demo"), accounts=accounts)
        runtime.start()
        demo.start()
        await bus.settle()
        return runtime.describe()

    return asyncio.run(scenario())


def test_describe_names_the_account_routes_only_for_a_connector_plugin_with_a_schema():
    plugin = "lyndrix.connector.demo"
    known = {"demo": plugin}.get
    (with_schema,) = _describe([SHARED], known)
    assert with_schema["account_schema"] is not None and with_schema["accounts_api"] == accounts_api(plugin)
    (unknown_plugin,) = _describe([SHARED], lambda name: None)
    assert unknown_plugin["account_schema"] is not None and unknown_plugin["accounts_api"] is None
    asked = []

    def spy(name):
        asked.append(name)
        return plugin

    (no_schema,) = _describe(None, spy)
    assert no_schema["account_schema"] is None and no_schema["accounts_api"] is None
    assert asked == [], "a connector without accounts is never looked up"
