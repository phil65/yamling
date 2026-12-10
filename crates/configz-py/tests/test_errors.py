"""Error attributes, error mapping, and exceptions from callbacks passing through."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import configz
import minijinja
import pytest
from configz import _configz  # ruff: ignore[import-private-name]

if TYPE_CHECKING:
    from pathlib import Path


class CallbackError(Exception):
    pass


def test_yaml_error_attributes() -> None:
    with pytest.raises(configz.YAMLError) as info:
        configz.load_yaml("a: 1\nb: [x\nc: 3\n")
    e = info.value
    assert isinstance(e, configz.ParsingError)
    assert e.line is not None
    assert e.column is not None
    assert e.snippet
    assert "^" in e.snippet
    assert e.doc_path is None
    assert f":{e.line}:{e.column}" in str(e)
    plain = e.format(use_color=False)
    assert plain.startswith("YAML Error at <string>:")
    assert e.message in plain
    assert "^" in plain
    assert e.format()  # rich (installed in the dev group) or plain


def test_yaml_error_in_file_names_the_file(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("ok: 1\nbad: [\n")
    with pytest.raises(configz.YAMLError) as info:
        configz.load_yaml_file(path)
    assert str(info.value.doc_path) == str(path)
    assert info.value.line is not None


def test_error_in_included_document_points_there(tmp_path: Path) -> None:
    (tmp_path / "inner.json").write_text('{"a": }')
    with pytest.raises(configz.JsonLoadError) as info:
        configz.load_yaml(f"x: !include {tmp_path / 'inner.json'}")
    assert str(info.value.doc_path).endswith("inner.json")
    assert info.value.line == 1


def test_render_writes_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(configz.YAMLError) as info:
        configz.load_yaml("a: [")
    info.value.render()
    assert "YAML Error" in capsys.readouterr().err


def test_json_and_toml_errors() -> None:
    with pytest.raises(configz.JsonLoadError) as json_info:
        configz.load_json('{"a": 1,\n "b": }')
    assert json_info.value.line == 2
    assert isinstance(json_info.value, configz.ParsingError)
    with pytest.raises(configz.TomlLoadError) as toml_info:
        configz.load_toml("a = 1\nb = \n")
    assert toml_info.value.line == 2
    assert toml_info.value.format(use_color=False).startswith("TOML Parse Error")


def test_unknown_tag_points_at_node() -> None:
    with pytest.raises(configz.YAMLError, match="could not determine a constructor") as info:
        configz.load_yaml("a: 1\nb: !nope x\n")
    assert info.value.line == 2


def test_unhashable_key() -> None:
    with pytest.raises(configz.YAMLError, match="unhashable"):
        configz.load_yaml("? {a: 1}\n: v")


def test_cycle_is_a_recursion_error(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text("b: !include b.yaml")
    (tmp_path / "b.yaml").write_text("a: !include a.yaml")
    with pytest.raises(RecursionError) as info:
        configz.load_yaml_file(tmp_path / "a.yaml")
    assert isinstance(info.value, configz.CycleError)
    assert info.value.chain[0] == info.value.chain[-1]


def test_dump_errors() -> None:
    with pytest.raises(configz.JsonDumpError):
        configz.dump_json({"a": object()})
    with pytest.raises(configz.TomlDumpError):
        configz.dump_toml([1, 2])
    with pytest.raises(configz.DumpingError, match="64 bits"):
        configz.dump_yaml({"a": 2**64})


def test_renderer_exception_passes_through_unchanged() -> None:
    env = minijinja.Environment()
    with pytest.raises(minijinja.TemplateError):
        configz.load_yaml("a: '{{ invalid'", resolve_strings=True, jinja_env=env)

    class Env:
        @staticmethod
        def render_str(source: str, **_: Any) -> str:
            raise CallbackError(source)

    with pytest.raises(CallbackError, match="hello"):
        configz.load_yaml("a: hello", resolve_strings=True, jinja_env=Env())  # ty: ignore[invalid-argument-type]


def test_reader_exception_passes_through_unchanged() -> None:
    error = CallbackError("from the reader")

    def reader(location: str) -> str:
        raise error

    with pytest.raises(CallbackError) as info:
        _configz.load_file("memory://x/a.yaml", reader=reader)
    assert info.value is error

    def missing(location: str) -> str:
        raise FileNotFoundError(location)

    with pytest.raises(FileNotFoundError, match=r"memory://x/b\.yaml"):
        _configz.load("v: !include b.yaml", location="memory://x/a.yaml", reader=missing)


def test_tag_handler_exception_passes_through_unchanged() -> None:
    parser = configz.YAMLParser()

    @parser.register("boom")
    def boom(data: Any) -> Any:
        raise CallbackError(data)

    with pytest.raises(CallbackError, match="payload"):
        parser.load_yaml("a: !boom payload")


def test_native_tag_handler_and_not_implemented() -> None:
    calls: list[tuple[str, Any]] = []

    def handler(tag: str, value: Any) -> Any:
        calls.append((tag, value))
        return NotImplemented if tag == "!no" else f"{tag}:{value}"

    assert _configz.load("a: !x {k: [1]}", tag_handler=handler) == {"a": "!x:{'k': [1]}"}
    assert calls == [("!x", {"k": [1]})]
    with pytest.raises(_configz.ConfigzError) as info:
        _configz.load("a: !no 1", tag_handler=handler)
    assert info.value.kind == "tag"
    assert info.value.tag == "!no"


def test_missing_local_file() -> None:
    with pytest.raises(FileNotFoundError) as info:
        configz.load_yaml_file("/nonexistent/configz/file.yaml")
    assert info.value.filename == "/nonexistent/configz/file.yaml"


def test_variables_must_be_plain_data() -> None:
    with pytest.raises(TypeError, match="variables"):
        configz.load_yaml("a: !var x", variables={"x": object()})
    assert configz.load_yaml("a: !var x", variables={"x": (1, 2)}) == {"a": [1, 2]}
    with pytest.raises(configz.YAMLError, match="missing variable"):
        configz.load_yaml("a: !var y", variables={"x": 1})
