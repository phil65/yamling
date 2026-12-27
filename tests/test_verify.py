"""Tests for the type verification."""

import typing
from typing import Any, TypedDict

import pydantic
import pytest

import configz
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


class Item(TypedDict):
    x: int


class Config(TypedDict):
    name: str
    items: list[Item]


@pydantic.with_config(extra="forbid")
class Closed(TypedDict):
    x: int


class Box[T](TypedDict):
    value: T


@pytest.mark.parametrize(
    ("type_hint", "data"),
    [
        (list[Item], [{"x": 1, "y": 2}]),
        (dict[str, list[Item]], {"a": [{"x": 1, "y": 2}]}),
        (Item | None, {"x": 1, "y": 2}),
        (typing.Annotated[Item, "info"], {"x": 1, "y": 2}),
        (Box[int], {"value": 1, "y": 2}),
        (list[Box[Item]], [{"value": {"x": 1, "y": 2}, "z": 3}]),
    ],
)
def test_verify_typed_dict_in_other_types(type_hint: Any, data: Any) -> None:
    assert verify_type(data, type_hint) == data


def test_verify_typed_dict_keeps_other_keys() -> None:
    data = {"name": "a", "items": [{"x": 1, "y": 2}], "other": 3}
    assert verify_type(data, Config) == data
    assert configz.load(configz.dump(data, "yaml"), "yaml", verify_type=Config) == data
    with pytest.raises(TypeError, match=r"(?s)Config.*items\.0\.x"):
        verify_type({"name": "a", "items": [{}]}, Config)
    with pytest.raises(TypeError, match="y"):
        verify_type({"x": 1, "y": 2}, Closed)
