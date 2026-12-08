"""entrypoint.py for the dashboard host: declared topics, settings, setup wiring."""

from app.logic.connectors.protocol import HOST_EMITS, HOST_SUBSCRIBES
from tests import test_entrypoint as legacy
from tests.test_entrypoint import SetupCtx, _declared, _get

# The legacy suite's fixture, registered here under its own name.
loaded = legacy.entrypoint


def test_manifest_declares_the_connector_topics(loaded):
    manifest = loaded.manifest
    subscribe, emit = set(_declared(manifest, "subscribe")), set(_declared(manifest, "emit"))
    assert set(HOST_SUBSCRIBES) <= subscribe and set(HOST_EMITS) <= emit
    # The in-process demo connector speaks the other side of the contract.
    assert {"dash:discover", "dash:want", "dash:call", "dash:query"} <= subscribe
    assert {"dash:hello", "dash:accounts", "dash:state", "dash:status", "dash:bye"} <= emit
    assert {"dash:call_result", "dash:query_result"} <= emit
    assert "extended_dashboards:documents_changed" in subscribe, "existing declarations stay"
    assert manifest.min_core_version == "1.13.0", "rights per dashboard need the runtime permissions of core 1.13"


def test_the_page_exists_but_the_manifest_declares_no_sidebar_entry(loaded):
    routes = [dict(r) if isinstance(r, dict) else r.model_dump() for r in loaded.manifest.react_routes]
    assert [r["path"] for r in routes] == ["/dashboards"], "nav entries and tablet addresses point at this page"
    assert not any(r.get("sidebar_visible") for r in routes), "sidebar entries come from the host, per dashboard"


def test_new_settings_and_defaults(loaded):
    fields = {_get(f, "key"): f for f in loaded.manifest.settings_schema}
    assert _get(fields["demo_connector"], "default") == "false"
    assert {
        _get(fields[k], "default") for k in ("max_streams_per_user", "max_streams_total", "actions_per_minute")
    } == {
        "10",
        "200",
        "60",
    }


def test_setup_starts_the_host_as_a_task(loaded):
    ctx = SetupCtx(loaded.manifest)
    loaded.setup(ctx)
    assert "extended_dashboards:host" in ctx.tasks
    router, public = ctx.routers[0]
    paths = {route.path for route in router.routes}
    assert public is True and {"/dashboards", "/dashboards/{dashboard_id}/stream", "/access"} <= paths
