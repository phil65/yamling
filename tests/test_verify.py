"""Tests for the type verification."""

from typing import Any

import pytest

from configz import YAMLParser
from configz.verify import verify_type


class Plain:
    """A class which pydantic has no schema for."""

    def __init__(self, x: int) -> None:
        self.x = x


class Annotated:
    x: int = 1


@pytest.mark.parametrize("cls", [Plain, Annotated])
def test_verify_plain_class(cls: type) -> None:
    obj = object.__new__(cls)
    assert verify_type(obj, cls) is obj
    assert verify_type([obj], list[cls])[0] is obj  # type: ignore[valid-type]
    invalid: list[tuple[Any, Any]] = [(1, cls), ({"x": 1}, cls), ([1], list[cls])]  # type: ignore[valid-type]
    for data, type_hint in invalid:
        with pytest.raises(TypeError, match=cls.__name__):
            verify_type(data, type_hint)


def test_verify_registered_class() -> None:
    parser = YAMLParser()
    parser.register_class(Plain)
    obj = parser.load_yaml("!plain {x: 1}", verify_type=Plain)
    assert obj.x == 1
