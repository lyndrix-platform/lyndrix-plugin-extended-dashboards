"""Small, strict helpers for untrusted bus payloads.

``copy_json`` is the only way a value from the bus enters the host's own
structures: it returns a fresh deep copy made of plain JSON types, within a
budget, or raises. A fresh copy matters because the core hands the *same*
payload object to every subscriber — another plugin could mutate it after we
looked at it.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from typing import Any


class ProtocolError(ValueError):
    """An inbound message does not have the contracted shape."""


class _Budget:
    __slots__ = ("chars", "nodes")

    def __init__(self, nodes: int, chars: int) -> None:
        self.nodes = nodes
        self.chars = chars

    def spend(self, nodes: int = 1, chars: int = 0) -> None:
        self.nodes -= nodes
        self.chars -= chars
        if self.nodes < 0 or self.chars < 0:
            raise ProtocolError("value too large")


def copy_json(value: Any, *, max_depth: int, max_nodes: int, max_chars: int) -> Any:
    """Deep-copy ``value`` if it is plain JSON (dict with str keys, list, str,
    finite number, bool, None) within the given depth, node and character
    budget. Anything else raises ``ProtocolError``."""
    return _copy(value, max_depth, _Budget(max_nodes, max_chars))


def _copy(value: Any, depth: int, budget: _Budget) -> Any:
    budget.spend()
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ProtocolError("non-finite number")
        return value
    if isinstance(value, str):
        budget.spend(0, len(value))
        return value
    if depth <= 0:
        raise ProtocolError("value nested too deeply")
    if isinstance(value, list):
        return [_copy(item, depth - 1, budget) for item in value]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProtocolError("object key is not a string")
            budget.spend(0, len(key))
            result[key] = _copy(item, depth - 1, budget)
        return result
    raise ProtocolError(f"unsupported value type {type(value).__name__}")


def is_number(value: Any) -> bool:
    """A finite int or float — never a bool."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def has_control_chars(text: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def bounded_text(value: Any, max_length: int, *, what: str, allow_empty: bool = False) -> str:
    """A short single-line string, or ``ProtocolError``."""
    if not isinstance(value, str):
        raise ProtocolError(f"{what} must be a string")
    if not allow_empty and not value:
        raise ProtocolError(f"{what} must not be empty")
    if len(value) > max_length:
        raise ProtocolError(f"{what} longer than {max_length} characters")
    if has_control_chars(value):
        raise ProtocolError(f"{what} contains control characters")
    return value


def clip_text(value: Any, max_length: int) -> str | None:
    """Lenient variant for free text we only display (status errors): control
    characters become spaces, long text is cut. Non-strings become ``None``."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(" " if ord(ch) < 0x20 or ord(ch) == 0x7F else ch for ch in value[: max_length * 2])
    return cleaned[:max_length].strip() or None


def require_keys(payload: dict[str, Any], required: frozenset[str], optional: frozenset[str], *, what: str) -> None:
    keys = set(payload)
    missing = required - keys
    if missing:
        raise ProtocolError(f"{what}: missing {', '.join(sorted(missing))}")
    unknown = keys - required - optional
    if unknown:
        shown = ", ".join(sorted(str(k)[:40] for k in unknown)[:5])
        raise ProtocolError(f"{what}: unknown field(s) {shown}")


class RateLimitedLog:
    """Logs each distinct key at most once per interval and reports how many
    lines were swallowed in between. A plugin flooding the bus with garbage
    must not flood the log as well."""

    def __init__(
        self, log: logging.Logger, interval: float, *, clock: Callable[[], float] = time.monotonic, max_keys: int = 256
    ) -> None:
        self._log = log
        self._interval = interval
        self._clock = clock
        self._max_keys = max_keys
        self._last: dict[str, float] = {}
        self._suppressed: dict[str, int] = {}

    def warning(self, key: str, message: str) -> None:
        self._emit(logging.WARNING, key, message)

    def error(self, key: str, message: str) -> None:
        self._emit(logging.ERROR, key, message)

    def _emit(self, level: int, key: str, message: str) -> None:
        now = self._clock()
        last = self._last.get(key)
        if last is not None and now - last < self._interval:
            self._suppressed[key] = self._suppressed.get(key, 0) + 1
            return
        if last is None and len(self._last) >= self._max_keys:
            # Keys come from untrusted input; never let the table grow without bound.
            self._last.clear()
            self._suppressed.clear()
        suppressed = self._suppressed.pop(key, 0)
        self._last[key] = now
        suffix = f" ({suppressed} similar suppressed)" if suppressed else ""
        self._log.log(level, "%s%s", message, suffix)
