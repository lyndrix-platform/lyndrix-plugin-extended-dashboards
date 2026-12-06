"""Rights per dashboard: what is registered with the core, and how."""

import importlib.util
import os
import sys
import textwrap
import types
from pathlib import Path

import pytest

from app.logic.access import (
    PROBLEM_CODES,
    AccessSource,
    Registrar,
    apply,
    build_plan,
    reserved_from_manifest,
)
from app.model.access_doc import AccessModel, PermissionDecl, RoleDecl, validate_access_text
from app.model.dashboard import validate_dashboard_text
from tests.test_entrypoint import entrypoint  # noqa: F401  (fixture)

PLUGIN = "lyndrix.plugin.extended_dashboards"


def access(text):
    result = validate_access_text(textwrap.dedent(text))
    assert result.ok, [str(e) for e in result.errors]
    return result.model


def dashboard(text):
    result = validate_dashboard_text(textwrap.dedent(text))
    assert result.ok, [str(e) for e in result.errors]
    return result.model


def codes(plan, level=None):
    return [p.code for p in plan.problems if level is None or p.level == level]


TECH = access("""
    permissions:
      - {id: dash.tech.view, label: Technik ansehen}
      - {id: dash.tech.control, label: Technik schalten, description: "Licht und Rollos"}
    roles:
      - id: tech
        label: Technik
        permissions: [dash.tech.view, dash.tech.control]
        auto_map_groups: [Technik]
    """)

DASH = dashboard("""
    id: tech
    title: Technik
    access: {view: dash.tech.view, control: dash.ops.control}
    views:
      - id: main
        title: Übersicht
      - id: admin
        title: Admin
        access: {view: dash.tech.admin}
    """)


# ── Declared and auto-declared permissions ───────────────────────────────────


def test_declared_and_auto_declared_permissions():
    plan = build_plan([AccessSource("main", "db", TECH)], [DASH])
    assert plan.permission_list() == [
        {"id": "dash.ops.control", "label": "Technik schalten", "description": plan.permissions[0].description},
        {"id": "dash.tech.admin", "label": "Technik – Admin ansehen", "description": plan.permissions[1].description},
        {"id": "dash.tech.control", "label": "Technik schalten", "description": "Licht und Rollos"},
        {"id": "dash.tech.view", "label": "Technik ansehen", "description": ""},
    ]
    auto = {p.id for p in plan.permissions if p.auto}
    assert auto == {"dash.ops.control", "dash.tech.admin"}
    assert "views.admin.access.view" in plan.permissions[1].description
    assert codes(plan) == ["permission_auto_declared", "permission_auto_declared"]
    assert codes(plan, "warning") == []
    assert plan.role_list() == [
        {
            "id": "tech",
            "label": "Technik",
            "description": "",
            "permissions": ["dash.tech.control", "dash.tech.view"],
            "auto_map_groups": ["Technik"],
        }
    ]


def test_an_author_who_only_writes_access_view_gets_an_assignable_permission():
    plan = build_plan([], [dashboard("id: x\ntitle: X\naccess: {view: dash.x.view}\nviews: [{id: m, title: M}]\n")])
    assert plan.permission_list()[0]["id"] == "dash.x.view"
    assert plan.permission_list()[0]["label"] == "X ansehen"
    assert plan.role_list() == []


def test_one_id_used_twice_is_declared_once_with_the_first_label():
    first = dashboard("id: a\ntitle: A\naccess: {view: shared.perm}\nviews: [{id: m, title: M}]\n")
    second = dashboard("id: b\ntitle: B\naccess: {control: shared.perm}\nviews: [{id: m, title: M}]\n")
    plan = build_plan([], [second, first, None])
    assert [(p.id, p.label) for p in plan.permissions] == [("shared.perm", "A ansehen")]  # dashboards sorted by id


