"""Source types and their configuration — pure validation, no I/O.

A source is a place dashboard documents come from: the database (``db``), a git
repository (``git``) or a directory of the core's file system (``path``). Whatever
an operator types into a source is checked here before it is stored or sent to
another component; the git URL in particular ends up in a ``git clone`` run by
the core, so it is restricted to plain ``https`` and ``ssh`` remotes.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlsplit

from .ids import SLUG_RE

LOCAL_SOURCE = "local"
SOURCE_TYPES = ("db", "git", "path")
AUTH_TYPES = ("none", "token", "ssh")

# What is read from a source (a folder level, not recursive).
MAX_FILES = 200
MAX_FILE_BYTES = 128 * 1024
ACCESS_FILE = "access.yaml"
# A document file name: starts with a letter or digit, ends in .yaml / .yml.
DOCUMENT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.(?:yaml|yml)$")

MIN_INTERVAL = 5
MAX_INTERVAL = 1440
DEFAULT_INTERVAL = 15
DEFAULT_BRANCH = "main"

MAX_URL = 500
MAX_SUBDIR = 200
MAX_PATH = 500

_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")
_SSH_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
_REMOTE_PATH_RE = re.compile(r"^[A-Za-z0-9._~+@/-]+$")
_SCP_RE = re.compile(
    r"^(?P<user>[A-Za-z0-9_][A-Za-z0-9_.-]{0,63})@(?P<host>[A-Za-z0-9][A-Za-z0-9.-]*):(?P<path>[^:\s]+)$"
)
_SUBDIR_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
_BRANCH_FORBIDDEN_RE = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")
_FORBIDDEN_TEXT_RE = re.compile(r"[\x00-\x20\x7f\\]")


class SourceConfigError(ValueError):
    """The configuration of a source is not acceptable. ``message`` is written for the
    operator (fixed text plus at most a name the caller sent) and is what the API shows."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def check_source_name(name: Any) -> str:
    if not isinstance(name, str) or not SLUG_RE.fullmatch(name):
        raise SourceConfigError(
            "source name must be 1–48 characters of a-z, 0-9, '-' or '_', starting with a letter or digit"
        )
    return name


def check_document_path(path: Any) -> str:
    """A document is addressed by its bare file name (sources are not recursive)."""
    if not isinstance(path, str) or not DOCUMENT_NAME_RE.fullmatch(path):
        raise SourceConfigError("document path must be a plain file name ending in .yaml or .yml")
    return path


def document_kind(path: str) -> str:
    return "access" if path == ACCESS_FILE else "dashboard"


def validate_git_url(url: Any) -> str:
    """``https://…``, ``ssh://…`` or ``git@host:path`` — nothing else.

    Refused: ``file:`` and local paths (the core would read its own disk), helper
    transports such as ``ext::`` (run a command), credentials inside the URL
    (they would end up in logs and in the clone's configuration), anything
    starting with ``-`` (parsed as an option) and any whitespace or control
    character.
    """
    if not isinstance(url, str) or not url:
        raise SourceConfigError("git url is required")
    if len(url) > MAX_URL:
        raise SourceConfigError(f"git url is longer than {MAX_URL} characters")
    if url.startswith("-"):
        raise SourceConfigError("git url must not start with '-'")
    if _FORBIDDEN_TEXT_RE.search(url):
        raise SourceConfigError("git url must not contain whitespace, control characters or backslashes")

    scp = _SCP_RE.fullmatch(url)
    if scp:  # git@host:group/project.git
        path = scp.group("path")
        if "://" in url or path.startswith("//") or not _REMOTE_PATH_RE.fullmatch(path) or ".." in path:
            raise SourceConfigError("git url: unsupported repository path")
        return url

    parts = urlsplit(url)
    if parts.scheme not in ("https", "ssh"):
        raise SourceConfigError("git url must be https://…, ssh://… or user@host:path")
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise SourceConfigError("git url must not carry a query or fragment")
    try:
        port = parts.port
    except ValueError as exc:
        raise SourceConfigError("git url has an invalid port") from exc
    if port is not None and not 1 <= port <= 65535:
        raise SourceConfigError("git url has an invalid port")
    host = parts.hostname or ""
    if not _HOST_RE.fullmatch(host):
        raise SourceConfigError("git url needs a plain host name")
    if parts.password is not None:
        raise SourceConfigError("git url must not contain a password or token; store it as the source's secret")
    if parts.scheme == "https" and parts.username is not None:
        raise SourceConfigError("git url must not contain credentials; store them as the source's secret")
    if parts.scheme == "ssh" and parts.username is not None and not _SSH_USER_RE.fullmatch(parts.username):
        raise SourceConfigError("git url has an invalid user name")
    path = parts.path
    if not path.startswith("/") or path.startswith("//") or not _REMOTE_PATH_RE.fullmatch(path) or ".." in path:
        raise SourceConfigError("git url: unsupported repository path")
    return url


