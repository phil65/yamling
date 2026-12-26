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


ENV_VALUES = ["", "abc", "a b", " a ", "a#b", "a #b", "a=b", "ü", "100%", "$HOME `x`"]
QUOTED_ENV_VALUES = ["'", '"', 'it\'s a "x" ', "a\\nb", "a\nb", "it's\n", "\\'\r\n\t"]


@pytest.mark.parametrize("value", [*ENV_VALUES, *QUOTED_ENV_VALUES])
def test_env_files_can_be_saved(tmp_path: Path, value: str) -> None:
    path = tmp_path / ".env"
    data = {"First": "1", "NAME": value, "a.b": "x"}
    dump_file(data, path)
    assert load_file(path) == data


def test_env_file_syntax(tmp_path: Path) -> None:
    path = tmp_path / "prod.env"
    dump_file({"A": 1, "B": "x y$Z", "C": "it's\n", "D": None}, path, skip_none=True)
    assert path.read_text(encoding="utf-8") == "A=1\nB='x y$Z'\nC=\"it's\\n\"\n"
    for data in ({"a b": 1}, {"#a": 1}, {";a": 1}, {"[a": "b]"}, {"": 1}, {"a": 1, "s": {}}):
        with pytest.raises(DumpingError):
            dump_file(data, path, overwrite=True)
    assert load_file(path) == {"A": "1", "B": "x y$Z", "C": "it's\n"}


@pytest.mark.parametrize("name", ["a.conf", "a.ini", "a.properties"])
def test_files_without_sections_can_be_saved(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    data: dict[str, Any] = {"port": "1", "host.name": "x y", "url": "https://x.y/?a=b"}
    dump_file(data, path)
    assert load_file(path) == data
    dump_file({"Name": 1}, path, overwrite=True)
    assert path.read_text(encoding="utf-8") == "Name = 1\n\n"
    for key in ("#a", ";a", "[a]", "a=b", "a:b", "", " #a", " a", "a\nb"):
        with pytest.raises(DumpingError):
            dump_file({key: 1}, path, overwrite=True)
    with pytest.raises(DumpingError):
        dump_file([1], path, overwrite=True)


def test_keys_before_the_first_section(tmp_path: Path) -> None:
    path = tmp_path / "a.conf"
    path.write_text("a = 1\n[s]\nb = 2\n", encoding="utf-8")
    data = load_file(path)
    assert data == {"a": "1", "s": {"b": "2"}}
    dump_file({"s": data["s"], "a": 1}, path, overwrite=True)
    assert load_file(path) == data


def test_keys_before_the_default_section(tmp_path: Path) -> None:
    path = tmp_path / "a.conf"
    text = "a = 1\nx = 1\n\n[DEFAULT]\na = 1\nd = 2\n\n[s]\nb = 3\n\n"
    path.write_text(text, encoding="utf-8")
    data = load_file(path)
    defaults = {"a": "1", "d": "2"}
    assert data == {"a": "1", "x": "1", "DEFAULT": defaults, "s": {**defaults, "b": "3"}}
    dump_file({"DEFAULT": defaults, "s": {"b": 3}, "a": 1, "x": 1}, path, overwrite=True)
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("key", ["", "#a", ";a", " a", "a\nb"])
def test_keys_in_sections_which_would_get_lost(key: str) -> None:
    with pytest.raises(DumpingError):
        dump({"s": {"a": 1, key: 2}}, "ini")


def test_comment_prefixes_can_be_changed() -> None:
    options: dict[str, Any] = {"comment_prefixes": (";",)}
    text = dump({"s": {"#a": 1}}, "ini", **options)
    assert load(text, "ini", **options) == {"s": {"#a": "1"}}
