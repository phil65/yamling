"""Tests for the JSON backends."""

from dataclasses import dataclass, field
import datetime as dt
from enum import Enum, IntEnum, StrEnum
import io
import json
from typing import TYPE_CHECKING, Any
from uuid import UUID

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
def test_dump_json_keys(backend: Any) -> None:
    class Key(StrEnum):
        A = "a"

    assert json.loads(dump_json({Key.A: 1}, backend=backend)) == {"a": 1}

    for data in (
        {1: "a"},
        {"nested": {2: 2, True: 1, 1.5: 1, None: BIG}},
        {IntEnum("I", "A").A: 1},
    ):
        assert json.loads(dump_json(data, backend=backend)) == json.loads(json.dumps(data))
    data = {dt.date(2024, 1, 2): 1, UUID(int=1): 2, Enum("E", {"A": "a"}).A: 3}
    expected = {"2024-01-02": 1, "00000000-0000-0000-0000-000000000001": 2, "a": 3}
    assert json.loads(dump_json(data, backend=backend)) == expected

    for bad in ({(2, 3): "b"}, {float("nan"): 1}, {dt.datetime(2024, 1, 2): 1}):
        with pytest.raises(JsonDumpError):
            dump_json(bad, backend=backend)


@pytest.mark.parametrize("backend", BACKENDS)
def test_dump_json_rejects_non_finite_floats_in_numpy_arrays(backend: Any) -> None:
    np = pytest.importorskip("numpy")
    for value in (np.array([1.0, float("nan")]), np.float32("inf"), [np.array([[float("-inf")]])]):
        with pytest.raises(JsonDumpError):
            dump_json({"a": value, "b": None}, serialize_numpy=True, backend=backend)
    data = {"a": np.array([1.5, 2.5]), "b": None, "c": np.arange(6)[::2]}
    dumped = dump_json(data, serialize_numpy=True, backend=backend)
    assert json.loads(dumped) == {"a": [1.5, 2.5], "b": None, "c": [0, 2, 4]}


@pytest.mark.parametrize("backend", BACKENDS)
def test_dump_json_keeps_none_and_the_word_null(backend: Any) -> None:
    data = {"a": None, "b": "null", "c": [1.5, None], "d": (1, 2)}
    expected = {"a": None, "b": "null", "c": [1.5, None], "d": [1, 2]}
    assert json.loads(dump_json(data, backend=backend)) == expected


def test_orjson_rejects_non_finite_floats_and_naive_datetimes_in_dataclasses() -> None:
    @dataclass
    class Point:
        x: float
        at: dt.datetime | None = None

    assert json.loads(dump_json([Point(1.5)], backend="orjson")) == [{"x": 1.5, "at": None}]
    day = dt.date(2024, 1, 2)
    assert json.loads(dump_json([day], backend="orjson")) == ["2024-01-02"]
    for bad in (Point(float("nan")), Point(1.5, dt.datetime(2024, 1, 2))):
        with pytest.raises(JsonDumpError):
            dump_json([bad], backend="orjson")


def test_orjson_dataclass_attributes_other_than_its_fields() -> None:
    @dataclass
    class Record:
        label: str | None = None
        computed: float = field(init=False)
        _hidden: float = float("nan")

    @dataclass(slots=True)
    class Slotted:
        x: float | None

    record = Record()
    assert json.loads(dump_json(record, backend="orjson")) == {"label": None}
    record.extra = float("nan")  # type: ignore[attr-defined]
    for bad in (record, [None, Slotted(float("inf"))]):
        with pytest.raises(JsonDumpError):
            dump_json(bad, backend="orjson")
    assert json.loads(dump_json(Slotted(None), backend="orjson")) == {"x": None}


BIG = 12345678901234567890123


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (f"{BIG}", BIG),
        (f"-{BIG}", -BIG),
        (f'{{"a":{BIG}}}', {"a": BIG}),
        (f'{{"a":\t{BIG}}}', {"a": BIG}),
        (f"[1,{BIG},-{BIG}]", [1, BIG, -BIG]),
        (f"[\r\n{BIG}\r\n]", [BIG]),
        (
            f'["id {BIG}", "x{BIG}", 0.1234567890123456789]',
            [f"id {BIG}", f"x{BIG}", 0.12345678901234568],
        ),
        (f"[{BIG}.5, {BIG}e2]", [float(BIG), float(BIG) * 100]),
    ],
)
def test_big_integers_are_found_wherever_they_stand(backend: Any, raw: str, expected: Any) -> None:
    loaded = load_json(raw, backend=backend)
    assert loaded == expected
    assert repr(loaded) == repr(expected)


@pytest.mark.parametrize("backend", BACKENDS)
def test_dump_json_uses_the_value_of_string_enum_keys(backend: Any) -> None:
    class Color(str, Enum):  # noqa: UP042
        RED = "red"

    for data in ({Color.RED: 1}, {"a": [{Color.RED: BIG}]}):
        loaded = json.loads(dump_json(data, backend=backend))
        assert loaded == json.loads(json.dumps(data))
        assert "Color" not in str(loaded)


def test_dump_json_circular_data() -> None:
    data: list[Any] = []
    data.append(data)
    with pytest.raises(JsonDumpError):
        dump_json(data, backend="orjson")


@pytest.mark.parametrize("backend", BACKENDS)
def test_load_json_with_byte_order_mark(backend: Any) -> None:
    content = '{"a": 1}'.encode("utf-8-sig")
    for data in (content, content.decode(), io.BytesIO(content), io.StringIO(content.decode())):
        assert load_json(data, backend=backend) == {"a": 1}


@pytest.mark.parametrize(
    ("text", "line", "column"),
    [
        ('{"é": @}', 1, 7),
        ('{"🎨": 1,\n"x": @}\n', 2, 6),
    ],
)
def test_msgspec_error_position_after_multibyte_text(text: str, line: int, column: int) -> None:
    with pytest.raises(JsonLoadError) as exc_info:
        load_json(text, backend="msgspec")
    assert (exc_info.value.line, exc_info.value.column) == (line, column)