def test_long_or_odd_titles_still_make_a_valid_label():
    m = dashboard(
        f"id: a\ntitle: \"{'T' * 80}\"\naccess: {{view: p.a}}\n"
        f"views: [{{id: m, title: \"{'V' * 80}\", access: {{control: p.b}}}}, {{id: n, title: \"x\\ty\"}}]\n"
    )
    plan = build_plan([], [m])
    labels = {p.id: p.label for p in plan.permissions}
    assert all(len(label) <= 100 and label.isprintable() for label in labels.values())
    assert labels["p.b"].endswith("… schalten") and " – " in labels["p.b"]
    tab = dashboard('id: t\ntitle: "a\\tb"\naccess: {view: p.t}\nviews: [{id: m, title: M}]\n')
    assert build_plan([], [tab]).permissions[0].label == "a b ansehen"


def test_api_lookalikes_have_no_special_meaning():
    """``api.read`` is a plain local id: ``plugin:<id>:api.read`` is not the
    plugin's read right (``…:api:read``) and the core's api fallback does not
    match it (it tests the ``:api:read`` suffix)."""
    model = access("permissions: [{id: api.read, label: Kein Leserecht}]\n")
    plan = build_plan([AccessSource("s", "db", model)], [])
    assert plan.permission_list()[0]["id"] == "api.read"
    assert f"plugin:{PLUGIN}:api.read".endswith(":api:read") is False


# ── Conflicts and reserved ids ───────────────────────────────────────────────


def test_conflicts_first_source_wins_and_nothing_is_merged():
    other = access("""
        permissions:
          - {id: dash.tech.view, label: Fremd}
          - {id: dash.git.view, label: Git}
        roles:
          - {id: tech, label: Fremde Rolle, permissions: [dash.git.view]}
          - {id: git, label: Git, permissions: [dash.tech.view, dash.git.view]}
        """)
    plan = build_plan([AccessSource("main", "db", TECH), AccessSource("repo", "git", other)], [])
    labels = {p.id: (p.label, p.source) for p in plan.permissions}
    assert labels["dash.tech.view"] == ("Technik ansehen", "main")
    roles = {r["id"]: r for r in plan.role_list()}
    assert roles["tech"]["permissions"] == ["dash.tech.control", "dash.tech.view"]  # not merged with repo's
    # repo's role may not grant the permission main owns
    assert roles["git"]["permissions"] == ["dash.git.view"]
    problems = {(p.code, p.source, p.id) for p in plan.problems}
    assert ("permission_conflict", "repo", "dash.tech.view") in problems
    assert ("role_conflict", "repo", "tech") in problems
    assert ("role_permission_dropped", "repo", "git") in problems


def test_an_unusable_first_declaration_still_claims_the_id():
    broken = AccessModel((PermissionDecl("p.x", "   "),), (RoleDecl("r", "R", ("p.x",)),))
    good = AccessModel((PermissionDecl("p.x", "Gut"),), ())
    plan = build_plan([AccessSource("a", "db", broken), AccessSource("b", "db", good)], [])
    assert plan.permissions == ()
    assert plan.role_list()[0]["permissions"] == []
    assert set(codes(plan)) == {"invalid_label", "permission_conflict", "role_permission_dropped"}
    # nor is it auto-declared for a dashboard that uses it
    used = dashboard("id: d\ntitle: D\naccess: {view: p.x}\nviews: [{id: m, title: M}]\n")
    assert build_plan([AccessSource("a", "db", broken)], [used]).permissions == ()


def test_reserved_ids_are_refused(entrypoint):  # noqa: F811
    reserved_p, reserved_r = reserved_from_manifest(entrypoint.manifest)
    assert reserved_p == {"config:manage"}
    assert reserved_r == {"admin", "tablet", "viewer"}
    model = AccessModel(
        (PermissionDecl("dash.a", "A"), PermissionDecl("config.manage", "Lookalike")),
        (RoleDecl("admin", "Admin", ("dash.a",)), RoleDecl("viewer", "V", ()), RoleDecl("ops", "Ops", ("dash.a",))),
    )
    plan = build_plan(
        [AccessSource("s", "db", model)], [], reserved_permissions={"dash.a", *reserved_p}, reserved_roles=reserved_r
    )
    assert [p.id for p in plan.permissions] == ["config.manage"]
    assert [r["id"] for r in plan.role_list()] == ["ops"]
    assert plan.role_list()[0]["permissions"] == []
    assert codes(plan).count("reserved_role") == 2
    assert "reserved_permission" in codes(plan)


