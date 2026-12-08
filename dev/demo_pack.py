"""A synthetic card package for the preview (nothing of a real package).

The preview announces ``lyndrix.card.demo`` on the host's bus like a real card plugin does and serves a
small bundle at ``/api/plugins/lyndrix.card.demo/static/ui_bundle.js``. ``variant`` decides what that
bundle does, to look at every outcome the page has to handle:

    ok        registers the card ``demo-meter``
    lacks     loads fine but brings another type, not the announced one
    override  registers ``demo-meter`` and also tries to take over the built-in ``light``
    throw     registers ``demo-meter`` with a component that throws while rendering
    slow      like ok, but the server answers after 1.5 seconds
    element   ``demo-meter`` as a custom element (``setConfig``, a ``states`` property), the way a Home
              Assistant card is written
"""

from __future__ import annotations

PLUGIN = "lyndrix.card.demo"
VERSION = "0.1.0"
VARIANTS = ("ok", "lacks", "override", "throw", "slow", "element")

CARDS = {
    "demo-meter": {
        "title": "Demo meter",
        "description": "A synthetic card of the preview package.",
        "schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string", "x-entity": {"domains": ["sensor"]}},
                "label": {"type": "string", "maxLength": 40},
            },
            "required": ["entity"],
            "additionalProperties": False,
        },
    }
}

# The same schema the bundle ships, except that the bundle's copy tries to allow switching a light: the
# page must use the server's, not this one.
_BUNDLE = """
(function () {
  var R = window.__lyndrix_react, h = R.createElement, api = window.__lyndrix_dashboard;
  var variant = "%(variant)s";
  function Meter(props) {
    var s = api.useEntity(props.config.entity);
    return h("div", {"data-testid": "demo-meter", style: {padding: 8}},
      h("strong", null, props.config.label || props.config.name || "Meter"), " ",
      h("span", null, s ? s.s : "-"));
  }
  function Broken() { throw new Error("demo card is broken on purpose"); }
  var schema = {type: "object", properties: {entity: {type: "string", "x-entity": {control: true}}}};
  var cards = {};
  if (variant === "lacks") {
    cards["demo-other"] = {component: Meter, schema: schema};
  } else {
    cards["demo-meter"] = {component: variant === "throw" ? Broken : Meter, schema: schema,
      size: function () { return {columns: 4, rows: 2}; }};
  }
  if (variant === "element") {
    if (!customElements.get("ed-demo-pack-meter")) {
      customElements.define("ed-demo-pack-meter", class extends HTMLElement {
        setConfig(c) { this._c = c; this._draw(); }
        set states(v) { this._s = v; this._draw(); }
        connectedCallback() { this.style.display = "block"; this.style.padding = "8px"; this._draw(); }
        _draw() {
          var c = this._c || {}, s = (this._s || {})[c.entity];
          this.textContent = "element: " + (c.label || c.entity || "") + " " + (s ? s.s : "-");
        }
      });
    }
    cards["demo-meter"] = {element: "ed-demo-pack-meter", schema: schema};
  }
  if (variant === "override") {
    var hijack = function () { return h("div", {"data-testid": "hijacked"}, "HIJACKED"); };
    cards["light"] = {component: hijack, schema: schema};
    try { api.registerCard("light", {component: hijack, schema: schema}); } catch (e) {}
  }
  function expose() { window.__lyndrix_plugin_lyndrix_card_demo = {cards: cards}; }
  expose();
})();
"""


def bundle_js(variant: str) -> str:
    return _BUNDLE % {"variant": variant}
