"""Safe YAML loading with positions — including hostile input."""

import pytest

from app.model.issues import format_path
from app.model.yaml_source import MAX_DEPTH, MAX_NODES, MAX_STRING, parse_yaml


def codes(parsed):
    return [e.code for e in parsed.errors]


def test_plain_data_and_positions():
    parsed = parse_yaml("a: 1\nb:\n  - x\n  - {c: true}\nd: null\n")
    assert parsed.data == {"a": 1, "b": ["x", {"c": True}], "d": None}
    assert parsed.errors == []
    find = parsed.positions.find
    assert find(("a",)) == (1, 4)  # the value
    assert find(("a",), key=True) == (1, 1)  # the key
    assert find(("b", 1, "c")) == (4, 9)
    assert find(("b", 0)) == (3, 5)


def test_missing_path_falls_back_to_the_nearest_parent():
    parsed = parse_yaml("a:\n  b: 1\n")
    assert parsed.positions.find(("a", "zzz")) == (2, 3)
    assert parsed.positions.find(("nope", "x")) == (1, 1)


def test_unquoted_timestamp_stays_a_string():
    assert parse_yaml("d: 2026-12-06\n").data == {"d": "2026-12-06"}


def test_duplicate_key_is_an_error_at_the_second_key():
    parsed = parse_yaml("a: 1\nb: 2\na: 3\n")
    assert codes(parsed) == ["duplicate_key"]
    assert (parsed.errors[0].line, parsed.errors[0].column) == (3, 1)
    assert parsed.data == {"a": 1, "b": 2}  # the first one is kept, the rest still validates


def test_anchor_and_alias_are_refused():
    assert codes(parse_yaml("a: &x 1\nb: 2\n")) == ["unsupported"]
    assert codes(parse_yaml("a: 1\nb: *x\n")) == ["unsupported"]


def test_billion_laughs_is_refused_before_it_expands():
    bomb = "a: &a [x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"{n}: &{n} [*{p}, *{p}, *{p}, *{p}, *{p}, *{p}, *{p}, *{p}, *{p}]\n"
        for n, p in zip("bcdefghi", "abcdefgh", strict=True)
    )
    parsed = parse_yaml(bomb)
    assert not parsed.readable
    assert codes(parsed) == ["unsupported"]


@pytest.mark.parametrize(
    "text",
    [
        "a: !!python/object/apply:os.getcwd []\n",
        "a: !!python/name:os.system\n",
        "a: !!binary aGVsbG8=\n",
        "a: !!set {x}\n",
        "a: !custom 1\n",
        "a: !!omap [x: 1]\n",
    ],
)
def test_non_plain_tags_are_refused(text):
    parsed = parse_yaml(text)
    assert "unsupported" in codes(parsed)
    assert parsed.data in (None, {"a": None})  # nothing was constructed


def test_merge_key_and_complex_keys_are_refused():
    assert "unsupported" in codes(parse_yaml("<<: {a: 1}\n"))
    assert "unsupported" in codes(parse_yaml("? [1, 2]\n: x\n"))


def test_scalar_keys_are_text():
    assert parse_yaml("1: a\nyes: b\n").data == {"1": "a", "yes": "b"}


def test_syntax_error_has_a_position():
    parsed = parse_yaml("a: 1\n\tb: 2\n")
    assert codes(parsed) == ["yaml_syntax"]
    assert parsed.errors[0].line == 2


def test_empty_and_multi_document_input():
    assert codes(parse_yaml("")) == ["empty"]
    assert codes(parse_yaml("# only a comment\n")) == ["empty"]
    assert codes(parse_yaml("a: 1\n---\nb: 2\n")) == ["yaml_syntax"]


def test_size_depth_node_and_string_caps():
    assert codes(parse_yaml("x: " + "a" * 200, max_bytes=100)) == ["too_large"]
    assert codes(parse_yaml("[" * (MAX_DEPTH + 5))) == ["unsupported"]
    assert codes(parse_yaml("[" + ",".join(["1"] * (MAX_NODES + 10)) + "]")) == ["unsupported"]
    parsed = parse_yaml("a: " + "x" * (MAX_STRING + 1) + "\n")
    assert codes(parsed) == ["too_large"]


def test_non_finite_numbers_and_huge_integers():
    assert codes(parse_yaml("a: .inf\n")) == ["unsupported"]
    assert codes(parse_yaml("a: .nan\n")) == ["unsupported"]
    assert codes(parse_yaml("a: " + "9" * 5000 + "\n")) == ["yaml_syntax"]


@pytest.mark.parametrize("text", ["a: \x00\n", "a: \x07\n", "\ufeffa: 1\n", "a: \ud800\n", "{" * 50, "a: [", "- - - -"])
def test_hostile_input_never_raises(text):
    parse_yaml(text)


def test_non_text_input():
    assert codes(parse_yaml(b"a: 1")) == ["yaml_syntax"]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (("views", 0, "cards", 3, "light"), "views[0].cards[3].light"),
        ((), ""),
        (("a-b", "c d"), 'a-b["c d"]'),
        (("x", 'q"t'), 'x["q\\"t"]'),
    ],
)
def test_path_format(path, text):
    assert format_path(path) == text