def validate_branch(branch: Any) -> str:
    """Same rules as the core's git component, so a name is rejected here with a clear message."""
    if (
        not isinstance(branch, str)
        or not branch
        or len(branch) > 200
        or branch.startswith(("-", "/", "."))
        or branch.endswith(("/", ".", ".lock"))
        or ".." in branch
        or "//" in branch
        or "@{" in branch
        or branch == "@"
        or _BRANCH_FORBIDDEN_RE.search(branch)
        or any(part.startswith(".") or part.endswith(".lock") for part in branch.split("/"))
    ):
        raise SourceConfigError("branch is not a plain git branch name")
    return branch


def validate_subdir(subdir: Any) -> str:
    """A relative folder inside the repository ("" = its root). No ``..``, no absolute path."""
    if subdir is None or subdir == "":
        return ""
    if not isinstance(subdir, str) or len(subdir) > MAX_SUBDIR or subdir.startswith("/") or subdir.endswith("/"):
        raise SourceConfigError("subdir must be a relative folder like 'dashboards/prod'")
    for segment in subdir.split("/"):
        if segment in (".", "..", ".git") or not _SUBDIR_SEGMENT_RE.fullmatch(segment):
            raise SourceConfigError(
                "subdir must consist of plain folder names (no '.', '..', '.git' or special characters)"
            )
    return subdir


def validate_interval(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_INTERVAL <= value <= MAX_INTERVAL:
        raise SourceConfigError(f"interval_minutes must be a whole number from {MIN_INTERVAL} to {MAX_INTERVAL}")
    return value


def validate_path(path: Any) -> str:
    """An absolute directory. Whether it lies below an allowed root is decided at read time."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH:
        raise SourceConfigError("path is required")
    if "\x00" in path or any(ord(ch) < 32 for ch in path):
        raise SourceConfigError("path must not contain control characters")
    if not path.startswith("/"):
        raise SourceConfigError("path must be an absolute directory")
    if ".." in path.split("/"):
        raise SourceConfigError("path must not contain '..'")
    return path


_GIT_KEYS = {"url", "branch", "subdir", "interval_minutes", "auth_type", "allow_group_mapping"}
GROUP_MAPPING_KEY = "allow_group_mapping"


def _group_mapping(raw: dict[str, Any]) -> dict[str, Any]:
    """The optional ``allow_group_mapping`` flag of a git or path source: may this
    source's ``access.yaml`` hand roles to groups automatically? Stored only when
    true, so an absent key means no (and older stored configs stay unchanged)."""
    value = raw.get(GROUP_MAPPING_KEY, False)
    if not isinstance(value, bool):
        raise SourceConfigError(f"{GROUP_MAPPING_KEY} must be true or false")
    return {GROUP_MAPPING_KEY: True} if value else {}


def allows_group_mapping(source_type: Any, config: Any) -> bool:
    """``db`` sources always may; ``git`` and ``path`` only with the flag set; nothing else."""
    if source_type == "db":
        return True
    if source_type not in ("git", "path") or not isinstance(config, dict):
        return False
    return config.get(GROUP_MAPPING_KEY) is True


def normalize_config(source_type: str, raw: Any) -> dict[str, Any]:
    """The stored form of a source's configuration. Unknown keys are an error —
    including a ``secret`` or ``token`` that must never land in this table."""
    if source_type not in SOURCE_TYPES:
        raise SourceConfigError(f"source type must be one of {', '.join(SOURCE_TYPES)}")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SourceConfigError("config must be an object")
    if source_type == "db":
        if raw:
            raise SourceConfigError("a db source has no configuration")
        return {}
    if source_type == "path":
        unknown = set(raw) - {"path", GROUP_MAPPING_KEY}
        if unknown:
            raise SourceConfigError(f"unknown config key: {sorted(unknown)[0]}")
        return {"path": validate_path(raw.get("path")), **_group_mapping(raw)}
    unknown = set(raw) - _GIT_KEYS
    if unknown:
        raise SourceConfigError(f"unknown config key: {sorted(unknown)[0]}")
    auth = raw.get("auth_type", "none")
    if auth not in AUTH_TYPES:
        raise SourceConfigError(f"auth_type must be one of {', '.join(AUTH_TYPES)}")
    url = validate_git_url(raw.get("url"))
    if auth == "ssh" and not (url.startswith("ssh://") or _SCP_RE.fullmatch(url)):
        raise SourceConfigError("auth_type 'ssh' needs an ssh URL")
    if auth == "token" and not url.startswith("https://"):
        raise SourceConfigError("auth_type 'token' needs an https URL")
    return {
        "url": url,
        "branch": validate_branch(raw.get("branch", DEFAULT_BRANCH)),
        "subdir": validate_subdir(raw.get("subdir", "")),
        "interval_minutes": validate_interval(raw.get("interval_minutes", DEFAULT_INTERVAL)),
        "auth_type": auth,
        **_group_mapping(raw),
    }


def repo_id(name: str, url: str) -> str:
    """The core git component's directory name for a source.

    The URL's digest is part of it: the component keeps ``origin`` of an existing
    checkout, so a changed URL must land in a fresh directory instead of
    silently fetching from the old remote.
    """
    return f"edash-{name}-{hashlib.sha256(url.encode('utf-8')).hexdigest()[:8]}"