def test_a_dashboard_using_a_manifest_permission_declares_nothing():
    m = dashboard("id: d\ntitle: D\naccess: {view: plain}\nviews: [{id: m, title: M}]\n")
    plan = build_plan([], [m], reserved_permissions={"plain"})
    assert plan.permissions == () and plan.problems == ()


def test_reserved_from_manifest_reads_dicts_and_objects():
    class Item:
        def __init__(self, id):
            self.id = id

    manifest = types.SimpleNamespace(custom_permissions=[Item("a"), {"id": "b"}, {"x": 1}], roles=None)
    assert reserved_from_manifest(manifest) == ({"a", "b"}, frozenset())
    assert reserved_from_manifest({"roles": [{"id": "r"}]}) == (frozenset(), {"r"})


# ── Limits ───────────────────────────────────────────────────────────────────


def test_permission_count_is_capped_deterministically():
    declared = AccessModel(tuple(PermissionDecl(f"p.{i:03d}", f"P {i}") for i in range(199)), ())
    used = [
        dashboard(f"id: d{i}\ntitle: D{i}\naccess: {{view: auto.{i}}}\nviews: [{{id: m, title: M}}]\n")
        for i in range(3)
    ]
    plan = build_plan([AccessSource("s", "db", declared)], used)
    ids = [p.id for p in plan.permissions]
    assert len(ids) == 200
    assert "auto.0" in ids and "auto.1" not in ids and "auto.2" not in ids  # declared first, then dashboards by id
    assert codes(plan).count("too_many_permissions") == 2


def test_role_count_and_group_limits():
    roles = tuple(RoleDecl(f"r{i:02d}", f"R {i}", ()) for i in range(52))
    plan = build_plan([AccessSource("s", "db", AccessModel((), roles))], [])
    assert len(plan.roles) == 50 and codes(plan).count("too_many_roles") == 2
    assert plan.roles[-1].id == "r49"

    groups = (*(f"g{i}" for i in range(12)), "g0", " padded", "", "x" * 101, "tab\there")
    plan = build_plan([AccessSource("s", "db", AccessModel((), (RoleDecl("r", "R", (), groups),)))], [])
    assert plan.roles[0].auto_map_groups == tuple(sorted(f"g{i}" for i in range(10)))
    assert codes(plan) == ["too_many_groups"]
    odd = ("ok", " padded", "", "x" * 101, "tab\there")
    plan = build_plan([AccessSource("s", "db", AccessModel((), (RoleDecl("r", "R", (), odd),)))], [])
    assert plan.roles[0].auto_map_groups == ("ok",) and codes(plan).count("invalid_group") == 4


@pytest.mark.parametrize(
    ("label", "description", "code"),
    [
        ("  ", None, "invalid_label"),
        ("x" * 101, None, "invalid_label"),
        ("line\nbreak", None, "invalid_label"),
        ("ok", "x" * 501, "invalid_description"),
        ("ok", "bell\x07", "invalid_description"),
    ],
)
def test_text_the_core_would_refuse_is_dropped(label, description, code):
    model = AccessModel((PermissionDecl("p.a", label, description),), (RoleDecl("r.a", label, (), (), description),))
    plan = build_plan([AccessSource("s", "db", model)], [])
    assert plan.permissions == () and plan.roles == ()
    assert codes(plan) == [code, code]


def test_ok_text_is_stripped_and_multiline_descriptions_pass():
    model = AccessModel((PermissionDecl("p.a", "  Label  ", " eins\nzwei\t "),), ())
    entry = build_plan([AccessSource("s", "db", model)], []).permission_list()[0]
    assert (entry["label"], entry["description"]) == ("Label", "eins\nzwei")


