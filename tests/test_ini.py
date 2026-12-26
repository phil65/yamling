"""Tests for the INI format."""

import configparser
from typing import TYPE_CHECKING, Any

import pytest

from configz import DumpingError, ParsingError, dump, dump_file, load, load_file


if TYPE_CHECKING:
    from pathlib import Path


def test_percent_signs_are_literal() -> None:
    data = {"a": {"x": "100%", "format": "%(levelname)s %%"}}
    assert load("[a]\nx = 100%\nformat = %(levelname)s %%\n", "ini") == data
    assert load(dump(data, "ini"), "ini") == data


def test_interpolation_can_be_enabled() -> None:
    interpolation = configparser.BasicInterpolation()
    data = load("[a]\nx = 1\ny = %(x)s%%\n", "ini", interpolation=interpolation)
    assert data == {"a": {"x": "1", "y": "1%"}}
    with pytest.raises(ParsingError):
        load("[a]\nx = 100%\n", "ini", interpolation=interpolation)
    with pytest.raises(DumpingError):
        dump({"a": {"x": "100%"}}, "ini", interpolation=interpolation)


def test_default_section() -> None:
    data = load("[DEFAULT]\nx = 1\n[a]\ny = 2\n[b]\nx = 3\n", "ini")
    assert data == {"DEFAULT": {"x": "1"}, "a": {"x": "1", "y": "2"}, "b": {"x": "3"}}
    assert list(data) == ["DEFAULT", "a", "b"]
    assert load(dump(data, "ini"), "ini") == data
    assert load(dump({"DEFAULT": {"x": "1"}}, "ini"), "ini") == {"DEFAULT": {"x": "1"}}
    data = load("[common]\nx = 1\n[a]\n", "ini", default_section="common")
    assert data == {"common": {"x": "1"}, "a": {"x": "1"}}


@pytest.mark.parametrize("name", [".env", ".env.local", ".ENV", "prod.env"])
@pytest.mark.parametrize("mode", ["auto", "ini"])
def test_names_of_env_files(tmp_path: Path, name: str, mode: Any) -> None:
    path = tmp_path / name
    path.write_text("API_KEY=abc\nexport DB='x y'\n", encoding="utf-8")
    assert load_file(path, mode=mode) == {"API_KEY": "abc", "DB": "x y"}
    dump_file({"s": {"key": "value"}}, path, mode=mode, overwrite=True)
    assert load_file(path, mode=mode) == {"s": {"key": "value"}}


def test_known_suffix_after_env(tmp_path: Path) -> None:
    path = tmp_path / ".env.yaml"
    path.write_text("a: 1", encoding="utf-8")
    assert load_file(path) == {"a": 1}
    path = tmp_path / ".envrc"
    path.write_text("a", encoding="utf-8")
    with pytest.raises(ValueError, match="Could not determine format"):
        load_file(path)


def test_case_of_keys() -> None:
    text = "[Service]\nExecStart = /bin/x\n\n"
    assert load(text, "ini") == {"Service": {"execstart": "/bin/x"}}
    data = load(text, "ini", optionxform=str)
    assert data == {"Service": {"ExecStart": "/bin/x"}}
    assert dump(data, "ini") == text
    assert dump(data, "ini", optionxform=str.lower) == text.replace("ExecStart", "execstart")
    assert dump({"S": {"Key": 1, "key": 2}}, "ini") == "[S]\nKey = 1\nkey = 2\n\n"
    text = f"TopLevel = 1\n{text}"
    data = load(text, "ini", optionxform=str)
    assert data == {"TopLevel": "1", "Service": {"ExecStart": "/bin/x"}}
