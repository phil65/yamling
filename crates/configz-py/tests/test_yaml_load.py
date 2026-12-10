import io
import os
from typing import TYPE_CHECKING

import configz
import pytest

if TYPE_CHECKING:
    import pathlib


def test_basic_load() -> None:
    assert configz.load_yaml("foo: bar") == {"foo": "bar"}
    assert configz.load_yaml("[1, 2, 3]") == [1, 2, 3]
    assert configz.load_yaml("42") == 42


def test_load_modes() -> None:
    yaml_str = "!!python/name:os.system"
    with pytest.raises(configz.YAMLError):  # Now catches YAMLError
        configz.load_yaml(yaml_str, mode="safe")
    assert configz.load_yaml(yaml_str, mode="unsafe") is os.system


def test_env_tag() -> None:
    os.environ["TEST_VAR"] = "42"
    assert configz.load_yaml("!ENV TEST_VAR") == 42
    assert configz.load_yaml("!ENV [NONEXISTENT]") is None
    assert configz.load_yaml("!ENV [NONEXISTENT, 'default']") == "default"


@pytest.fixture
def temp_yaml_file(tmp_path: pathlib.Path) -> pathlib.Path:
    content = "test: value"
    file_path = tmp_path / "test.yaml"
    file_path.write_text(content)
    return file_path


def test_include_constructor(temp_yaml_file: pathlib.Path) -> None:
    yaml_str = f"!include {temp_yaml_file!s}"
    result = configz.load_yaml(yaml_str)
    assert result == {"test": "value"}


def test_invalid_yaml() -> None:
    with pytest.raises(configz.YAMLError):
        configz.load_yaml("{invalid: yaml: content")


def test_empty_yaml() -> None:
    assert configz.load_yaml("") is None
    assert configz.load_yaml("   ") is None


def test_disabled_tags_are_unknown(temp_yaml_file: pathlib.Path) -> None:
    """With `enable_include` / `enable_env` off the tags are unknown (configz 3:
    the loader had no constructor for them)."""
    with pytest.raises(configz.YAMLError, match="could not determine a constructor"):
        configz.load_yaml(f"!include {temp_yaml_file!s}", enable_include=False)
    with pytest.raises(configz.YAMLError, match="could not determine a constructor"):
        configz.load_yaml("!ENV TEST_VAR", enable_env=False)


def test_load_yaml_with_include(tmp_path: pathlib.Path) -> None:
    """Test load_yaml with include path."""
    include_file = tmp_path / "include.yaml"
    include_file.write_text("included: true")

    yaml_str = f"!include {include_file!s}"
    result = configz.load_yaml(yaml_str, include_base_path=tmp_path)
    assert result == {"included": True}


def test_load_yaml_with_modes() -> None:
    """Test load_yaml with different modes."""
    yaml_str = "!!python/name:os.system"
    with pytest.raises(configz.YAMLError):  # Now catches YAMLError
        configz.load_yaml(yaml_str, mode="safe")

    assert configz.load_yaml(yaml_str, mode="unsafe") is os.system


def test_load_yaml_accepts_textio() -> None:
    # Test data
    yaml_content = """
    key1: value1
    key2: value2
    """

    # Create a StringIO object (TextIO wrapper)
    text_io = io.StringIO(yaml_content)
    assert configz.load_yaml(text_io)


if __name__ == "__main__":
    pytest.main([__file__])
