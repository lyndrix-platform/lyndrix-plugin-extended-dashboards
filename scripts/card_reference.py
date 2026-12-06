"""Renders the field tables of docs/dashboard-format.md from app/cards.json.

    python3 scripts/card_reference.py          # rewrite the generated block in the doc
    python3 scripts/card_reference.py --check  # exit 1 if the doc is out of date

The doc is German, the tables hold only what the schema says (field, type,
required, limits), so nothing here is translated. A test runs ``render()`` and
fails when the doc drifts from ``cards.json``.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.model.card_schema import CardRegistry  # noqa: E402

DOC = ROOT / "docs" / "dashboard-format.md"
BEGIN = "<!-- cards:begin (generiert von scripts/card_reference.py) -->"
END = "<!-- cards:end -->"

_TYPE_LABEL = {
    "string": "Text",
    "integer": "Ganzzahl",
    "number": "Zahl",
    "boolean": "Ja/Nein",
    "array": "Liste",
    "object": "Objekt",
    "null": "leer",
}


def _resolve(schema: Mapping[str, Any], defs: Mapping[str, Any]) -> Mapping[str, Any]:
    while "$ref" in schema:
        schema = defs[schema["$ref"].rsplit("/", 1)[1]]
    return schema


def _type_label(schema: Mapping[str, Any], defs: Mapping[str, Any]) -> str:
    spec = schema.get("x-entity")
    domains = f" ({', '.join(spec['domains'])})" if isinstance(spec, dict) and "domains" in spec else ""
    if spec:
        control = spec.get("control") if isinstance(spec, dict) else None
        if control:
            domains += ", schaltbar" if control is True else f", schaltbar: {', '.join(control)}"
        return ("Liste von Entities" if schema.get("type") == "array" else "Entity") + domains
    if schema.get("type") == "array":
        items = _resolve(schema["items"], defs)
        return "Liste von Objekten" if items.get("type") == "object" else f"Liste ({_TYPE_LABEL[items['type']]})"
    return _TYPE_LABEL[schema["type"]]


def _limits(schema: Mapping[str, Any]) -> str:
    parts = []
    if "minLength" in schema or "maxLength" in schema:
        low, high = schema.get("minLength"), schema.get("maxLength")
        parts.append(f"{low}–{high} Zeichen" if low is not None and high is not None else f"höchstens {high} Zeichen")
    if "minimum" in schema or "maximum" in schema:
        parts.append(f"{schema.get('minimum', '…')}–{schema.get('maximum', '…')}")
    if "minItems" in schema:
        parts.append(f"mindestens {schema['minItems']} Eintrag" + ("" if schema["minItems"] == 1 else "e"))
    if "maxItems" in schema:
        parts.append(f"höchstens {schema['maxItems']} Einträge")
    if schema.get("x-server-only"):
        parts.append("nur der Host")
    if "enum" in schema:
        parts.append("Werte: " + ", ".join(f"`{v}`" for v in schema["enum"]))
    if "pattern" in schema:
        parts.append(f"Muster `{schema['pattern']}`")
    if "default" in schema:
        default = str(schema["default"]).lower() if isinstance(schema["default"], bool) else schema["default"]
        parts.append(f"Standard: `{default}`")
    return "; ".join(parts)


def _rows(schema: Mapping[str, Any], defs: Mapping[str, Any], prefix: str = "") -> Iterator[tuple[str, str, str, str]]:
    required = set(schema.get("required", ()))
    for name, raw in schema.get("properties", {}).items():
        sub = _resolve(raw, defs)
        yield (f"{prefix}{name}", _type_label(sub, defs), "ja" if name in required else "", _limits(sub))
        if sub.get("type") == "object":
            yield from _rows(sub, defs, f"{prefix}{name}.")
        elif sub.get("type") == "array":
            items = _resolve(sub["items"], defs)
            if items.get("type") == "object":
                yield from _rows(items, defs, f"{prefix}{name}[].")


def _table(schema: Mapping[str, Any]) -> list[str]:
    rows = list(_rows(schema, schema.get("$defs", {})))
    if not rows:
        return ["Keine eigenen Felder.", ""]
    lines = ["| Feld | Typ | Pflicht | Grenzen |", "|---|---|---|---|"]
    lines += [f"| `{name}` | {kind} | {req} | {limits} |" for name, kind, req, limits in rows]
    return [*lines, ""]


def render(registry: CardRegistry | None = None) -> str:
    registry = registry or CardRegistry.builtin()
    out = [BEGIN, "", "### Karten", ""]
    for name in sorted(registry.cards):
        card = registry.cards[name]
        out += [
            f"#### Karte `{name}`",
            "",
            f"Zusätzliche Attribute für den Browser: {', '.join(card.attributes) or 'keine'}.",
            "",
        ]
        out += _table(card.schema)
    out += ["### Features", ""]
    for name in sorted(registry.features):
        out += [f"#### Feature `{name}`", "", *_table(registry.features[name].schema)]
    out.append(END)
    return "\n".join(out)


def update(text: str, registry: CardRegistry | None = None) -> str:
    start, stop = text.index(BEGIN), text.index(END) + len(END)
    return text[:start] + render(registry) + text[stop:]


def main(argv: list[str]) -> int:
    current = DOC.read_text(encoding="utf-8")
    fresh = update(current)
    if "--check" in argv:
        return 0 if fresh == current else 1
    DOC.write_text(fresh, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
