# test_load_universal.py
from pathlib import Path

import pytest

from configz.exceptions import ParsingError
from configz.load_universal import load, load_file


# Test Constants
VALID_YAML = """
key: value
nested:
  inner: data
list:
  - item1
  - item2
"""

VALID_TOML = """
key = "value"
nested = { inner = "data" }
list = ["item1", "item2"]
"""


VALID_JSON = """
{
    "key": "value",
    "nested": {
        "inner": "data"
    },
    "list": ["item1", "item2"]
}
"""

VALID_INI = """
[section1]
key = value
key2 = value2

[section2]
other = data
"""

INVALID_YAML = "key: [invalid:"
INVALID_TOML = "key = invalid["
INVALID_JSON = "{invalid json"
INVALID_INI = "invalid ini"

EXPECTED_DATA = {"key": "value", "nested": {"inner": "data"}, "list": ["item1", "item2"]}

TEMP_DIR = "test_files"


# Fixtures
@pytest.fixture
def setup_temp_files(tmp_path: Path) -> Path:
    """Create temporary test files with different formats."""
    test_dir = tmp_path / TEMP_DIR
    test_dir.mkdir()

    # Create valid files
    (test_dir / "test.yaml").write_text(VALID_YAML)
    (test_dir / "test.yml").write_text(VALID_YAML)
    (test_dir / "test.toml").write_text(VALID_TOML)
    (test_dir / "test.json").write_text(VALID_JSON)
    (test_dir / "test.ini").write_text(VALID_INI)

    # Create invalid files
    (test_dir / "invalid.yaml").write_text(INVALID_YAML)
    (test_dir / "invalid.toml").write_text(INVALID_TOML)
    (test_dir / "invalid.json").write_text(INVALID_JSON)
    (test_dir / "invalid.ini").write_text(INVALID_INI)

    return test_dir


# Test load() function
def test_load_valid_yaml():
    result = load(VALID_YAML, "yaml")
    assert result == EXPECTED_DATA


def test_load_valid_toml():
    result = load(VALID_TOML, "toml")
    assert result == EXPECTED_DATA


def test_load_valid_json():
    result = load(VALID_JSON, "json")
    assert result == EXPECTED_DATA


def test_load_valid_ini():
    result = load(VALID_INI, "ini")
    assert isinstance(result, dict)
    assert "section1" in result
    assert "section2" in result
    assert result["section1"]["key"] == "value"


def test_load_invalid_yaml():
    with pytest.raises(ParsingError):
        load(INVALID_YAML, "yaml")


def test_load_invalid_toml():
    with pytest.raises(ParsingError):
        load(INVALID_TOML, "toml")


def test_load_invalid_json():
    with pytest.raises(ParsingError):
        load(INVALID_JSON, "json")


def test_load_invalid_ini():
    with pytest.raises(ParsingError):
        load(INVALID_INI, "ini")


def test_load_unsupported_format():
    with pytest.raises(ValueError, match="Unsupported format"):
        load(VALID_YAML, "unsupported")  # type: ignore


# Test load_file() function
def test_load_file_yaml(setup_temp_files: Path):
    result = load_file(setup_temp_files / "test.yaml")
    assert result == EXPECTED_DATA


def test_load_file_yml(setup_temp_files: Path):
    result = load_file(setup_temp_files / "test.yml")
    assert result == EXPECTED_DATA


def test_load_file_toml(setup_temp_files: Path):
    result = load_file(setup_temp_files / "test.toml")
    assert result == EXPECTED_DATA


def test_load_file_json(setup_temp_files: Path):
    result = load_file(setup_temp_files / "test.json")
    assert result == EXPECTED_DATA


def test_load_file_ini(setup_temp_files: Path):
    result = load_file(setup_temp_files / "test.ini")
    assert isinstance(result, dict)
    assert "section1" in result
    assert "section2" in result


def test_load_file_explicit_format(setup_temp_files: Path):
    result = load_file(setup_temp_files / "test.yaml", mode="yaml")
    assert result == EXPECTED_DATA


def test_load_file_nonexistent():
    with pytest.raises(FileNotFoundError):
        load_file("nonexistent.yaml")


