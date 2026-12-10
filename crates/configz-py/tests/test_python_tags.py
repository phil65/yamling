"""PyYAML's `!!python/...` tags per `mode`, handled in Python on top of the core."""

from __future__ import annotations

import os
from typing import Any

import configz
import pytest


class Point:  # ruff: ignore[class-as-data-structure]
    def __init__(self, x: int = 0, y: int = 0) -> None:
        self.x = x
        self.y = y


class Bag(list[Any]):
    pass


def test_name_and_module_per_mode() -> None:
    for mode in ("unsafe", "full"):
        assert configz.load_yaml("!!python/name:os.getcwd", mode=mode) is os.getcwd
        assert configz.load_yaml("!!python/module:os.path", mode=mode) is os.path
    for text in ("!!python/name:os.getcwd", "!!python/module:os.path"):
        with pytest.raises(configz.YAMLError, match="could not determine a constructor"):
            configz.load_yaml(text, mode="safe")


def test_full_mode_does_not_import() -> None:
    with pytest.raises(configz.YAMLError, match="is not imported"):
        configz.load_yaml("!!python/name:configz_no_such_module.thing", mode="full")
    with pytest.raises(configz.YAMLError, match="cannot find module"):
        configz.load_yaml("!!python/name:configz_no_such_module.thing", mode="unsafe")


def test_name_needs_empty_value() -> None:
    with pytest.raises(configz.YAMLError, match="expected the empty value"):
        configz.load_yaml("!!python/name:os.getcwd [1]")


def test_tuple_and_simple_scalars() -> None:
    text = """
    t: !!python/tuple [1, 2]
    s: !!python/str 123
    i: !!python/int "0x10"
    f: !!python/float .inf
    b: !!python/bool yes
    n: !!python/none
    c: !!python/complex 1+2j
    by: !!python/bytes aGVsbG8=
    l: !!python/list [1]
    d: !!python/dict {a: 1}
    """
    expected = {
        "t": (1, 2),
        "s": "123",
        "i": 16,
        "f": float("inf"),
        "b": True,
        "n": None,
        "c": 1 + 2j,
        "by": b"hello",
        "l": [1],
        "d": {"a": 1},
    }
    for mode in ("unsafe", "full"):
        assert configz.load_yaml(text, mode=mode) == expected
    with pytest.raises(configz.YAMLError):
        configz.load_yaml(text, mode="safe")


def test_tuple_as_mapping_key() -> None:
    assert configz.load_yaml("? !!python/tuple [1, 2]\n: v") == {(1, 2): "v"}


def test_object_tags_only_in_unsafe_mode() -> None:
    name = f"{__name__}.Point"
    apply = f"!!python/object/apply:{name} [1, 2]"
    new = f"!!python/object/new:{name} {{args: [3], kwds: {{y: 4}}}}"
    obj = f"!!python/object:{name} {{x: 5, y: 6}}"
    p = configz.load_yaml(apply)
    assert isinstance(p, Point)
    assert (p.x, p.y) == (1, 2)
    p = configz.load_yaml(new)
    assert isinstance(p, Point)
    assert not hasattr(p, "x")  # __new__ only, no __init__
    p = configz.load_yaml(obj)
    assert (p.x, p.y) == (5, 6)
    for text in (apply, new, obj):
        for mode in ("full", "safe"):
            with pytest.raises(configz.YAMLError, match="could not determine a constructor"):
                configz.load_yaml(text, mode=mode)


def test_object_apply_with_listitems() -> None:
    text = f"!!python/object/apply:{__name__}.Bag {{listitems: [1, 2]}}"
    bag = configz.load_yaml(text)
    assert isinstance(bag, Bag)
    assert bag == [1, 2]


def test_object_apply_runs_code_in_unsafe_mode() -> None:
    assert configz.load_yaml("!!python/object/apply:os.path.join [a, b]") == os.path.join("a", "b")


def test_unknown_python_tag() -> None:
    with pytest.raises(configz.YAMLError, match="python/nope"):
        configz.load_yaml("!!python/nope x")


def test_invalid_mode() -> None:
    with pytest.raises(ValueError, match="mode must be one of"):
        configz.load_yaml("a: 1", mode="nope")  # ty: ignore[invalid-argument-type]