def test_ids_the_core_would_refuse_are_dropped():
    model = AccessModel(
        (PermissionDecl("Dash.A", "x"), PermissionDecl("a:b", "x"), PermissionDecl("ok\n", "x")),
        (RoleDecl("Bad", "x", ()),),
    )
    plan = build_plan([AccessSource("s", "db", model)], [])
    assert plan.permissions == () and plan.roles == () and codes(plan) == ["invalid_id"] * 4


def test_role_id_length_counts_the_plugin_prefix():
    model = AccessModel((), (RoleDecl("r" * 64, "R", ()),))
    assert build_plan([AccessSource("s", "db", model)], []).roles
    plan = build_plan([AccessSource("s", "db", model)], [], plugin_id="p" * 90)
    assert codes(plan) == ["role_id_too_long"]


def test_a_source_with_errors_contributes_nothing():
    plan = build_plan([AccessSource("broken", "git", None), AccessSource("s", "db", TECH)], [])
    assert codes(plan) == ["source_without_model"] and len(plan.permissions) == 2


def test_every_problem_code_is_listed():
    plan = build_plan([AccessSource("x", "git", None)], [])
    assert set(codes(plan)) <= PROBLEM_CODES


# ── Group mapping policy ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("kind", "flag", "mapped"),
    [
        ("db", False, True),
        ("db", True, True),
        ("git", False, False),
        ("git", True, True),
        ("path", False, False),
        ("path", True, True),
        ("other", True, False),
        ("DB", False, False),
    ],
)
def test_group_mapping_policy(kind, flag, mapped):
    plan = build_plan([AccessSource("s", kind, TECH, allow_group_mapping=flag)], [])
    role = plan.role_list()[0]
    assert role["auto_map_groups"] == (["Technik"] if mapped else [])
    assert role["permissions"] == ["dash.tech.control", "dash.tech.view"]  # the role itself stays
    assert ("group_mapping_not_allowed" in codes(plan)) is not mapped


def test_a_truthy_flag_is_not_true():
    source = AccessSource("s", "git", TECH, allow_group_mapping="yes")  # type: ignore[arg-type]
    assert not source.may_map_groups


# ── Determinism ──────────────────────────────────────────────────────────────


def test_unchanged_input_gives_identical_lists_and_fingerprint():
    other = access("permissions: [{id: z.view, label: Z}]\nroles: [{id: z, label: Z, permissions: [z.view]}]\n")
    second = dashboard("id: b\ntitle: B\naccess: {view: b.view}\nviews: [{id: m, title: M}]\n")
    a = build_plan([AccessSource("main", "db", TECH), AccessSource("o", "db", other)], [DASH, second])
    b = build_plan([AccessSource("main", "db", TECH), AccessSource("o", "db", other)], [DASH, second])
    assert (a.permission_list(), a.role_list(), a.fingerprint) == (b.permission_list(), b.role_list(), b.fingerprint)
    # without conflicts, the order of sources and dashboards does not matter
    c = build_plan([AccessSource("o", "db", other), AccessSource("main", "db", TECH)], [second, DASH])
    assert c.fingerprint == a.fingerprint
    # a label change does
    changed = access("permissions: [{id: z.view, label: Zett}]\nroles: [{id: z, label: Z, permissions: [z.view]}]\n")
    d = build_plan([AccessSource("main", "db", TECH), AccessSource("o", "db", changed)], [DASH, second])
    assert d.fingerprint != a.fingerprint
    assert len(a.fingerprint) == 64


# ── The lists pass the core's own validation ─────────────────────────────────


