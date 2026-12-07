"""access.yaml: permissions, roles and the limits that keep them small."""

from pathlib import Path

import pytest

from app.model.access_doc import (
    MAX_DESCRIPTION,
    MAX_GROUPS_PER_ROLE,
    MAX_LABEL,
    MAX_PERMISSIONS,
    MAX_ROLES,
    undeclared_permissions,
    validate_access_data,
    validate_access_text,
)
from app.model.dashboard import validate_dashboard_text

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "access.example.yaml"

GOOD = """\
permissions:
  - { id: dash.tech.view, label: Technik ansehen }
  - { id: dash.tech.control, label: Technik schalten, description: Schalten und Steuern }
roles:
  - id: technik
    label: Technik
    permissions: [dash.tech.view, dash.tech.control]
    auto_map_groups: [INT_ADMIN]
    description: Alles für Technik
"""


def errors_of(text):
    result = validate_access_text(text)
    assert not result.ok and result.model is None
    return [(e.path, e.code) for e in result.errors]


def test_a_valid_document_and_the_shipped_example():
    model = validate_access_text(GOOD).model
    assert [p.id for p in model.permissions] == ["dash.tech.view", "dash.tech.control"]
    assert model.permissions[1].description == "Schalten und Steuern"
    (role,) = model.roles
    assert (role.id, role.permissions, role.auto_map_groups) == (
        "technik",
        ("dash.tech.view", "dash.tech.control"),
        ("INT_ADMIN",),
    )
    assert model.permission_ids == {"dash.tech.view", "dash.tech.control"}
    example = validate_access_text(EXAMPLE.read_text(encoding="utf-8"))
    assert example.ok, [str(e) for e in example.errors]


def test_either_section_may_be_missing_and_an_empty_mapping_is_fine():
    assert validate_access_text("permissions: []\n").ok
    assert validate_access_text("roles: []\n").ok
    assert validate_access_text("{}\n").ok


def test_unknown_keys_and_wrong_shapes_have_positions():
    result = validate_access_text("permissions:\n  - {id: a.b, label: A, colour: red}\nroles: {x: 1}\nextra: 1\n")
    assert [(e.path, e.code, e.line) for e in result.errors] == [
        ("permissions[0].colour", "unknown_key", 2),
        ("roles", "type", 3),
        ("extra", "unknown_key", 4),
    ]
    assert errors_of("- 1\n") == [("", "type")]
    assert errors_of("") == [("", "empty")]


@pytest.mark.parametrize("bad", ["plugin:x:a", "A", ".a", "a b", "a" * 65, ""])
def test_ids_follow_the_core_rule_for_runtime_permissions(bad):
    assert errors_of(f'permissions:\n  - {{id: "{bad}", label: L}}\n')[0] == ("permissions[0].id", "pattern")
    assert errors_of(f'permissions: []\nroles:\n  - {{id: "{bad}", label: L, permissions: []}}\n')[0] == (
        "roles[0].id",
        "pattern",
    )


def test_required_fields():
    assert errors_of("permissions:\n  - {id: a}\n") == [("permissions[0]", "required")]
    assert errors_of("roles:\n  - {id: a, label: A}\n") == [("roles[0]", "required")]


def test_a_role_may_only_list_declared_permissions():
    found = errors_of(
        "permissions:\n  - {id: a.view, label: A}\nroles:\n  - {id: r, label: R, permissions: [a.view, b.view]}\n"
    )
    assert found == [("roles[0].permissions[1]", "reference")]


def test_duplicates_are_errors():
    assert errors_of("permissions:\n  - {id: a, label: A}\n  - {id: a, label: B}\n") == [
        ("permissions[1].id", "duplicate")
    ]
    roles = (
        "permissions: [{id: p, label: P}]\nroles:\n"
        "  - {id: r, label: R, permissions: [p]}\n  - {id: r, label: S, permissions: [p]}\n"
    )
    assert errors_of(roles) == [("roles[1].id", "duplicate")]


def test_limits():
    def perms(n):
        return {"permissions": [{"id": f"p{i}", "label": "L"} for i in range(n)]}

    assert validate_access_data(perms(MAX_PERMISSIONS)).ok
    assert [e.code for e in validate_access_data(perms(MAX_PERMISSIONS + 1)).errors] == ["max_items"]
    roles = {"roles": [{"id": f"r{i}", "label": "L", "permissions": []} for i in range(MAX_ROLES)]}
    assert validate_access_data(roles).ok
    roles["roles"].append({"id": "extra", "label": "L", "permissions": []})
    assert [e.code for e in validate_access_data(roles).errors] == ["max_items"]
    groups = {
        "roles": [
            {
                "id": "r",
                "label": "L",
                "permissions": [],
                "auto_map_groups": [f"G{i}" for i in range(MAX_GROUPS_PER_ROLE)],
            }
        ]
    }
    assert validate_access_data(groups).ok
    groups["roles"][0]["auto_map_groups"].append("one too many")
    assert [e.path for e in validate_access_data(groups).errors] == ["roles[0].auto_map_groups"]
    assert validate_access_data({"permissions": [{"id": "a", "label": "x" * MAX_LABEL}]}).ok
    assert [
        e.path for e in validate_access_data({"permissions": [{"id": "a", "label": "x" * (MAX_LABEL + 1)}]}).errors
    ] == ["permissions[0].label"]
    assert validate_access_data({"permissions": [{"id": "a", "label": "L", "description": "x" * MAX_DESCRIPTION}]}).ok
    assert [
        e.path
        for e in validate_access_data(
            {"permissions": [{"id": "a", "label": "L", "description": "x" * (MAX_DESCRIPTION + 1)}]}
        ).errors
    ] == ["permissions[0].description"]
    assert [e.path for e in validate_access_data({"permissions": [{"id": "a", "label": ""}]}).errors] == [
        "permissions[0].label"
    ]


def test_undeclared_permissions_are_warnings_with_positions():
    dashboard = validate_dashboard_text(
        "id: t\ntitle: T\naccess: {view: dash.t.view, control: dash.t.control}\n"
        "views:\n  - id: a\n    title: A\n    access: {view: dash.t.admin}\n"
    ).model
    access = validate_access_text(GOOD).model
    assert undeclared_permissions([dashboard], access.permission_ids | {"dash.t.view"})[0].path == "access.control"
    warnings = undeclared_permissions([dashboard], access.permission_ids)
    assert [(w.path, w.code, w.line) for w in warnings] == [
        ("access.view", "permission_undeclared", 3),
        ("access.control", "permission_undeclared", 3),
        ("views[0].access.view", "permission_undeclared", 7),
    ]
    assert "dashboard 't'" in warnings[0].message
    assert undeclared_permissions([dashboard], ["dash.t.view", "dash.t.control", "dash.t.admin"]) == []
    assert undeclared_permissions([], []) == []


@pytest.mark.parametrize(
    "text",
    [
        "permissions: 5\n",
        "roles: x\n",
        "roles:\n  - {id: r, label: R, permissions: [], auto_map_groups: 3}\n",
    ],
)
def test_wrong_types_are_errors_not_crashes(text):
    result = validate_access_text(text)
    assert result.model is None and result.errors
