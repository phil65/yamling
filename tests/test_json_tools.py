"""Tests for the JSON backends."""

import io
import json
from typing import TYPE_CHECKING, Any

import pytest
import upath

from configz import JsonLoadError, dump_json, load_json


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
