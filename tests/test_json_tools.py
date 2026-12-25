"""Tests for the JSON backends."""

import datetime as dt
from enum import StrEnum
import io
import json
from typing import TYPE_CHECKING, Any

import pytest
import upath

from configz import JsonDumpError, JsonLoadError, dump_json, load_json


if TYPE_CHECKING:
    from pathlib import Path


BACKENDS = ("orjson", "pydantic", "msgspec", "stdlib")


@pytest.mark.parametrize("backend", BACKENDS)
def test_load_json_from_files(tmp_path: Path, backend: Any) -> None:
    text = '{"a": "ü"}'
    path = tmp_path / "test.json"
    path.write_text(text, encoding="utf-8")
    bom_path = tmp_path / "bom.json"
    bom_path.write_text(text, encoding="utf-8-sig")
    sources = [path, upath.UPath(path), bom_path, io.StringIO(text), io.BytesIO(text.encode())]
    for data in sources:
        assert load_json(data, backend=backend) == {"a": "ü"}
    with path.open("rb") as binary_file, path.open(encoding="utf-8") as text_file:
        assert load_json(binary_file, backend=backend) == {"a": "ü"}
        assert load_json(text_file, backend=backend) == {"a": "ü"}


@pytest.mark.parametrize("backend", BACKENDS)
def test_load_json_error_names_the_file(tmp_path: Path, backend: Any) -> None:
    path = tmp_path / "test.json"
    path.write_text("{")
    with pytest.raises(JsonLoadError) as exc_info:
        load_json(path, backend=backend)
    assert exc_info.value.source_path == str(path)
    with pytest.raises(JsonLoadError):
        load_json(io.BytesIO(b"{"), backend=backend)


def test_dump_json_refuses_a_path(tmp_path: Path) -> None:
    """The second argument is `indent`, a path there would only turn it on."""
    path = tmp_path / "test.json"
    for target in (path, str(path)):
        with pytest.raises(TypeError, match="dump_file"):
            dump_json({"a": 1}, target)  # type: ignore[arg-type]
    assert json.loads(dump_json({"a": 1}, True)) == {"a": 1}
    assert dump_json({"a": 1}, "  ") == dump_json({"a": 1}, True)  # type: ignore[arg-type]


@pytest.mark.parametrize("backend", BACKENDS)
def test_big_integers_round_trip_without_precision_loss(backend: Any) -> None:
    values = [123456789012345678901234567890, -9223372036854775809, 18446744073709551616]
    raw = "[123456789012345678901234567890, -9223372036854775809, 18446744073709551616]"
    loaded = load_json(raw, backend=backend)
    assert loaded == values
    assert all(type(v) is int for v in loaded)

    dumped = dump_json(values, backend=backend)
    reloaded = load_json(dumped, backend=backend)
    assert reloaded == values
    assert all(type(v) is int for v in reloaded)


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_dump_json_rejects_non_finite_floats(backend: Any, value: float) -> None:
    with pytest.raises(JsonDumpError):
        dump_json({"a": value}, backend=backend)


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("raw", ['{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}'])
def test_load_json_rejects_non_finite_constants(backend: Any, raw: str) -> None:
    with pytest.raises(JsonLoadError):
        load_json(raw, backend=backend)


@pytest.mark.parametrize("backend", BACKENDS)
def test_dump_json_naive_datetime_consistent(backend: Any) -> None:
    naive = dt.datetime(2024, 1, 2, 3, 4, 5)
    with pytest.raises(JsonDumpError):
        dump_json({"t": naive}, backend=backend)

    dumped = dump_json({"t": naive}, naive_utc=True, backend=backend)
    parsed = json.loads(dumped)
    assert parsed["t"].startswith("2024-01-02T03:04:05")
    assert parsed["t"].endswith(("+00:00", "Z"))

    aware = dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=dt.UTC)
    assert json.loads(dump_json({"t": aware}, backend=backend))["t"].startswith(
        "2024-01-02T03:04:05"
    )


@pytest.mark.parametrize("backend", BACKENDS)
def test_dump_json_rejects_non_string_keys(backend: Any) -> None:
    class Key(StrEnum):
        A = "a"

    assert json.loads(dump_json({Key.A: 1}, backend=backend)) == {"a": 1}

    for bad in ({1: "a"}, {(2, 3): "b"}, {"nested": {1: "a"}}):
        with pytest.raises(JsonDumpError):
            dump_json(bad, backend=backend)
