"""Test doubles for the sources package: a context with a bus that answers like
the core's git component, and small helpers. Everything here is synthetic."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any

from tests.conftest import FakeCtx

URL = "https://git.example.invalid/team/dashboards.git"
SSH_URL = "git@git.example.invalid:team/dashboards.git"
TOKEN = "tok-0123456789-secret"
PEM = "-----BEGIN OPENSSH PRIVATE KEY-----\nc3ludGhldGljLWtleQ==\n-----END OPENSSH PRIVATE KEY-----\n"


def dashboard(dashboard_id: str = "tech", title: str = "Technik", entity: str = "sensor.power") -> str:
    return (
        f"id: {dashboard_id}\ntitle: {title}\ndefaults: {{connector: ha}}\n"
        f"views:\n  - id: main\n    title: Main\n    cards:\n      - type: sensor\n        entity: {entity}\n"
    )


ACCESS = "permissions:\n  - {id: dash.tech.view, label: See technology}\nroles: []\n"


def run(coro):
    return asyncio.run(coro)


class FakeGit:
    """Stands in for the core's git component.

    ``remote`` holds the files of the remote repository; a checkout per
    ``repo_id`` lives under ``base``. ``calls`` records every request payload
    (credentials included, so tests can assert where they travel).
    """

    def __init__(self, base: Path, remote: Path):
        self.base, self.remote = base, remote
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.sync_error: str | None = None
        self.push_error: str | None = None
        self.can_push = True
        self.silent = False  # never answer: a timeout

    def checkout(self, repo_id: str) -> Path:
        return self.base / repo_id

    def handle(self, topic: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        self.calls.append((topic, dict(payload)))
        if self.silent:
            return None
        reply: dict[str, Any] = {"repo_id": payload["repo_id"], "request_id": payload["request_id"]}
        checkout = self.checkout(payload["repo_id"])
        if topic == "git:sync":
            if self.sync_error:
                return {**reply, "status": "error", "error": self.sync_error}
            if checkout.exists():
                shutil.rmtree(checkout)
            shutil.copytree(self.remote, checkout, symlinks=True)
            return {**reply, "status": "synced"}
        if topic == "git:commit_push":
            if self.push_error:
                return {**reply, "status": "error", "error": self.push_error}
            if _tree(checkout) == _tree(self.remote):
                return {**reply, "status": "no_changes"}
            shutil.rmtree(self.remote)
            shutil.copytree(checkout, self.remote, symlinks=True)
            return {**reply, "status": "pushed"}
        if topic == "git:check_write":
            body = {**reply, "status": "write_checked", "can_push": self.can_push}
            if not self.can_push:
                body["error"] = "Permission to team/dashboards.git denied to account jdoe"
            return body
        raise AssertionError(f"unexpected topic {topic}")

    def calls_to(self, topic: str) -> list[dict[str, Any]]:
        return [p for t, p in self.calls if t == topic]


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.parts
    }


class SourcesCtx(FakeCtx):
    """A context with the parts of the core's ``ModuleContext`` the sources use."""

    def __init__(self, git: FakeGit | None = None, settings: dict[str, Any] | None = None):
        super().__init__(settings or {})
        self.git = git
        self.secrets: dict[str, str] = {}
        self.secret_writes_fail = False
        self.leases: dict[str, tuple[Any, Any]] = {}
        self.task_names: list[str] = []

    async def aget_all_settings(self):
        return dict(self.settings)

    async def aget_secret(self, key):
        return self.secrets.get(key)

    async def aset_secret(self, key, value):
        if self.secret_writes_fail:
            return False
        self.secrets[key] = value
        return True

    async def request(self, topic, payload=None, *, reply_topic, timeout=10.0):
        assert reply_topic == "git:status_update"
        assert self.git is not None
        return self.git.handle(topic, {**(payload or {}), "request_id": "req-1"})

    def create_task(self, coro, *, name=None):
        self.task_names.append(name or "")
        if (name or "").startswith("extended_dashboards:source_"):
            coro.close()  # the first-contact job after a source change: tests call it explicitly
            return None
        return asyncio.ensure_future(coro)

    def on_lease(self, name, *, acquired=None, lost=None, ttl=None):
        self.leases[name] = (acquired, lost)


def make_git(tmp_path: Path, monkeypatch, files: dict[str, str] | None = None) -> FakeGit:
    base, remote = tmp_path / "git_repos", tmp_path / "remote"
    base.mkdir()
    remote.mkdir()
    for name, text in (files or {}).items():
        target = remote / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    monkeypatch.setenv("GIT_STORAGE_DIR", str(base))
    return FakeGit(base, remote)


def have_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0
