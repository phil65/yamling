"""Tests for the location of YAML errors."""

import re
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
