"""The plugin's side of the core's git component (event bus only).

No ``subprocess``, no GitPython: the core's ``git:sync``, ``git:commit_push`` and
``git:check_write`` do the work and answer with ``git:status_update`` carrying
our ``request_id`` (``ctx.request`` correlates it). The checkout of a repository
is ``<GIT_STORAGE_DIR>/<repo_id>`` on the instance that ran the sync.

The credential travels in the request payload (``secret_value``) — in process
only, never with ``cluster=True``; the core's bus masks that key in its log.
Replies and error texts are scrubbed of the credential again here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from core.api import get_logger

log = get_logger("Plugin:ExtendedDashboards:Git")

STATUS_TOPIC = "git:status_update"
SYNC_TOPIC = "git:sync"
COMMIT_TOPIC = "git:commit_push"
CHECK_TOPIC = "git:check_write"

SYNC_TIMEOUT = 180.0  # a first clone of a large repository
COMMIT_TIMEOUT = 90.0
CHECK_TIMEOUT = 75.0  # the core's own probe limit is 60 s

DEFAULT_BASE = "/data/storage/git_repos"

_GIT_ENV = "GIT_STORAGE_DIR"


def git_base_dir() -> str:
    """Where the core's git component keeps checkouts (its own default and override)."""
    return os.environ.get(_GIT_ENV, DEFAULT_BASE)


@dataclass(frozen=True)
class GitReply:
    ok: bool
    status: str  # synced | pushed | committed_locally | no_changes | write_checked | error | timeout
    error: str | None = None  # scrubbed; may name accounts or hosts — admin eyes only
    can_push: bool | None = None


class GitBridge:
    def __init__(self, ctx: Any, base_dir: str | None = None) -> None:
        self._ctx = ctx
        self._base = base_dir

    def checkout_dir(self, repo_id: str) -> str:
        return os.path.join(self._base or git_base_dir(), repo_id)

    async def _ask(self, topic: str, payload: dict[str, Any], timeout: float) -> dict[str, Any] | None:
        return await self._ctx.request(topic, payload, reply_topic=STATUS_TOPIC, timeout=timeout)

    @staticmethod
    def _scrub(text: Any, secret: str | None) -> str | None:
        if not text:
            return None
        out = str(text)
        if secret:
            out = out.replace(secret, "***")
        return out[:500]

    def _credentials(self, payload: dict[str, Any], auth_type: str, secret: str | None) -> None:
        payload["auth_type"] = auth_type
        if secret and auth_type != "none":
            payload["secret_value"] = secret

    async def sync(self, repo_id: str, url: str, branch: str, auth_type: str, secret: str | None) -> GitReply:
        payload: dict[str, Any] = {"repo_id": repo_id, "url": url, "branch": branch}
        self._credentials(payload, auth_type, secret)
        reply = await self._ask(SYNC_TOPIC, payload, SYNC_TIMEOUT)
        if reply is None:
            return GitReply(False, "timeout", "the git component did not answer in time")
        if reply.get("status") == "synced":
            return GitReply(True, "synced")
        return GitReply(False, "error", self._scrub(reply.get("error"), secret) or "sync failed")

    async def commit_push(
        self,
        repo_id: str,
        message: str,
        branch: str,
        auth_type: str,
        secret: str | None,
        author: tuple[str, str],
    ) -> GitReply:
        payload: dict[str, Any] = {
            "repo_id": repo_id,
            "message": message,
            "branch": branch,
            "author_name": author[0],
            "author_email": author[1],
        }
        self._credentials(payload, auth_type, secret)
        reply = await self._ask(COMMIT_TOPIC, payload, COMMIT_TIMEOUT)
        if reply is None:
            return GitReply(False, "timeout", "the git component did not answer in time")
        status = reply.get("status")
        # "committed_locally" means nothing was pushed (no remote): not a success for us.
        if status in ("pushed", "no_changes"):
            return GitReply(True, status)
        return GitReply(False, "error", self._scrub(reply.get("error"), secret) or f"push failed ({status})")

    async def check_write(self, repo_id: str, branch: str, auth_type: str, secret: str | None) -> GitReply:
        payload: dict[str, Any] = {"repo_id": repo_id, "branch": branch}
        self._credentials(payload, auth_type, secret)
        reply = await self._ask(CHECK_TOPIC, payload, CHECK_TIMEOUT)
        if reply is None:
            return GitReply(False, "timeout", "the git component did not answer in time", can_push=False)
        can_push = reply.get("can_push") is True
        return GitReply(
            can_push, "write_checked", None if can_push else self._scrub(reply.get("error"), secret), can_push
        )
