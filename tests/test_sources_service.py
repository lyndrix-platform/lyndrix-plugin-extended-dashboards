"""Sources end to end against fakes: path and db sources, secrets, leases, events."""

import asyncio
import logging
import os

import pytest

from app.logic import repository, sources
from app.logic.catalog import Catalog
from app.logic.sources import SourceError, SourcesService, author_for, split_roots
from app.model.card_schema import CardRegistry
from tests.sources_support import ACCESS, PEM, SSH_URL, TOKEN, URL, SourcesCtx, dashboard, make_git, run

REGISTRY = CardRegistry.builtin()


@pytest.fixture()
def env(db, tmp_path, monkeypatch):
    root = tmp_path / "roots" / "dash"
    root.mkdir(parents=True)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    git = make_git(tmp_path, monkeypatch, {"tech.yaml": dashboard()})
    ctx = SourcesCtx(git, {"path_roots": str(tmp_path / "roots")})
    service = SourcesService(Catalog(REGISTRY))
    service.set_context(ctx)

    class Env:
        pass

    e = Env()
    e.svc, e.ctx, e.git, e.root, e.tmp = service, ctx, git, root, tmp_path
    return e


async def started(env):
    await env.svc.start("test")
    return env.svc


def changed_events(ctx):
    return [(p, c) for t, p, c in ctx.events if t == "extended_dashboards:documents_changed"]


# ── settings ──


def test_the_roots_setting_is_parsed_strictly():
    assert split_roots("/a, /b/c/ \n /d") == ["/a", "/b/c", "/d"]
    assert split_roots("relative, /ok, /x/../y, ") == ["/ok"]
    assert split_roots(None) == []


