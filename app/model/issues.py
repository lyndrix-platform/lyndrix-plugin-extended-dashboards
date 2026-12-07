"""Validation results as data.

A document with mistakes is not exceptional: users write them all day. Every
validator in this package therefore collects ``Issue`` objects and returns a
``ValidationResult`` instead of raising. An issue carries the path inside the
document, the position in the source text (when there is one) and a stable
``code`` a UI can switch on.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

Path = tuple[str | int, ...]

# Every ``Issue.code`` this package produces; docs/dashboard-format.md lists the same set.
ISSUE_CODES = frozenset(
    {
        "yaml_syntax",
        "unsupported",
        "duplicate_key",
        "too_large",
        "empty",
        "type",
        "required",
        "unknown_key",
        "unknown_type",
        "unknown_feature",
        "enum",
        "const",
        "range",
        "length",
        "pattern",
        "min_items",
        "max_items",
        "one_of",
        "entity",
        "duplicate",
        "reference",
        "forbidden",
        "too_many_errors",
        "permission_undeclared",
        "card_pack_missing",
    }
)

LEVELS = ("error", "warning")


def leveled(issues: Iterable[Mapping[str, Any]] | None, level: str = "error") -> list[dict[str, Any]]:
    """Issue dicts as the API emits them: every one carries ``level``. Stored
    issues written before levels existed have none and count as ``error``; a
    level already present is kept."""
    return [{**issue, "level": issue.get("level") or level} for issue in issues or ()]


# One broken document must not produce a megabyte of messages.
MAX_ISSUES = 100

_PLAIN_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")

T = TypeVar("T")


def format_path(path: Sequence[str | int]) -> str:
    """``("views", 0, "cards", 3, "light")`` → ``views[0].cards[3].light``."""
    out = ""
    for part in path:
        if isinstance(part, int):
            out += f"[{part}]"
        elif _PLAIN_KEY.match(part):
            out += f".{part}" if out else part
        else:
            out += "[" + _quote(part) + "]"
    return out


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass(frozen=True)
class Issue:
    path: str
    message: str
    code: str
    # 1-based; ``None`` when the document did not come from text.
    line: int | None = None
    column: int | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "message": self.message,
            "code": self.code,
        }

    def __str__(self) -> str:
        where = f"line {self.line}, column {self.column}: " if self.line is not None else ""
        return f"{self.path or '<document>'}: {where}{self.message}"


class Positions:
    """Where every node of a parsed document starts in the text."""

    def __init__(self) -> None:
        self._values: dict[Path, tuple[int, int]] = {}
        self._keys: dict[Path, tuple[int, int]] = {}

    def set_value(self, path: Path, line: int, column: int) -> None:
        self._values[path] = (line, column)

    def set_key(self, path: Path, line: int, column: int) -> None:
        self._keys[path] = (line, column)

    def find(self, path: Path, *, key: bool = False) -> tuple[int | None, int | None]:
        """Position of ``path``; falls back to the nearest ancestor that has one
        (a missing key is reported where its mapping starts)."""
        probe = path
        while True:
            if key and probe in self._keys:
                return self._keys[probe]
            if probe in self._values:
                return self._values[probe]
            if not probe:
                return (None, None)
            probe = probe[:-1]


class Issues:
    """Collector with a cap. ``add`` returns quietly once the cap is reached."""

    def __init__(self, positions: Positions | None = None, limit: int = MAX_ISSUES) -> None:
        self.positions = positions or Positions()
        self.limit = limit
        self._items: list[Issue] = []
        self._truncated = False

    def add(self, path: Path, message: str, code: str, *, key: bool = False) -> None:
        if len(self._items) >= self.limit:
            self._truncated = True
            return
        line, column = self.positions.find(path, key=key)
        self._items.append(Issue(format_path(path), message, code, line, column))

    def scratch(self) -> Issues:
        """A separate collector on the same positions, for trial validation."""
        return Issues(self.positions, self.limit)

    def extend(self, other: Issues) -> None:
        for item in other._items:
            if len(self._items) >= self.limit:
                self._truncated = True
                return
            self._items.append(item)

    @property
    def full(self) -> bool:
        """True once the cap is reached; callers stop looking for more. Asking
        counts as "more might exist", which the result then says."""
        if len(self._items) >= self.limit:
            self._truncated = True
        return self._truncated

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        return bool(self._items)

    def result(self) -> list[Issue]:
        items = list(self._items)
        if self._truncated:
            items.append(Issue("", f"stopped after {self.limit} problems; there may be more", "too_many_errors"))
        return items


@dataclass(frozen=True)
class ValidationResult(Generic[T]):
    """``ok`` ⇔ no errors; then ``model`` is set. Warnings never fail a document."""

    errors: list[Issue] = field(default_factory=list)
    model: T | None = None
    warnings: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.model is not None