def load_core_validator():
    """``runtime_definitions.py`` of a core checkout (``LYNDRIX_CORE_SRC`` = its
    ``app`` folder), loaded with stand-ins for its two sibling imports."""
    src = os.environ.get("LYNDRIX_CORE_SRC")
    path = Path(src or "/nonexistent") / "core/components/auth/logic/runtime_definitions.py"
    if not path.is_file():
        pytest.skip("set LYNDRIX_CORE_SRC to a lyndrix-core app/ folder to cross-check with the core")
    package = "_core_runtime_definitions"
    pkg = types.ModuleType(package)
    pkg.__path__ = []
    sys.modules[package] = pkg
    for name, cls in (("permission_registry", "PermissionDef"), ("role_registry", "RoleDef")):
        module = types.ModuleType(f"{package}.{name}")
        setattr(module, cls, lambda **kw: types.SimpleNamespace(**kw))
        sys.modules[module.__name__] = module
    spec = importlib.util.spec_from_file_location(f"{package}.runtime_definitions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_plan_passes_the_core_validation():
    core = load_core_validator()
    nasty = AccessModel(
        (*(PermissionDecl(f"p.{i:03d}", f"  P {i}  ", "a\nb") for i in range(205)), PermissionDecl("p.bad", "x\x00")),
        tuple(RoleDecl(f"r{i:02d}", "R", (f"p.{i:03d}", "p.bad", "elsewhere"), ("g", " g")) for i in range(55)),
    )
    long_titles = dashboard(
        f"id: d\ntitle: \"{'T' * 80}\"\naccess: {{view: auto.view}}\n"
        f"views: [{{id: m, title: \"{'V' * 80}\", access: {{control: auto.ctl}}}}]\n"
    )
    for plan in (
        build_plan([AccessSource("s", "db", nasty)], [long_titles]),
        build_plan([AccessSource("main", "db", TECH)], [DASH]),
    ):
        assert len(core.build_permissions(PLUGIN, plan.permission_list())) == len(plan.permissions)
        assert len(core.build_roles(PLUGIN, plan.role_list())) == len(plan.roles)
        assert len(core.build_roles(PLUGIN, plan.role_list(frozenset()))) == len(plan.roles)


# ── apply ────────────────────────────────────────────────────────────────────


class FakeCore:
    """The core's runtime registries for one plugin, with the invariant that
    no registered role may list an unregistered permission checked on every
    call, and optional failures per call number."""

    def __init__(self, fail_on=()):
        self.permissions = set()
        self.roles = {}
        self.calls = []
        self.fail_on = set(fail_on)

    def _check(self):
        for role, perms in self.roles.items():
            missing = set(perms) - self.permissions
            assert not missing, f"role {role} lists unregistered {missing}"

    def register_permissions(self, entries):
        self.calls.append(("permissions", [e["id"] for e in entries]))
        if len(self.calls) in self.fail_on:
            raise ValueError("refused")
        self.permissions = {e["id"] for e in entries}
        self._check()
        return len(entries)

    def register_roles(self, entries):
        self.calls.append(("roles", {e["id"]: list(e["permissions"]) for e in entries}))
        if len(self.calls) in self.fail_on:
            raise ValueError("refused")
        self.roles = {e["id"]: list(e["permissions"]) for e in entries}
        self._check()
        return len(entries)


def plan_of(text):
    return build_plan([AccessSource("s", "db", access(text))], [])


PLAN_A = plan_of("""
    permissions: [{id: a, label: A}, {id: b, label: B}]
    roles: [{id: r, label: R, permissions: [a, b]}, {id: gone, label: G, permissions: [b]}]
    """)
PLAN_B = plan_of("""
    permissions: [{id: b, label: B}, {id: c, label: C}]
    roles: [{id: r, label: R, permissions: [b, c]}, {id: new, label: N, permissions: [c]}]
    """)


def test_apply_registers_in_three_steps_without_a_dangling_reference():
    core = FakeCore()
    assert apply(core, PLAN_A).status == "registered"
    assert core.calls == [
        ("roles", {"gone": [], "r": []}),
        ("permissions", ["a", "b"]),
        ("roles", {"gone": ["b"], "r": ["a", "b"]}),
    ]
    core.calls.clear()
    result = apply(core, PLAN_B, previous=PLAN_A)
    assert (result.status, result.permissions, result.roles, result.error) == ("registered", 2, 2, None)
    assert core.calls == [
        ("roles", {"new": [], "r": ["b"]}),  # only what stays registered
        ("permissions", ["b", "c"]),
        ("roles", {"new": ["c"], "r": ["b", "c"]}),
    ]
    assert core.roles == {"new": ["c"], "r": ["b", "c"]}


def test_apply_on_a_core_without_the_api():
    class Old:
        def emit(self, *a, **k):
            raise AssertionError("nothing may be called")

    assert apply(Old(), PLAN_A).status == "unsupported"
    half = FakeCore()
    half.register_roles = None
    assert apply(half, PLAN_A).status == "unsupported"
    assert half.calls == []


def test_a_failure_never_grants_more_than_the_new_plan():
    # step 1 fails: roles are cleared
    core = FakeCore()
    apply(core, PLAN_A)
    core.fail_on = {4}
    result = apply(core, PLAN_B, previous=PLAN_A)
    assert result.status == "failed" and "interim" in result.error and "cleared" in result.error
    assert core.roles == {}

    # step 2 fails: the interim roles stay (a subset of the new roles), old permissions stay registered
    core = FakeCore()
    apply(core, PLAN_A)
    core.fail_on = {5}
    result = apply(core, PLAN_B, previous=PLAN_A)
    assert result.status == "failed" and result.error.startswith("permissions")
    assert core.roles == {"new": [], "r": ["b"]} and core.permissions == {"a", "b"}

    # step 3 fails: same interim roles, new permissions
    core = FakeCore()
    apply(core, PLAN_A)
    core.fail_on = {6}
    result = apply(core, PLAN_B, previous=PLAN_A)
    assert (result.status, result.permissions) == ("failed", 2)
    assert core.roles == {"new": [], "r": ["b"]} and core.permissions == {"b", "c"}


def test_apply_reports_when_even_clearing_fails():
    class Hopeless(FakeCore):
        def register_roles(self, entries):
            raise RuntimeError("core broken")

    result = apply(Hopeless(), PLAN_A)
    assert result.status == "failed" and "clearing the roles failed too" in result.error


def test_registrar_skips_unchanged_and_starts_over_on_a_new_ctx():
    registrar = Registrar()
    core = FakeCore()
    assert registrar.apply(core, PLAN_A).status == "registered"
    assert registrar.fingerprint == PLAN_A.fingerprint
    calls = len(core.calls)
    assert registrar.apply(core, plan_of(PLAN_TEXT_A)).status == "unchanged"
    assert len(core.calls) == calls
    assert registrar.apply(core, PLAN_A, force=True).status == "registered"

    fresh = FakeCore()  # e.g. after a reload: the core holds nothing for the new ctx
    assert registrar.apply(fresh, PLAN_B).status == "registered"
    assert fresh.calls[0] == ("roles", {"new": [], "r": []})


def test_registrar_assumes_nothing_after_a_failure():
    registrar = Registrar()
    core = FakeCore()
    registrar.apply(core, PLAN_A)
    core.fail_on = {6}
    assert registrar.apply(core, PLAN_B).status == "failed"
    assert registrar.fingerprint is None
    core.fail_on = set()
    assert registrar.apply(core, PLAN_B).status == "registered"  # not "unchanged"
    assert core.calls[-3] == ("roles", {"new": [], "r": []})  # previous unknown → empty interim
    registrar.forget()
    assert registrar.fingerprint is None
    assert registrar.apply(FakeCore(), PLAN_A).status == "registered"
    assert Registrar().apply(object(), PLAN_A).status == "unsupported"


PLAN_TEXT_A = """
permissions: [{id: a, label: A}, {id: b, label: B}]
roles: [{id: r, label: R, permissions: [a, b]}, {id: gone, label: G, permissions: [b]}]
"""