def test_default_root_is_inside_the_storage_directory(monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", "/data/x")
    assert sources.default_root() == "/data/x/plugins/lyndrix.plugin.extended_dashboards/sources"


def test_author_for_never_invents_a_routable_address():
    assert author_for("Marie Muster") == ("Marie Muster", "marie-muster@users.invalid")
    name, email = author_for("a<b>\n@c")
    assert "<" not in name and ">" not in name and email.endswith("@users.invalid") and " " not in email
    assert author_for("") == ("user", "user@users.invalid")


# ── path sources ──


def test_a_path_source_is_read_and_ingested(env):
    (env.root / "tech.yaml").write_text(dashboard())
    (env.root / "access.yaml").write_text(ACCESS)
    (env.root / "broken.yaml").write_text("id: [x\n")

    async def scenario():
        svc = await started(env)
        await svc.create_source("local-dir", "path", {"path": str(env.root)})
        report = await svc.sync_source("local-dir")
        await svc.catalog.wait_idle()
        return svc, report

    svc, report = run(scenario())
    assert sorted(report.created) == ["access.yaml", "tech.yaml"] and list(report.rejected) == ["broken.yaml"]
    assert svc.catalog.get("tech") and svc.catalog.access_documents()
    assert [p.path for p in svc.catalog.problems()] == ["broken.yaml"]
    assert repository.get_source("local-dir")["last_error"] is None
    payload, cluster = changed_events(env.ctx)[-1]
    assert cluster is True and set(payload) == {"source", "version"} and payload["source"] == "local-dir"


def test_a_path_outside_the_allowed_roots_is_an_error_not_a_read(env):
    outside = env.tmp / "elsewhere"
    outside.mkdir()
    (outside / "x.yaml").write_text(dashboard("x"))

    async def scenario():
        svc = await started(env)
        with pytest.raises(SourceError) as early:  # refused when configured ...
            await svc.create_source("bad", "path", {"path": str(outside)})
        assert early.value.code == "invalid_source" and repository.get_source("bad") is None
        # ... and again when read: the roots can change after a source was created.
        svc.roots = [str(outside)]
        await svc.create_source("bad", "path", {"path": str(outside)})
        svc.roots = [str(env.root)]
        with pytest.raises(SourceError) as info:
            await svc.sync_source("bad")
        return info.value

    err = run(scenario())
    assert err.code == "sync_failed" and "outside the allowed roots" in str(err)
    assert repository.get_document("bad", "x.yaml") is None
    assert "outside the allowed roots" in repository.get_source("bad")["last_error"]


def test_a_symlink_inside_the_source_that_points_out_is_a_document_error(env):
    secret = env.tmp / "private.yaml"
    secret.write_text("password: hunter2\n")
    (env.root / "leak.yaml").symlink_to(secret)
    (env.root / "tech.yaml").write_text(dashboard())

    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        return await svc.sync_source("d")

    report = run(scenario())
    assert report.created == ["tech.yaml"] and "leak.yaml" in report.rejected
    assert "hunter2" not in repr(repository.list_documents(source="d"))


def test_a_vanished_file_removes_the_document_and_the_report_says_so(env, caplog):
    (env.root / "a.yaml").write_text(dashboard("a"))
    (env.root / "b.yaml").write_text(dashboard("b"))
    caplog.set_level(logging.INFO)

    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        await svc.sync_source("d")
        (env.root / "b.yaml").unlink()
        return await svc.sync_source("d")

    report = run(scenario())
    assert report.removed == ["b.yaml"] and report.as_dict()["removed"] == ["b.yaml"]
    assert "b.yaml is gone from the source" in caplog.text


def test_saving_into_a_path_source_writes_the_file_atomically_and_ingests_it(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        first = await svc.save_document("d", "tech.yaml", dashboard(), "alice")
        stale = await svc.save_document("d", "tech.yaml", dashboard(title="x"), "bob", expected_revision=0)
        second = await svc.save_document(
            "d", "tech.yaml", dashboard(title="x"), "bob", expected_revision=first.revision
        )
        return first, stale, second

    first, stale, second = run(scenario())
    assert first.ok and first.revision == 1 and stale.status == "conflict" and second.ok and second.revision == 2
    assert "title: x" in (env.root / "tech.yaml").read_text()
    assert sorted(os.listdir(env.root)) == ["tech.yaml"]  # no temp file left
    assert repository.get_document("d", "tech.yaml")["updated_by"] == "bob"
    assert repository.get_source("d")["writable"] is True


def test_an_edit_made_on_disk_since_the_last_sync_is_a_conflict_not_overwritten(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        first = await svc.save_document("d", "tech.yaml", dashboard(), "alice")
        (env.root / "tech.yaml").write_text(dashboard(title="edited elsewhere"))
        return await svc.save_document(
            "d", "tech.yaml", dashboard(title="mine"), "bob", expected_revision=first.revision
        )

    result = run(scenario())
    assert result.status == "conflict" and "edited elsewhere" in (env.root / "tech.yaml").read_text()


def test_an_invalid_document_is_never_written_or_stored(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        return await svc.save_document("d", "tech.yaml", "id: [x\n", "alice")

    result = run(scenario())
    assert result.status == "invalid" and result.issues and not list(env.root.iterdir())
    assert repository.get_document("d", "tech.yaml") is None


def test_a_document_over_the_size_cap_and_odd_paths_are_refused(env):
    async def scenario():
        svc = await started(env)
        big = await svc.save_document("local", "big.yaml", "x" * (128 * 1024 + 1), "alice")
        errors = []
        for bad in ("../x.yaml", "a/b.yaml", "x.txt", "wall.legacy.yaml"):
            with pytest.raises(SourceError) as info:
                await svc.save_document("local", bad, dashboard(), "alice")
            errors.append(info.value.code)
        return big, errors

    big, errors = run(scenario())
    assert big.status == "invalid" and big.issues[0]["code"] == "too_large"
    assert errors == ["invalid_path"] * 4


def test_deleting_from_a_path_source_removes_file_and_document(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        saved = await svc.save_document("d", "tech.yaml", dashboard(), "alice")
        with pytest.raises(SourceError):  # a revision is required
            await svc.delete_document("d", "tech.yaml", "alice")
        stale = await svc.delete_document("d", "tech.yaml", "alice", expected_revision=9)
        done = await svc.delete_document("d", "tech.yaml", "alice", expected_revision=saved.revision)
        return stale, done

    stale, done = run(scenario())
    assert stale.status == "conflict" and done.status == "deleted"
    assert not list(env.root.iterdir()) and repository.get_document("d", "tech.yaml") is None


def test_a_read_only_path_source_refuses_saves_and_reports_the_probe(env):
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root ignores permissions")
    env.root.chmod(0o500)

    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        check = await svc.check_write("d")
        saved = await svc.save_document("d", "tech.yaml", dashboard(), "alice")
        return check, saved

    try:
        check, saved = run(scenario())
    finally:
        env.root.chmod(0o700)
    assert check["writable"] is False and saved.status == "read_only"
    assert (
        repository.get_source("d")["writable"] is False and "not writable" in repository.get_source("d")["last_error"]
    )


def test_the_write_check_of_a_path_source_is_a_real_probe_and_leaves_nothing_behind(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        return await svc.check_write("d")

    assert run(scenario()) == {"writable": True}
    assert list(env.root.iterdir()) == []


# ── db sources ──


def test_db_save_history_conflict_and_restore(env):
    async def scenario():
        svc = await started(env)
        one = await svc.save_document("local", "tech.yaml", dashboard(title="one"), "alice")
        two = await svc.save_document("local", "tech.yaml", dashboard(title="two"), "bob", expected_revision=1)
        clash = await svc.save_document("local", "tech.yaml", dashboard(title="x"), "carol", expected_revision=1)
        no_rev = await svc.save_document("local", "tech.yaml", dashboard(title="y"), "carol")
        back = await svc.restore_revision("local", "tech.yaml", 1, "dave", expected_revision=two.revision)
        await svc.catalog.wait_idle()
        return svc, one, two, clash, no_rev, back

    svc, one, two, clash, no_rev, back = run(scenario())
    assert (one.revision, two.revision, back.revision) == (1, 2, 3)
    assert clash.status == "conflict" and clash.revision == 2 and no_rev.status == "conflict"
    assert "one" in repository.get_document("local", "tech.yaml")["content"]
    assert [r["revision"] for r in repository.list_revisions("local", "tech.yaml")] == [3, 2, 1]
    assert svc.catalog.get("tech").revision == 3


def test_a_duplicate_dashboard_id_is_refused_at_save(env):
    async def scenario():
        svc = await started(env)
        await svc.save_document("local", "a.yaml", dashboard("same"), "alice")
        return await svc.save_document("local", "b.yaml", dashboard("same"), "alice")

    result = run(scenario())
    assert (
        result.status == "invalid"
        and result.issues[0]["code"] == "duplicate"
        and "local/a.yaml" in result.issues[0]["message"]
    )


def test_deleting_a_db_document(env):
    async def scenario():
        svc = await started(env)
        saved = await svc.save_document("local", "a.yaml", dashboard("a"), "alice")
        return await svc.delete_document("local", "a.yaml", "alice", expected_revision=saved.revision)

    assert run(scenario()).status == "deleted" and repository.get_document("local", "a.yaml") is None


def test_validate_returns_issues_and_a_summary_and_stores_nothing(env):
    async def scenario():
        svc = await started(env)
        return (
            await svc.validate(dashboard()),
            await svc.validate("id: [x\n"),
            await svc.validate(ACCESS, "access.yaml"),
        )

    good, bad, access = run(scenario())
    assert good["ok"] and good["summary"] == {"id": "tech", "title": "Technik", "views": 1, "cards": 1}
    assert not bad["ok"] and bad["issues"][0]["line"] is not None
    assert access["ok"] and access["summary"] == {"permissions": 1, "roles": 0}
    assert repository.list_documents(source="local") == []


# ── source management and secrets ──


def test_the_builtin_source_cannot_be_deleted_retyped_or_recreated(env):
    async def scenario():
        svc = await started(env)
        codes = []
        for call in (
            svc.delete_source("local"),
            svc.update_source("local", {"path": str(env.root)}),
            svc.create_source("local", "path", {"path": str(env.root)}),
            svc.create_source("Bad Name", "db", {}),
            svc.create_source("x", "ftp", {}),
            svc.create_source("x", "git", {"url": "file:///etc"}),
        ):
            with pytest.raises(SourceError) as info:
                await call
            codes.append(info.value.code)
        return codes

    assert run(scenario()) == [
        "invalid_source",
        "invalid_source",
        "conflict",
        "invalid_source",
        "invalid_source",
        "invalid_source",
    ]
    assert repository.get_source("local")["type"] == "db"


def test_a_token_goes_to_vault_only_and_never_comes_back(env, caplog):
    caplog.set_level(logging.DEBUG)

    async def scenario():
        svc = await started(env)
        created = await svc.create_source("g", "git", {"url": URL, "auth_type": "token"}, TOKEN)
        return svc, created

    svc, created = run(scenario())
    assert env.ctx.secrets == {"edash_source_secret.g": TOKEN}
    row = repository.get_source("g")
    assert TOKEN not in repr(row) and TOKEN not in repr(created)
    public = svc.public_source(row)
    assert public["has_secret"] is True and "has_secret" not in public["config"] and TOKEN not in repr(public)
    assert TOKEN not in caplog.text and TOKEN not in repr(env.ctx.events)


def test_secret_semantics_keep_replace_delete(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("g", "git", {"url": URL, "auth_type": "token"}, TOKEN)
        await svc.update_source("g", {"url": URL, "auth_type": "token", "branch": "dev"})  # secret absent: keep
        kept = dict(env.ctx.secrets)
        await svc.update_source("g", secret="another-token-value")
        replaced = dict(env.ctx.secrets)
        await svc.update_source("g", secret=None)  # null: delete
        return kept, replaced, svc.public_source(repository.get_source("g"))

    kept, replaced, public = run(scenario())
    assert kept["edash_source_secret.g"] == TOKEN and replaced["edash_source_secret.g"] == "another-token-value"
    assert env.ctx.secrets["edash_source_secret.g"] == "" and public["has_secret"] is False
    assert public["config"]["branch"] == "dev"


def test_switching_to_no_auth_clears_the_stored_credential(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("g", "git", {"url": URL, "auth_type": "token"}, TOKEN)
        await svc.update_source("g", {"url": URL, "auth_type": "none"})

    run(scenario())
    assert env.ctx.secrets["edash_source_secret.g"] == "" and not repository.get_source("g")["config"]["has_secret"]


def test_a_secret_must_fit_its_auth_type(env):
    async def scenario():
        svc = await started(env)
        out = []
        for auth, url, secret in (
            ("token", URL, "has space"),
            ("token", URL, ""),
            ("token", URL, 5),
            ("ssh", SSH_URL, "not a key"),
            ("token", URL, "x" * 20000),
        ):
            with pytest.raises(SourceError) as info:
                await svc.create_source("g", "git", {"url": url, "auth_type": auth}, secret)
            out.append(info.value.code)
        return out, await svc.create_source("k", "git", {"url": SSH_URL, "auth_type": "ssh"}, PEM)

    codes, _ = run(scenario())
    assert codes == ["invalid_secret"] * 5 and repository.get_source("g") is None


def test_a_vault_failure_does_not_leave_a_half_created_source(env):
    env.ctx.secret_writes_fail = True

    async def scenario():
        svc = await started(env)
        with pytest.raises(SourceError) as info:
            await svc.create_source("g", "git", {"url": URL, "auth_type": "token"}, TOKEN)
        return info.value

    assert run(scenario()).code == "secret_store_failed" and repository.get_source("g") is None


def test_deleting_a_source_clears_its_credential_and_documents(env):
    async def scenario():
        svc = await started(env)
        await svc.create_source("g", "git", {"url": URL, "auth_type": "token"}, TOKEN)
        repository.upsert_document("g", "a.yaml", kind="dashboard", content=dashboard("a"), updated_by="x")
        return await svc.delete_source("g")

    assert run(scenario()) == 1 and env.ctx.secrets["edash_source_secret.g"] == ""
    assert repository.get_source("g") is None


# ── cluster ──


def test_a_peer_event_rebuilds_the_catalog_and_does_not_re_emit(env):
    async def scenario():
        svc = await started(env)
        env.ctx.events.clear()
        repository.upsert_document(
            "local", "x.yaml", kind="dashboard", content=dashboard("x"), updated_by="peer", dashboard_id="x"
        )
        version = repository.bump_version()
        svc.on_documents_changed({"source": "local", "version": version, "_origin": "core-b"})
        await svc.catalog.wait_idle()
        return svc, version

    svc, version = run(scenario())
    assert svc.catalog.get("x") is not None and svc.catalog.version == version
    assert env.ctx.events == []


def test_the_lease_starts_and_stops_the_loop(env, monkeypatch):
    monkeypatch.setattr(sources, "TICK_SECONDS", 0.01)

    async def scenario():
        svc = await started(env)
        svc.register()
        acquired, lost = env.ctx.leases["extended_dashboards:sources"]
        assert svc._loop_task is None and not svc.is_leader  # nothing runs before the lease is ours
        acquired()
        task = svc._loop_task
        await asyncio.sleep(0.05)
        running = not task.done()
        lost()
        await asyncio.sleep(0.02)
        return running, task.cancelled() or task.done(), svc.is_leader, svc._loop_task

    running, stopped, leader, task = run(scenario())
    assert running and stopped and leader is False and task is None


def test_older_cores_without_leases_start_the_loop_directly(env):
    class Old(SourcesCtx):
        on_lease = None

    env.svc.set_context(Old(env.git, env.ctx.settings))

    async def scenario():
        env.svc.register()
        started_task = env.svc._loop_task
        env.svc._on_lost()
        return started_task

    assert run(scenario()) is not None


def test_the_loop_syncs_only_sources_that_are_due(env):
    (env.root / "a.yaml").write_text(dashboard("a"))

    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        first = await svc.sync_due()
        again = await svc.sync_due()  # just synced: not due
        later = await svc.sync_due(now=10**11)
        return first, again, later

    first, again, later = run(scenario())
    assert first == ["d"] and again == [] and later == ["d"]


def test_a_failing_source_does_not_stop_the_others_and_retries_after_its_interval(env):
    (env.root / "a.yaml").write_text(dashboard("a"))

    async def scenario():
        svc = await started(env)
        svc.roots = [str(env.tmp)]
        await svc.create_source("bad", "path", {"path": str(env.tmp)})
        await svc.create_source("good", "path", {"path": str(env.root)})
        svc.roots = [str(env.root)]  # the roots changed afterwards: "bad" is now outside
        return await svc.sync_due(), await svc.sync_due()

    first, second = run(scenario())
    assert first == ["good"] and second == []  # bad is recorded in last_error, retried after the interval
    assert repository.get_document("good", "a.yaml")


def test_status_extra_lists_problems_without_issue_details(env):
    (env.root / "bad.yaml").write_text("id: [x\n")

    async def scenario():
        svc = await started(env)
        await svc.create_source("d", "path", {"path": str(env.root)})
        await svc.sync_source("d")
        await svc.catalog.wait_idle()
        return await svc.status_extra()

    extra = run(scenario())
    assert extra["catalog_version"] >= 1 and extra["wall_derivation"] == {"error": None}
    assert extra["problems"] == [
        {"source": "d", "path": "bad.yaml", "kind": "rejected", "message": extra["problems"][0]["message"]}
    ]


def test_a_path_source_must_lie_below_a_root_when_configured_even_through_dotdot_and_links(env):
    (env.tmp / "elsewhere").mkdir()
    (env.root / "link").symlink_to(env.tmp / "elsewhere", target_is_directory=True)

    async def scenario():
        svc = await started(env)
        out = []
        for path in (str(env.tmp / "elsewhere"), f"{env.root}/../../elsewhere", f"{env.root}/link", "/etc", "/"):
            with pytest.raises(SourceError) as info:
                await svc.create_source("p", "path", {"path": path})
            out.append(info.value.code)
        ok = await svc.create_source("p", "path", {"path": str(env.root / "not-yet-created")})
        return out, ok

    codes, ok = run(scenario())
    assert codes == ["invalid_source"] * 5 and ok["type"] == "path"


def test_the_number_of_sources_is_limited(env, monkeypatch):
    monkeypatch.setattr(sources, "MAX_SOURCES", 3)

    async def scenario():
        svc = await started(env)
        await svc.create_source("a", "db", {})
        await svc.create_source("b", "db", {})
        with pytest.raises(SourceError) as info:
            await svc.create_source("c", "db", {})
        return info.value.code

    assert run(scenario()) == "limit"
