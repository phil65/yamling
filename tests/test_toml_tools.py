"""Tests for the TOML backends."""

import importlib.util
import io
import sys
from typing import TYPE_CHECKING, Any

import pytest
import upath

from configz.toml_tools import TomlDumpError, TomlLoadError, dump_toml, load_toml


if TYPE_CHECKING:
    from pathlib import Path


BACKENDS = [
    name
    for name in ("toml_rs", "rtoml", "pytomlpp", "tomllib")
    if importlib.util.find_spec(name) is not None
]


@pytest.mark.parametrize("backend", BACKENDS)
def test_load_toml_from_files(tmp_path: Path, backend: Any) -> None:
    path = tmp_path / "test.toml"
    path.write_text("a = 1\n")
    sources = [
        path.read_text(),
        path.read_bytes(),
        path,
        upath.UPath(path),
        io.StringIO("a = 1"),
        io.BytesIO(b"a = 1"),
    ]
    for data in sources:
        assert load_toml(data, backend=backend) == {"a": 1}
    with path.open() as text_file, path.open("rb") as binary_file:
        assert load_toml(text_file, backend=backend) == {"a": 1}
        assert load_toml(binary_file, backend=backend) == {"a": 1}
    with pytest.raises(TomlLoadError):
        load_toml(io.BytesIO(b"a = "), backend=backend)
    with pytest.raises(TypeError, match="got int"):
        load_toml(1, backend=backend)  # type: ignore[arg-type]


@pytest.mark.parametrize("backend", BACKENDS)
def test_dump_toml(backend: Any) -> None:
    data = {"a": 1, "b": {"c": ["x"]}}
    assert load_toml(dump_toml(data, backend=backend), backend=backend) == data
    for none in ({"a": None}, {"a": [1, None]}, {"a": {"b": [{"c": None}]}}):
        with pytest.raises(TomlDumpError):
            dump_toml(none, backend=backend)


def test_dump_toml_names_the_missing_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "tomli_w", None)
    with pytest.raises(TomlDumpError, match=r"configz\[toml\]"):
        dump_toml({"a": 1}, backend="tomllib")


@pytest.mark.parametrize("data", ["a = " + "1" * 5000, b"a = \xff"])
def test_tomllib_wraps_value_errors_as_toml_load_errors(data: str | bytes) -> None:
    with pytest.raises(TomlLoadError):
        load_toml(data, backend="tomllib")


@pytest.mark.parametrize("backend", BACKENDS)
def test_load_toml_with_byte_order_mark(tmp_path: Path, backend: Any) -> None:
    path = tmp_path / "test.toml"
    path.write_text("a = 1", encoding="utf-8-sig")
    content = path.read_bytes()
    streams = (io.BytesIO(content), io.StringIO(content.decode()))
    for data in (path, upath.UPath(path), content, content.decode(), *streams):
        assert load_toml(data, backend=backend) == {"a": 1}


@pytest.mark.parametrize("backend", BACKENDS)
def test_load_toml_missing_file(tmp_path: Path, backend: Any) -> None:
    with pytest.raises(FileNotFoundError):
        load_toml(tmp_path / "missing.toml", backend=backend)
