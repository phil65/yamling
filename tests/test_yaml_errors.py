"""Tests for the location of YAML errors."""

import re
import sys
from typing import TYPE_CHECKING, Any

import pytest
import yaml

import configz


if TYPE_CHECKING:
    from pathlib import Path


def test_errors_keep_their_location(tmp_path: Path):
    """The error names the file and the position of the problem, also for inherited files."""
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: 1\nb: [1, 2\n")
    for name, target in {"child": "bad.yaml", "grandchild": "child.yaml"}.items():
        (tmp_path / f"{name}.yaml").write_text(f"INHERIT: {target}\n")

    def load_stream(path: Path) -> Any:
        with path.open() as file:
            return configz.load_yaml(file, resolve_inherit=True)

    def load_path(path: Path) -> Any:
        return configz.load_yaml_file(path, resolve_inherit=True)

    for load in (load_path, load_stream):
        for name in ("bad", "child", "grandchild"):
            with pytest.raises(configz.YAMLError) as exc_info:
                load(tmp_path / f"{name}.yaml")
            error = exc_info.value
            assert isinstance(error.original_error, yaml.MarkedYAMLError)
            assert error.original_error.problem_mark is not None
            assert error.original_error.problem_mark.line == 2  # noqa: PLR2004
            assert str(error.doc_path) == str(bad)
            # Long paths are wrapped, in the middle of a word if need be.
            text = re.sub(r"\x1b\[\d+m|\n", "", error.format())
            assert "bad.yaml:3:1" in text


def test_errors_in_included_files_name_that_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "part.yaml").write_text("a: 1\nb: [1, 2\n")
    main = tmp_path / "main.yaml"
    main.write_text("x: !include part.yaml\n")
    with pytest.raises(configz.YAMLError) as exc_info:
        configz.load_yaml_file(main, include_base_path=tmp_path)
    with_rich = exc_info.value.format()
    monkeypatch.setitem(sys.modules, "rich.console", None)
    for text in (with_rich, exc_info.value.format()):
        text = re.sub(r"\x1b\[\d+m|\n", "", text)
        assert "part.yaml:3:1" in text
        assert "main.yaml:3" not in text


@pytest.mark.parametrize(
    ("text", "line"),
    [("ok: true\nreleased: 2024-02-30", 1), ("x: !!int abc", 0)],
)
def test_invalid_scalar_values_are_parsing_errors_with_a_location(text: str, line: int) -> None:
    """Invalid scalar values follow the same public error path as YAML syntax errors."""
    with pytest.raises(configz.ParsingError) as exc_info:
        configz.load(text, "yaml")

    yaml_error = exc_info.value.original_error
    assert isinstance(yaml_error, configz.YAMLError)
    source_error = yaml_error.original_error
    assert isinstance(source_error, yaml.constructor.ConstructorError)
    assert source_error.problem_mark is not None
    assert source_error.problem_mark.line == line


@pytest.mark.parametrize("text", ["x: !ENV RELEASED", "x: !ENV ${MISSING:2024-02-30}"])
def test_invalid_env_values_have_a_location(text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELEASED", "2024-02-30")
    monkeypatch.delenv("MISSING", raising=False)
    with pytest.raises(configz.YAMLError) as exc_info:
        configz.load_yaml(text)
    assert "day 30" in exc_info.value.format()
    assert isinstance(exc_info.value.original_error, yaml.MarkedYAMLError)
    assert exc_info.value.original_error.problem_mark is not None


def test_errors_of_tag_handlers_are_not_changed() -> None:
    """Callers get the exception of their own handler, for scalars as for mappings."""

    def fail(data: Any) -> None:
        msg = "port out of range"
        raise ValueError(msg)

    parser = configz.YAMLParser()
    parser.register_handler("port", fail)
    for text in ("x: !port 99999", "x: !port {number: 99999}"):
        with pytest.raises(ValueError, match="port out of range"):
            parser.load_yaml(text)


def test_string_error_marks_use_document_lines():
    pytest.importorskip("rich")
    source = "a: 1\nb: 2\nc: 3\nd: 4\ne: [unclosed\nf: 6\n"
    with pytest.raises(configz.YAMLError) as exc_info:
        configz.load_yaml(source, mode=yaml.SafeLoader)
    text = re.sub(r"\x1b\[[\d;]*m", "", exc_info.value.format())
    assert "--> <string>:5:4" in text
    assert "--> <string>:6:2" in text
    assert "╭╴5 │ e: [unclosed\n│   │    ↑" in text
    assert "╭╴6 │ f: 6\n│   │  ↑" in text
