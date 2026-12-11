"""Git sources through the (fake) core git component on the bus."""

import logging

import pytest

from app.logic import repository
from app.logic.catalog import Catalog
from app.logic.git_bridge import GitBridge
from app.logic.sources import GIT_FAILED_MESSAGE, SourcesService
from app.model.card_schema import CardRegistry
from app.model.sources import repo_id
from tests.sources_support import ACCESS, TOKEN, URL, SourcesCtx, dashboard, make_git, run

REGISTRY = CardRegistry.builtin()
CONFIG = {"url": URL, "branch": "prod", "subdir": "dash", "auth_type": "token"}


@pytest.fixture()
def env(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    git = make_git(
        tmp_path, monkeypatch, {"dash/tech.yaml": dashboard(), "dash/access.yaml": ACCESS, "other/x.yaml": "x: 1\n"}
    )
    ctx = SourcesCtx(git)
    service = SourcesService(Catalog(REGISTRY))
    service.set_context(ctx)

    class Env:
        pass

    e = Env()
    e.svc, e.ctx, e.git, e.tmp = service, ctx, git, tmp_path
    e.rid = repo_id("g", URL)
    return e


async def setup_source(env, config=None, secret=TOKEN):
    await env.svc.start("test")
    await env.svc.create_source("g", "git", config or CONFIG, secret)
    return env.svc


def test_sync_goes_through_git_sync_with_derived_repo_id_branch_and_credential(env):
    async def scenario():
        svc = await setup_source(env)
        report = await svc.sync_source("g")
        await svc.catalog.wait_idle()
        return svc, report

    svc, report = run(scenario())
    (payload,) = env.git.calls_to("git:sync")
    assert payload["repo_id"] == env.rid and payload["url"] == URL and payload["branch"] == "prod"
    assert payload["auth_type"] == "token" and payload["secret_value"] == TOKEN
    assert sorted(report.created) == ["access.yaml", "tech.yaml"]  # only the subdir, not other/x.yaml
    assert svc.catalog.get("tech").source_type == "git"
    assert repository.get_source("g")["last_error"] is None


def test_without_credentials_no_secret_value_is_sent(env):
    async def scenario():
        svc = await setup_source(env, {"url": URL, "branch": "main"}, secret=None)
        await svc.sync_source("g")

    run(scenario())
    (payload,) = env.git.calls_to("git:sync")
    assert "secret_value" not in payload and payload["auth_type"] == "none"


def test_a_changed_url_uses_a_fresh_checkout_directory(env):
    other = "https://git.example.invalid/team/other.git"

    async def scenario():
        svc = await setup_source(env, {"url": URL}, secret=None)
        await svc.sync_source("g")
        await svc.update_source("g", {"url": other})
        await svc.sync_source("g")

    run(scenario())
    ids = [p["repo_id"] for p in env.git.calls_to("git:sync")]
    assert ids == [repo_id("g", URL), repo_id("g", other)] and ids[0] != ids[1]


def test_subdir_symlinks_in_the_checkout_cannot_lead_out(env):
    checkout = env.git.checkout(env.rid)

    async def scenario():
        svc = await setup_source(env, {"url": URL, "subdir": "dash"}, secret=None)
        # The repository (attacker-controlled) contains symlinks pointing anywhere.
        (env.git.remote / "dash").rename(env.git.remote / "real")
        (env.git.remote / "dash").symlink_to(env.tmp, target_is_directory=True)
        with pytest.raises(Exception) as info:
            await svc.sync_source("g")
        return info.value

    error = run(scenario())
    assert "outside the allowed roots" in str(error) and checkout.exists()
    assert repository.list_documents(source="g") == []


def test_a_missing_subdir_is_a_clean_sync_error(env):
    async def scenario():
        svc = await setup_source(env, {"url": URL, "subdir": "nope"}, secret=None)
        with pytest.raises(Exception) as info:
            await svc.sync_source("g")
        return info.value

    assert "does not exist" in str(run(scenario()))


def test_sync_failure_is_recorded_and_keeps_the_stored_documents(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        env.git.sync_error = "fatal: unable to access 'https://git.example.invalid/': account jdoe denied"
        with pytest.raises(Exception) as info:
            await svc.sync_source("g")
        return info.value

    error = run(scenario())
    assert error.code == "sync_failed" and error.message == GIT_FAILED_MESSAGE
    assert "account jdoe" in error.detail and "account jdoe" not in str(error)  # raw text is a detail, not the message
    assert repository.get_document("g", "tech.yaml")["revision"] == 1
    assert repository.get_source("g")["last_error"].startswith("git: ")


def test_a_timeout_of_the_git_component_is_a_sync_error(env):
    async def scenario():
        svc = await setup_source(env)
        env.git.silent = True
        with pytest.raises(Exception) as info:
            await svc.sync_source("g")
        return info.value

    error = run(scenario())
    assert error.code == "sync_failed" and "did not answer" in error.detail


def test_a_stored_credential_is_required_for_authenticated_sources(env):
    async def scenario():
        svc = await setup_source(env, secret=None)
        with pytest.raises(Exception) as info:
            await svc.sync_source("g")
        return info.value

    assert run(scenario()).code == "no_credential" and env.git.calls == []


# ── writing ──


def test_a_save_commits_as_the_user_pushes_to_the_branch_and_ingests_the_new_revision(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        result = await svc.save_document("g", "tech.yaml", dashboard(title="Neu"), "Marie Muster", expected_revision=1)
        await svc.catalog.wait_idle()
        return svc, result

    svc, result = run(scenario())
    assert result.ok and result.revision == 2
    (push,) = env.git.calls_to("git:commit_push")
    assert push["repo_id"] == env.rid and push["branch"] == "prod"
    assert (push["author_name"], push["author_email"]) == ("Marie Muster", "marie-muster@users.invalid")
    assert "tech.yaml" in push["message"] and push["secret_value"] == TOKEN
    assert "title: Neu" in (env.git.remote / "dash" / "tech.yaml").read_text()
    assert repository.get_document("g", "tech.yaml")["updated_by"] == "Marie Muster"
    assert svc.catalog.get("tech").model.title == "Neu"


def test_a_failed_push_keeps_the_old_revision_resets_the_checkout_and_reports_the_reason(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        env.git.push_error = "remote: Permission to team/dashboards.git denied to jdoe"
        syncs_before = len(env.git.calls_to("git:sync"))
        result = await svc.save_document("g", "tech.yaml", dashboard(title="Neu"), "alice", expected_revision=1)
        return result, syncs_before

    result, syncs_before = run(scenario())
    assert not result.ok and result.status == "failed" and "previous revision stays" in result.message
    assert "jdoe" in result.admin_detail and "jdoe" not in repr(result.as_dict(admin=False))
    assert "jdoe" in repr(result.as_dict(admin=True))
    doc = repository.get_document("g", "tech.yaml")
    assert doc["revision"] == 1 and "Neu" not in doc["content"]
    assert len(env.git.calls_to("git:sync")) == syncs_before + 2  # refresh before the save, reset after the failed push
    assert "title: Neu" not in (env.git.checkout(env.rid) / "dash" / "tech.yaml").read_text()
    assert "Neu" not in (env.git.remote / "dash" / "tech.yaml").read_text()


def test_a_push_timeout_is_a_failure_too(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        original = env.git.handle

        def silent_push(topic, payload):
            if topic == "git:commit_push":
                env.git.calls.append((topic, dict(payload)))
                return None
            return original(topic, payload)

        env.git.handle = silent_push
        return await svc.save_document("g", "tech.yaml", dashboard(title="Neu"), "alice", expected_revision=1)

    result = run(scenario())
    assert result.status == "failed" and "did not answer" in result.admin_detail
    assert repository.get_document("g", "tech.yaml")["revision"] == 1


def test_write_check_true_and_false_are_stored(env):
    async def scenario():
        svc = await setup_source(env)
        yes = await svc.check_write("g")
        stored_yes = repository.get_source("g")["writable"]
        env.git.can_push = False
        no = await svc.check_write("g")
        return yes, stored_yes, no

    yes, stored_yes, no = run(scenario())
    assert yes == {"writable": True} and stored_yes is True
    assert no["writable"] is False and "denied to account jdoe" in no["detail"]
    source = repository.get_source("g")
    assert source["writable"] is False and "denied to account jdoe" in source["last_error"]
    check = env.git.calls_to("git:check_write")[0]
    assert check["repo_id"] == env.rid and check["branch"] == "prod" and check["secret_value"] == TOKEN


def test_a_read_only_git_source_refuses_saves(env):
    env.git.can_push = False

    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        return await svc.save_document("g", "tech.yaml", dashboard(title="x"), "alice", expected_revision=1)

    result = run(scenario())
    assert result.status == "read_only" and env.git.calls_to("git:commit_push") == []


def test_a_write_check_that_times_out_means_not_writable(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        env.git.silent = True
        return await svc.check_write("g")

    assert run(scenario())["writable"] is False


def test_a_remote_change_since_the_last_sync_is_a_conflict(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        (env.git.remote / "dash" / "tech.yaml").write_text(dashboard(title="someone pushed"))
        return await svc.save_document("g", "tech.yaml", dashboard(title="mine"), "alice", expected_revision=1)

    result = run(scenario())
    assert result.status == "conflict" and env.git.calls_to("git:commit_push") == []
    assert "someone pushed" in repository.get_document("g", "tech.yaml")["content"]


def test_deleting_a_document_commits_the_removal(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        return await svc.delete_document("g", "tech.yaml", "alice", expected_revision=1)

    result = run(scenario())
    assert result.status == "deleted" and not (env.git.remote / "dash" / "tech.yaml").exists()
    assert repository.get_document("g", "tech.yaml") is None
    assert "Delete tech.yaml" in env.git.calls_to("git:commit_push")[0]["message"]


def test_a_failed_delete_push_keeps_the_document(env):
    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        env.git.push_error = "rejected"
        return await svc.delete_document("g", "tech.yaml", "alice", expected_revision=1)

    result = run(scenario())
    assert result.status == "failed" and repository.get_document("g", "tech.yaml") is not None
    assert (env.git.remote / "dash" / "tech.yaml").exists()


def test_first_contact_after_creating_a_source_syncs_and_probes(env):
    async def scenario():
        svc = await setup_source(env)
        await svc._first_contact("g")
        return svc

    run(scenario())
    assert repository.get_source("g")["writable"] is True and repository.get_document("g", "tech.yaml")


def test_the_credential_never_reaches_logs_results_or_events(env, caplog):
    caplog.set_level(logging.DEBUG)

    async def scenario():
        svc = await setup_source(env)
        await svc.sync_source("g")
        await svc.check_write("g")
        env.git.push_error = f"remote said no, token {TOKEN} rejected"
        failed = await svc.save_document("g", "tech.yaml", dashboard(title="x"), "alice", expected_revision=1)
        return failed

    failed = run(scenario())
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(failed.as_dict(admin=True)) and TOKEN not in repr(env.ctx.events)
    assert TOKEN not in repr(repository.list_sources()) and TOKEN not in repr(repository.list_documents())


def test_bridge_scrubs_the_credential_from_error_texts():
    class Ctx:
        async def request(self, topic, payload, *, reply_topic, timeout):
            return {"status": "error", "error": f"auth failed for {TOKEN}"}

    reply = run(GitBridge(Ctx()).sync("r", URL, "main", "token", TOKEN))
    assert not reply.ok and TOKEN not in reply.error and "***" in reply.error


def test_committed_locally_is_not_a_successful_push():
    class Ctx:
        async def request(self, topic, payload, *, reply_topic, timeout):
            return {"status": "committed_locally"}

    reply = run(GitBridge(Ctx()).commit_push("r", "m", "main", "none", None, ("a", "a@users.invalid")))
    assert not reply.ok


# ── Several instances share the checkout ──


def test_git_work_runs_under_the_cross_instance_lock_of_the_source(env, monkeypatch):
    from contextlib import asynccontextmanager

    from app.logic import sources as sources_module

    held = []

    @asynccontextmanager
    async def fake_lock(name):
        held.append(("enter", name, len(env.git.calls_to("git:sync"))))
        yield
        held.append(("exit", name, len(env.git.calls_to("git:sync"))))

    async def scenario():
        svc = await setup_source(env)
        await svc.catalog.wait_idle()
        monkeypatch.setattr(sources_module, "cluster_lock", fake_lock)
        before = len(env.git.calls_to("git:sync"))
        await svc.sync_source("g")
        return before

    before = run(scenario())
    assert held == [("enter", "g", before), ("exit", "g", before + 1)], "the git call happens inside the lock"


def test_a_source_another_instance_is_working_on_is_busy_and_nothing_is_touched(env, monkeypatch):
    from contextlib import asynccontextmanager

    from app.logic import sources as sources_module
    from app.logic.cluster_lock import Busy
    from app.logic.sources import SourceError

    @asynccontextmanager
    async def taken(name):
        raise Busy(name)
        yield  # pragma: no cover

    async def scenario():
        svc = await setup_source(env)
        await svc.catalog.wait_idle()
        monkeypatch.setattr(sources_module, "cluster_lock", taken)
        calls = len(env.git.calls)
        with pytest.raises(SourceError) as caught:
            await svc.sync_source("g")
        with pytest.raises(SourceError) as check:
            await svc.check_write("g")
        return caught.value, check.value, len(env.git.calls) - calls

    error, check, git_calls = run(scenario())
    assert (error.code, error.status) == ("source_busy", 503)
    assert (check.code, check.status) == ("source_busy", 503)
    assert git_calls == 0, "no git request while the other instance holds the source"
