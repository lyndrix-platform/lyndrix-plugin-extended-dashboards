"""Safe YAML loading that remembers where everything was written.

``yaml.safe_load`` throws the positions away, and a validator that can only say
"views.1.cards.3 is wrong" leaves the author searching. This module composes
the document with PyYAML's parser, builds plain data from the node tree itself
and records line and column for every node.

It is stricter than ``safe_load`` on purpose, because dashboards arrive from
Git repositories and editors:

* anchors, aliases and merge keys are refused (no "billion laughs", and no
  invisible sharing between cards),
* only the plain YAML types are built: no binary, sets, ordered maps or
  application tags,
* duplicate keys are an error (the later one would silently win),
* mapping keys must be plain scalars,
* size, nesting depth, node count and string length are capped.

Unquoted dates and timestamps stay strings, so ``2026-12-06`` is not a type
surprise. A bare ``22:30`` is still read as a number by YAML 1.1; quote it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from .issues import Issue, Path, Positions, format_path

DEFAULT_MAX_BYTES = 128 * 1024
MAX_DEPTH = 32
MAX_NODES = 50_000
MAX_STRING = 10_000
MAX_KEY = 200

_TAG = "tag:yaml.org,2002:"
_SCALAR_TAGS = {_TAG + name for name in ("str", "int", "float", "bool", "null")}


@dataclass(frozen=True)
class ParsedYaml:
    """``data`` is ``None`` when the text could not be read at all (``errors``
    then says why); otherwise ``errors`` holds the recoverable problems, such
    as a duplicate key, found on the way."""

    data: Any = None
    positions: Positions = field(default_factory=Positions)
    errors: list[Issue] = field(default_factory=list)

    @property
    def readable(self) -> bool:
        return self.data is not None


class _Refused(yaml.MarkedYAMLError):
    """A construct this loader does not accept, with the place it was found."""


class _Loader(yaml.SafeLoader):
    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self._depth = 0
        self._nodes = 0

    def compose_node(self, parent: Node | None, index: Any) -> Node | None:  # type: ignore[override]
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise _Refused(problem="aliases are not supported; write the value out", problem_mark=event.start_mark)
        event = self.peek_event()
        if getattr(event, "anchor", None) is not None:
            raise _Refused(problem="anchors are not supported; write the value out", problem_mark=event.start_mark)
        self._nodes += 1
        if self._nodes > MAX_NODES:
            raise _Refused(problem=f"the document has more than {MAX_NODES} values", problem_mark=event.start_mark)
        self._depth += 1
        try:
            if self._depth > MAX_DEPTH:
                raise _Refused(problem=f"nested deeper than {MAX_DEPTH} levels", problem_mark=event.start_mark)
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1


def parse_yaml(text: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> ParsedYaml:
    """Parse ``text`` into plain data plus positions. Never raises for bad input."""
    if not isinstance(text, str):
        return ParsedYaml(errors=[Issue("", "the document must be text", "yaml_syntax")])
    if len(text.encode("utf-8", "replace")) > max_bytes:
        return ParsedYaml(errors=[Issue("", f"the document is larger than {max_bytes} bytes", "too_large")])
    text = text.removeprefix("\ufeff")

    loader: _Loader | None = None
    try:
        loader = _Loader(text)
        node = loader.get_single_node()
    except _Refused as exc:
        return ParsedYaml(errors=[_marked(exc, "unsupported", exc.problem)])
    except yaml.MarkedYAMLError as exc:
        return ParsedYaml(errors=[_marked(exc, "yaml_syntax", exc.problem or str(exc))])
    except yaml.YAMLError as exc:
        # Reader errors (control characters, bad encoding) carry an offset only.
        offset = getattr(exc, "position", None)
        line, column = _offset_to_line(text, offset) if isinstance(offset, int) else (None, None)
        reason = getattr(exc, "reason", None) or "invalid characters"
        return ParsedYaml(errors=[Issue("", f"YAML syntax error: {reason}", "yaml_syntax", line, column)])
    finally:
        if loader is not None:
            loader.dispose()
    if node is None:
        return ParsedYaml(errors=[Issue("", "the document is empty", "empty")])

    builder = _Builder(_Loader(""))
    data = builder.build(node, ())
    return ParsedYaml(data=data, positions=builder.positions, errors=builder.errors)


def _marked(exc: yaml.MarkedYAMLError, code: str, problem: str | None) -> Issue:
    mark = exc.problem_mark
    line, column = (mark.line + 1, mark.column + 1) if mark is not None else (None, None)
    prefix = "" if code == "unsupported" else "YAML syntax error: "
    return Issue("", f"{prefix}{problem}", code, line, column)


def _offset_to_line(text: str, offset: int) -> tuple[int, int]:
    before = text[:offset]
    return before.count("\n") + 1, offset - (before.rfind("\n") + 1) + 1


class _Builder:
    """Turns the node tree into plain data. Problems are collected, and the
    offending value is replaced by ``None`` so one mistake does not hide the
    rest of the document."""

    def __init__(self, loader: _Loader) -> None:
        self._loader = loader
        self.positions = Positions()
        self.errors: list[Issue] = []

    def _error(self, path: Path, node: Node, message: str, code: str) -> None:
        mark = node.start_mark
        self.errors.append(Issue(format_path(path), message, code, mark.line + 1, mark.column + 1))

    def build(self, node: Node, path: Path) -> Any:
        mark = node.start_mark
        self.positions.set_value(path, mark.line + 1, mark.column + 1)
        if isinstance(node, ScalarNode):
            return self._scalar(node, path)
        if isinstance(node, SequenceNode):
            if node.tag != _TAG + "seq":
                self._error(path, node, f"unsupported tag '{node.tag}'", "unsupported")
                return None
            return [self.build(child, (*path, index)) for index, child in enumerate(node.value)]
        if isinstance(node, MappingNode):
            return self._mapping(node, path)
        self._error(path, node, "unsupported YAML construct", "unsupported")
        return None

    def _scalar(self, node: ScalarNode, path: Path) -> Any:
        if node.tag == _TAG + "timestamp":
            return self._text(node, path, node.value)
        if node.tag not in _SCALAR_TAGS:
            self._error(path, node, f"unsupported tag '{node.tag}'; only plain YAML values are accepted", "unsupported")
            return None
        try:
            value = self._loader.yaml_constructors[node.tag](self._loader, node)
        except (ValueError, TypeError, OverflowError):
            self._error(path, node, "the value cannot be read", "yaml_syntax")
            return None
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            self._error(path, node, "infinity and NaN are not allowed", "unsupported")
            return None
        return self._text(node, path, value) if isinstance(value, str) else value

    def _text(self, node: ScalarNode, path: Path, value: str) -> str | None:
        if len(value) > MAX_STRING:
            self._error(path, node, f"a text longer than {MAX_STRING} characters", "too_large")
            return None
        return value

    def _mapping(self, node: MappingNode, path: Path) -> Any:
        if node.tag != _TAG + "map":
            self._error(path, node, f"unsupported tag '{node.tag}'", "unsupported")
            return None
        result: dict[str, Any] = {}
        for key_node, value_node in node.value:
            if not isinstance(key_node, ScalarNode) or key_node.tag == _TAG + "merge":
                what = (
                    "merge keys ('<<') are not supported" if isinstance(key_node, ScalarNode) else "a key must be text"
                )
                self._error(path, key_node, what, "unsupported")
                continue
            key = key_node.value
            if len(key) > MAX_KEY:
                self._error(path, key_node, f"a key longer than {MAX_KEY} characters", "too_large")
                continue
            child = (*path, key)
            if key in result:
                self._error(child, key_node, f"duplicate key '{key}'", "duplicate_key")
                continue
            mark = key_node.start_mark
            self.positions.set_key(child, mark.line + 1, mark.column + 1)
            result[key] = self.build(value_node, child)
        return result
