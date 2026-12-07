"""docs/dashboard-format.md must not drift from the code it describes."""

import ast
import importlib.util
import re
from pathlib import Path

from app.model.card_schema import COMMON_PROPERTIES, CardRegistry
from app.model.issues import ISSUE_CODES

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs" / "dashboard-format.md").read_text(encoding="utf-8")


def load_reference_script():
    spec = importlib.util.spec_from_file_location("card_reference", ROOT / "scripts" / "card_reference.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def table_names(section: str) -> set[str]:
    return set(re.findall(r"^\| `([a-z-]+)` \|", section, flags=re.MULTILINE))


def test_generated_field_tables_match_cards_json():
    script = load_reference_script()
    assert script.update(DOC) == DOC, "run: python3 scripts/card_reference.py"


def test_every_card_and_feature_is_documented_exactly_once_in_the_overview():
    registry = CardRegistry.builtin()
    cards = DOC.split("## Eingebaute Karten", 1)[1].split("<!-- cards:begin", 1)[0]
    assert table_names(cards) == set(registry.cards)
    features = DOC.split("### Features", 1)[1].split("## Eingebaute Karten", 1)[0]
    assert table_names(features) == set(registry.features)
    for name in registry.cards:
        assert f"#### Karte `{name}`" in DOC
    for name in registry.features:
        assert f"#### Feature `{name}`" in DOC


def test_common_card_keys_are_documented():
    common = DOC.split("**gemeinsamen Schlüssel**", 1)[1].split("**Karten-IDs.**", 1)[0]
    assert table_names(common) == set(COMMON_PROPERTIES)


def test_error_codes_in_the_docs_are_the_codes_in_use():
    listed = set(re.findall(r"`([a-z_]+)`", DOC.split("Codes: ", 1)[1].split("###", 1)[0]))
    # the two warnings are documented next to what they are about (access.yaml, card packages)
    assert listed | {"permission_undeclared", "card_pack_missing"} == ISSUE_CODES
    assert "`permission_undeclared`" in DOC and "`card_pack_missing`" in DOC


def test_every_code_the_validators_pass_is_a_known_code():
    used = set()
    for path in (ROOT / "app" / "model").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            # name → position of the ``code`` argument
            position = {"add": 2, "err": 2, "Issue": 2, "_error": 3, "_marked": 1}.get(name)
            if position is not None and len(node.args) > position:
                code = node.args[position]
                if isinstance(code, ast.Constant) and isinstance(code.value, str):
                    used.add(code.value)
    assert used and used <= ISSUE_CODES, used - ISSUE_CODES
    assert ISSUE_CODES - used <= {"too_many_errors"}  # produced by the collector itself, not by a call site


def test_documented_limits_match_the_code():
    from app.model.access_doc import MAX_DESCRIPTION, MAX_GROUPS_PER_ROLE, MAX_LABEL, MAX_PERMISSIONS, MAX_ROLES
    from app.model.dashboard import MAX_CARDS, MAX_CARDS_PER_REGION, MAX_VIEWS
    from app.model.yaml_source import DEFAULT_MAX_BYTES, MAX_DEPTH, MAX_NODES, MAX_STRING

    assert f"{MAX_PERMISSIONS} Rechte, {MAX_ROLES} Rollen, {MAX_GROUPS_PER_ROLE} `auto_map_groups`" in DOC
    assert f"1–{MAX_LABEL} Zeichen, `description` höchstens {MAX_DESCRIPTION}" in DOC
    assert f"höchstens {MAX_VIEWS}" in DOC and f"{MAX_CARDS_PER_REGION} Karten je Bereich und {MAX_CARDS} je" in DOC
    assert f"{DEFAULT_MAX_BYTES // 1024} KiB" in DOC and f"{MAX_DEPTH} Ebenen" in DOC
    assert f"{MAX_NODES:,}".replace(",", " ") in DOC and f"{MAX_STRING:,}".replace(",", " ") in DOC


def test_the_example_in_the_docs_is_a_valid_dashboard():
    from app.model.dashboard import validate_dashboard_text

    block = DOC.split("```yaml\n", 1)[1].split("```", 1)[0]
    result = validate_dashboard_text(block)
    assert result.ok, [str(e) for e in result.errors]
    access = DOC.split("## Rechte: `access.yaml`", 1)[1].split("```yaml\n", 1)[1].split("```", 1)[0]
    from app.model.access_doc import validate_access_text

    assert validate_access_text(access).ok
