"""Reading and writing document files below a trusted root — the only place
where this plugin touches the file system for sources.

Rules, enforced here and nowhere else:

* a directory is opened only after ``realpath`` put it below an allowed root
  (so a symlinked folder that leads out of the root is rejected), and then by
  file descriptor, with ``O_NOFOLLOW`` on the last component;
* every file is opened relative to that descriptor with ``O_NOFOLLOW`` — a
  symbolic link is never followed, inside the root or out of it;
* only regular files are read, at most ``MAX_FILE_BYTES`` (+1 to detect more);
* a write goes to a temporary file in the same directory (created exclusively)
  and is renamed over the target, so a reader sees the old or the new file;
* nothing here is recursive.

All functions are blocking: call them through ``asyncio.to_thread``.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from ..model.sources import DOCUMENT_NAME_RE, MAX_FILE_BYTES, MAX_FILES

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)


class PathRejected(Exception):
    """The directory is not usable; the message is safe to show an operator."""


class TooManyFiles(PathRejected):
    pass


@dataclass
class Scan:
    """What a directory holds: texts, and per-file read problems (never both for a name)."""

    files: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def _inside(real: str, root_real: str) -> bool:
    return real == root_real or real.startswith(root_real.rstrip(os.sep) + os.sep)


def resolve_below(roots: Sequence[str], directory: str, *, subdir: str = "") -> str:
    """``realpath`` of ``directory[/subdir]``, required to lie below one of ``roots``.

    Raises ``PathRejected`` otherwise. ``roots`` are resolved too, so a root that
    is itself reached through a symlink works, while a symlink *inside* the root
    pointing out of it does not.
    """
    if not roots:
        raise PathRejected("no allowed root directory is configured")
    candidate = os.path.join(directory, subdir) if subdir else directory
    try:
        real = os.path.realpath(candidate, strict=True)
    except (OSError, ValueError):
        raise PathRejected("directory does not exist or cannot be resolved") from None
    for root in roots:
        try:
            root_real = os.path.realpath(root)
        except (OSError, ValueError):
            continue
        if _inside(real, root_real):
            return real
    raise PathRejected("directory is outside the allowed roots")


def check_below_roots(roots: Sequence[str], directory: str) -> None:
    """Early check for a source being configured: the directory need not exist yet, but
    wherever it resolves to (existing parts are followed) it must lie below a root."""
    if not roots:
        raise PathRejected("no allowed root directory is configured")
    try:
        real = os.path.realpath(directory)
    except (OSError, ValueError):
        raise PathRejected("directory cannot be resolved") from None
    if not any(_inside(real, os.path.realpath(root)) for root in roots):
        raise PathRejected("directory is outside the allowed roots")


@contextlib.contextmanager
def open_dir(roots: Sequence[str], directory: str, *, subdir: str = "") -> Iterator[int]:
    """A directory file descriptor for ``directory[/subdir]`` below an allowed root."""
    real = resolve_below(roots, directory, subdir=subdir)
    try:
        fd = os.open(real, os.O_RDONLY | _DIRECTORY | _NOFOLLOW | _CLOEXEC)
    except OSError:
        raise PathRejected("directory cannot be opened") from None
    try:
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            raise PathRejected("not a directory")
        yield fd
    finally:
        os.close(fd)


def scan_documents(dirfd: int) -> Scan:
    """Read every ``*.yaml`` / ``*.yml`` directly in the directory.

    More than ``MAX_FILES`` candidates is an error for the whole scan
    (``TooManyFiles``): silently dropping some would delete their documents.
    """
    candidates: list[str] = []
    with os.scandir(dirfd) as entries:
        for entry in entries:
            if DOCUMENT_NAME_RE.fullmatch(entry.name):
                candidates.append(entry.name)
    if len(candidates) > MAX_FILES:
        raise TooManyFiles(f"the folder holds {len(candidates)} document files; at most {MAX_FILES} are read")
    scan = Scan()
    for name in sorted(candidates):
        try:
            scan.files[name] = _read_one(dirfd, name)
        except _Unreadable as exc:
            scan.errors[name] = str(exc)
    return scan


class _Unreadable(Exception):
    pass


def _read_one(dirfd: int, name: str) -> str:
    try:
        fd = os.open(name, os.O_RDONLY | _NOFOLLOW | _CLOEXEC | getattr(os, "O_NONBLOCK", 0), dir_fd=dirfd)
    except OSError as exc:
        # ELOOP: the name is a symbolic link.
        raise _Unreadable(
            "is a symbolic link; links are not followed" if exc.errno == 40 else "cannot be opened"
        ) from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise _Unreadable("is not a regular file")
        if info.st_size > MAX_FILE_BYTES:
            raise _Unreadable(f"is larger than {MAX_FILE_BYTES // 1024} KiB")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise _Unreadable("cannot be read") from None
    finally:
        os.close(fd)
    if len(raw) > MAX_FILE_BYTES:
        raise _Unreadable(f"is larger than {MAX_FILE_BYTES // 1024} KiB")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _Unreadable("is not valid UTF-8") from None


def read_document(dirfd: int, name: str) -> str:
    """One file, same rules as the scan; raises ``PathRejected`` when it is unusable."""
    if not DOCUMENT_NAME_RE.fullmatch(name):
        raise PathRejected("not a document file name")
    try:
        return _read_one(dirfd, name)
    except _Unreadable as exc:
        raise PathRejected(f"file {exc}") from None


def _check_target(dirfd: int, name: str) -> None:
    if not DOCUMENT_NAME_RE.fullmatch(name):
        raise PathRejected("not a document file name")
    try:
        info = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
    except FileNotFoundError:
        return
    except OSError:
        raise PathRejected("target cannot be examined") from None
    if not stat.S_ISREG(info.st_mode):
        raise PathRejected("target is not a regular file (links are not replaced)")


def write_document(dirfd: int, name: str, text: str) -> None:
    """Atomically replace (or create) ``name``: temp file in the same directory, then rename."""
    _check_target(dirfd, name)
    data = text.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise PathRejected(f"document is larger than {MAX_FILE_BYTES // 1024} KiB")
    temp = f".{name}.{secrets.token_hex(6)}.tmp"
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC, 0o644, dir_fd=dirfd)
    except OSError:
        raise PathRejected("directory is not writable") from None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(temp, name, src_dir_fd=dirfd, dst_dir_fd=dirfd)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temp, dir_fd=dirfd)
        raise PathRejected("document could not be written") from None


def delete_document_file(dirfd: int, name: str) -> bool:
    """Remove ``name`` (a regular file only). Returns False when it was not there."""
    _check_target(dirfd, name)
    try:
        os.unlink(name, dir_fd=dirfd)
    except FileNotFoundError:
        return False
    except OSError:
        raise PathRejected("document could not be deleted") from None
    return True


def probe_writable(dirfd: int) -> None:
    """A real write probe: create and remove a temporary file. Raises ``PathRejected``."""
    temp = f".edash-probe-{secrets.token_hex(6)}.tmp"
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC, 0o600, dir_fd=dirfd)
    except OSError:
        raise PathRejected("directory is not writable") from None
    os.close(fd)
    try:
        os.unlink(temp, dir_fd=dirfd)
    except OSError:
        raise PathRejected("probe file could not be removed") from None