def test_load_file_invalid_extension():
    with pytest.raises(ValueError, match="Could not determine format"):
        load_file("test.invalid")


def test_load_file_invalid_explicit_format():
    with pytest.raises(ValueError, match="Unsupported format"):
        load_file("test.yaml", mode="invalid")  # type: ignore


def test_load_file_invalid_content(setup_temp_files: Path):
    with pytest.raises(ParsingError):
        load_file(setup_temp_files / "invalid.yaml")


# Test edge cases
def test_load_empty_string():
    assert load("", "yaml") is None  # YAML treats empty string as None
    assert load("", "toml") == {}


def test_load_whitespace_only():
    assert load("   \n   ", "yaml") is None  # YAML treats whitespace as None
    assert load("   \n   ", "toml") == {}


def test_load_null_characters():
    with pytest.raises(ParsingError):
        load("key: value\0", "yaml")


# Test with various path types
def test_load_file_with_different_path_types(setup_temp_files: Path):
    # Test with string path
    result1 = load_file(str(setup_temp_files / "test.yaml"))
    assert result1 == EXPECTED_DATA

    # Test with Path object
    result2 = load_file(Path(setup_temp_files / "test.yaml"))
    assert result2 == EXPECTED_DATA


def test_env_var_with_empty_default(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CONFIGZ_UNSET", raising=False)
    monkeypatch.setenv("CONFIGZ_SET", "yes")
    text = 'a: "x{env:CONFIGZ_UNSET:}y"\nb: "{env:CONFIGZ_UNSET}"\nc: "{env:CONFIGZ_SET:no}"\n'
    data = load(text, "yaml", resolve_env_vars=True)
    assert data == {"a": "xy", "b": "{env:CONFIGZ_UNSET}", "c": "yes"}


def test_load_file_inherit_resolves_env_vars_of_parents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CONFIGZ_URL", "https://example.org")
    (tmp_path / "base.yml").write_text('url: "{env:CONFIGZ_URL}"\nport: 80\n')
    (tmp_path / "child.yml").write_text("INHERIT: base.yml\nname: child\n")
    data = load_file(tmp_path / "child.yml", resolve_env_vars=True)
    assert data == {"name": "child", "url": "https://example.org", "port": 80}


def test_load_file_verifies_type_after_inheritance(tmp_path: Path):
    from typing import TypedDict

    class Config(TypedDict):
        name: str
        port: int

    (tmp_path / "base.yml").write_text("port: 80\n")
    (tmp_path / "child.yml").write_text("INHERIT: base.yml\nname: child\n")
    assert load_file(tmp_path / "child.yml", verify_type=Config) == {"name": "child", "port": 80}
    (tmp_path / "base.yml").write_text("port: not a number\n")
    with pytest.raises(TypeError, match="port"):
        load_file(tmp_path / "child.yml", verify_type=Config)


def test_load_file_inherit_with_dates(tmp_path: Path):
    import datetime as dt

    (tmp_path / "base.yml").write_text("name: base\n")
    (tmp_path / "child.yml").write_text("INHERIT: base.yml\nreleased: 2024-01-02\n")
    data = load_file(tmp_path / "child.yml")
    assert data == {"name": "base", "released": dt.date(2024, 1, 2)}


@pytest.mark.parametrize(
    ("ext", "body"),
    [("json", '{"a": 1}'), ("toml", "a = 1"), ("yaml", "a: 1"), ("ini", "[a]\nb = 1")],
)
def test_load_file_with_byte_order_mark(tmp_path: Path, ext: str, body: str):
    path = tmp_path / f"config.{ext}"
    path.write_text(body, encoding="utf-8-sig")
    assert load_file(path) == load(body, ext)  # type: ignore[arg-type]


def test_invalid_toon_array_length() -> None:
    with pytest.raises(ParsingError):
        load("items[2]: one", "toon")


def test_load_file_preserves_isolated_filesystem():
    import fsspec
    from upath import UPath
    from upathtools.filesystems.isolated_memory_fs import IsolatedMemoryFileSystem

    fsspec.register_implementation("memiso", IsolatedMemoryFileSystem)
    path = UPath("memiso://test/config.yaml")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("a: 1\n")
    assert load_file(path) == {"a": 1}
