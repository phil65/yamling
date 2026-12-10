"""Objects normalised to plain data before dumping."""

from __future__ import annotations

import datetime as dt
import enum
from dataclasses import dataclass, field
from pathlib import Path

import configz
import pydantic


class Color(enum.Enum):
    RED = "red"


@dataclass
class Inner:
    path: Path
    color: Color = Color.RED


@dataclass
class Outer:
    name: str
    inner: Inner
    tags: set[str] = field(default_factory=set)
    when: dt.date = dt.date(2026, 1, 2)


class Model(pydantic.BaseModel):
    name: str
    port: int = 80
    nested: dict[str, list[int]] = {}


def test_dump_dataclass() -> None:
    obj = Outer("app", Inner(Path("/etc/app")), {"x"})
    expected = {
        "name": "app",
        "inner": {"path": "/etc/app", "color": "red"},
        "tags": ["x"],
        "when": "2026-01-02",
    }
    for fmt in ("yaml", "json", "toml"):
        assert configz.load(configz.dump(obj, fmt), fmt) == expected


def test_dump_pydantic_model() -> None:
    model = Model(name="svc", nested={"a": [1, 2]})
    expected = {"name": "svc", "port": 80, "nested": {"a": [1, 2]}}
    for fmt in ("yaml", "json", "toml"):
        assert configz.load(configz.dump(model, fmt), fmt) == expected
    assert configz.load_yaml(configz.dump_yaml({"m": model})) == {"m": expected}


def test_dump_datetimes() -> None:
    naive = dt.datetime(2026, 1, 2, 3, 4, 5)
    assert configz.load_json(configz.dump_json({"t": naive})) == {"t": "2026-01-02T03:04:05"}
    out = configz.load_json(configz.dump_json({"t": naive}, naive_utc=True))
    assert out == {"t": "2026-01-02T03:04:05+00:00"}


def test_dump_options() -> None:
    data = {"b": 1, "a": {"c": [1, 2]}}
    assert configz.dump_json(data) == '{"b": 1, "a": {"c": [1, 2]}}'
    assert configz.dump_json(data, indent=True).startswith('{\n  "b"')
    assert configz.dump_json(data, sort_keys=True).startswith('{"a"')
    assert configz.dump_yaml(data, sort_keys=True).startswith("a:")
    indented = configz.dump_yaml(data, indent=4)
    assert "\n    c:" in indented
    assert configz.load_yaml(indented) == data
    assert configz.load_yaml(configz.dump_yaml(data, default_flow_style=True)) == data
    assert "\\u" in configz.dump_json({"k": "ü"}, allow_unicode=False)
    assert "ü" in configz.dump_yaml({"k": "ü"})


def test_class_mapping_with_function() -> None:
    class Secret:  # ruff: ignore[class-as-data-structure]
        def __init__(self, value: str) -> None:
            self.value = value

    text = configz.dump_yaml({"s": Secret("x")}, class_mappings={Secret: lambda s: "***"})
    assert configz.load_yaml(text) == {"s": "***"}
