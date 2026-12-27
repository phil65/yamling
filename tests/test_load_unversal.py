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
    with pytest.raises(ParsingError):  # more digits than Python converts
        load("a = " + "1" * 5000, "toml")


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


def test_load_file_jsonc_with_comments_and_trailing_commas(tmp_path: Path) -> None:
    content = """
    // leading comment
    {
        "a": 1, // inline comment
        /* multi-line
           block comment */
        "b": 2,
        "url": "https://example.com//path/*not-a-comment*/",
        "escaped": "quote \\" // still string",
        "items": [1, 2, ],
    }
    """
    path = tmp_path / "settings.jsonc"
    path.write_text(content, encoding="utf-8")
    assert load_file(path) == {
        "a": 1,
        "b": 2,
        "url": "https://example.com//path/*not-a-comment*/",
        "escaped": 'quote " // still string',
        "items": [1, 2],
    }

    bad = tmp_path / "bad.jsonc"
    bad.write_text('{"a": /* unterminated', encoding="utf-8")
    with pytest.raises(ParsingError):
        load_file(bad)

    strict_json = tmp_path / "strict.json"
    strict_json.write_text('{"a": 1, // comment\n"b": 2}', encoding="utf-8")
    with pytest.raises(ParsingError):
        load_file(strict_json)


def test_load_file_sectionless_env_properties_conf(tmp_path: Path) -> None:
    env_file = tmp_path / "app.env"
    env_file.write_text("# comment\nA=1\nB=2\nURL=https://example.com:8080/x\n", encoding="utf-8")
    assert load_file(env_file) == {"A": "1", "B": "2", "URL": "https://example.com:8080/x"}

    sectioned_env = tmp_path / "sectioned.env"
    sectioned_env.write_text("[section1]\nkey1 = value1\n", encoding="utf-8")
    assert load_file(sectioned_env) == {"section1": {"key1": "value1"}}

    props_file = tmp_path / "app.properties"
    props_file.write_text(
        "! bang comment\n# hash comment\napp.Name=MyApp\napp.port: 8080\n",
        encoding="utf-8",
    )
    assert load_file(props_file) == {"app.Name": "MyApp", "app.port": "8080"}

    conf_file = tmp_path / "app.conf"
    conf_file.write_text("host = localhost\nport = 8080\n", encoding="utf-8")
    assert load_file(conf_file) == {"host": "localhost", "port": "8080"}

    mixed_conf = tmp_path / "mixed.conf"
    mixed_conf.write_text("global_key = 1\n[sec]\nk = v\n", encoding="utf-8")
    assert load_file(mixed_conf) == {"global_key": "1", "sec": {"k": "v"}}

    invalid_env = tmp_path / "invalid.env"
    invalid_env.write_text("not a valid assignment\n", encoding="utf-8")
    with pytest.raises(ParsingError):
        load_file(invalid_env)


@pytest.mark.parametrize("ext", ["env", "properties", "conf"])
def test_load_file_with_sections_is_the_same_for_all_extensions(tmp_path: Path, ext: str) -> None:
    path = tmp_path / f"app.{ext}"
    path.write_text("[Server]\nHost = x\nPort: 80\n", encoding="utf-8")
    assert load_file(path) == {"Server": {"host": "x", "port": "80"}}


def test_load_file_env_syntax(tmp_path: Path) -> None:
    content = """\
# comment
export TOKEN=abc
QUOTED="a b # c"  # comment
SINGLE='it\\n'
ESCAPED="say \\"hi\\"\\n"
INLINE=1 # comment
HASH=a#b
EMPTY=
NOTHING= # comment
JSON={"a": 1}
  INDENTED=1
KEY="-----BEGIN
abc=
-----END"
TOKEN=last
"""
    path = tmp_path / ".env.env"
    path.write_text(content, encoding="utf-8")
    assert load_file(path) == {
        "TOKEN": "last",
        "QUOTED": "a b # c",
        "SINGLE": "it\\n",
        "ESCAPED": 'say "hi"\n',
        "INLINE": "1",
        "HASH": "a#b",
        "EMPTY": "",
        "NOTHING": "",
        "JSON": '{"a": 1}',
        "INDENTED": "1",
        "KEY": "-----BEGIN\nabc=\n-----END",
    }


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("a.env", "A=1\nB\n", "line 2 is not"),
        ("a.env", "A=1\nB='x\nC=1\n", "line 2 is not closed"),
        ("a.env", "A='x' y\n", "line 1"),
        ("a.conf", "a=1\nnope\n", r"\[line +2\]"),
        ("a.conf", "a=1\n[a]\nb=2\n", "both a key and a section"),
    ],
)
def test_load_file_sectionless_errors(
    tmp_path: Path, name: str, content: str, message: str
) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ParsingError, match=message):
        load_file(path)


def test_load_file_properties_last_key_counts(tmp_path: Path) -> None:
    path = tmp_path / "a.properties"
    path.write_text("a=1\na=2\n", encoding="utf-8")
    assert load_file(path) == {"a": "2"}


@pytest.mark.parametrize("content", ["[,]", "{,}", "[ /* c */ , ]", '{"a": [\n,]}', "[1,,]"])
def test_load_file_jsonc_comma_without_a_value(tmp_path: Path, content: str) -> None:
    path = tmp_path / "a.jsonc"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ParsingError):
        load_file(path)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_load_env_value_with_several_lines(newline: str) -> None:
    text = newline.join(['MSG="a  ', "b  ", 'c"  ', "NEXT=1  ", ""])
    assert load(text, "ini", flat_format=".env") == {"MSG": "a  \nb  \nc", "NEXT": "1"}


@pytest.mark.parametrize("content", ["/* " * 60_000, '"' + '\\"' * 60_000, "[1] /*/"])
def test_load_file_jsonc_not_closed(tmp_path: Path, content: str) -> None:
    path = tmp_path / "a.jsonc"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ParsingError):  # and not after minutes
        load_file(path)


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
