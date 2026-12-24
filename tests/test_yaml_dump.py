from dataclasses import dataclass, field
import datetime as dt
import enum
import pathlib
from typing import Any

import pydantic
import pytest

import configz
from configz.yaml_tools.yaml_dumpers import dump_yaml_file


class Color(enum.Enum):
    RED = "red"


class Level(enum.IntEnum):
    HIGH = 3


class Model(pydantic.BaseModel):
    color: Color = Color.RED
    level: Level = Level.HIGH
    path: pathlib.PurePosixPath = pathlib.PurePosixPath("/x")
    point: tuple[int, int] = (1, 2)
    time: dt.time = dt.time(1, 2)
    day: dt.date = dt.date(2024, 1, 2)
    tags: set[str] = {"a"}
    url: pydantic.AnyUrl = pydantic.AnyUrl("http://example.org/")


@dataclass
class Config:
    model: Any
    path: pathlib.PurePosixPath = field(default_factory=lambda: pathlib.PurePosixPath("/y"))


class Plain:
    """Not a type which YAML or pydantic know."""

    def __init__(self, value: Any) -> None:
        self.value = value


MODEL_DATA = {
    "color": "red",
    "level": 3,
    "path": "/x",
    "point": [1, 2],
    "time": "01:02:00",
    "day": dt.date(2024, 1, 2),
    "tags": {"a"},
    "url": "http://example.org/",
}


def test_dump_yaml():
    data = {"a": 1, "b": [2, 3, 4], "c": {"d": 5}}
    dumped = configz.dump_yaml(data)
    assert configz.load_yaml(dumped) == data


def test_class_mapping():
    from collections import OrderedDict

    data = OrderedDict([("b", 2), ("a", 1)])
    # Test with OrderedDict mapping using dict's representation
    dumped = configz.dump_yaml(data, class_mappings={OrderedDict: dict})
    assert "!!" not in dumped
    # Test without mapping (default OrderedDict representation)
    dumped_no_mapping = configz.dump_yaml(data)
    expected_no_mapping = (
        "!!python/object/apply:collections.OrderedDict\n- - - b\n    - 2\n  - - a\n    - 1\n"
    )
    assert dumped_no_mapping == expected_no_mapping


@pytest.mark.parametrize(
    ("obj", "expected"),
    [
        (Model(), MODEL_DATA),
        ({"a": Model(), "b": [Model()]}, {"a": MODEL_DATA, "b": [MODEL_DATA]}),
        (Config(Model()), {"model": MODEL_DATA, "path": "/y"}),
        ([Config(Config(1))], [{"model": {"model": 1, "path": "/y"}, "path": "/y"}]),
        ({Color.RED: (1, (2, 3))}, {"red": [1, [2, 3]]}),
    ],
)
def test_field_types_need_no_python_tags(obj: Any, expected: Any):
    assert configz.load_yaml(configz.dump_yaml(obj), mode="safe") == expected
    assert configz.load_yaml(configz.dump(obj, "yaml"), mode="safe") == expected


def test_secrets_are_masked(tmp_path: pathlib.Path):
    class Login(pydantic.BaseModel):
        password: pydantic.SecretStr = pydantic.SecretStr("hunter2")
        token: pydantic.SecretBytes = pydantic.SecretBytes(b"hunter2")
        code: pydantic.Secret[str] = pydantic.Secret[str]("hunter2")

    masked = Login().model_dump(mode="json")
    assert "hunter2" not in str(masked)
    path = tmp_path / "login.yaml"
    dump_yaml_file(path, Login())
    assert configz.load_yaml(path.read_text(), mode="safe") == masked
    for obj in (Login().model_dump(), [Login()], Config(Login()), Plain(Login().password)):
        assert "hunter2" not in configz.dump_yaml(obj)


def test_other_objects_keep_their_python_tags():
    data = configz.load_yaml(configz.dump_yaml(Plain([(1, 2), Color.RED])), mode="unsafe")
    assert isinstance(data, Plain)
    assert data.value == [(1, 2), Color.RED]
    keys = {(1, (2, 3)): "a"}
    assert configz.load_yaml(configz.dump_yaml(keys), mode="unsafe") == keys


if __name__ == "__main__":
    pytest.main([__file__])
