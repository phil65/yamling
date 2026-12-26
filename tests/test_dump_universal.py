import json
import tomllib
from typing import TYPE_CHECKING

import pytest
import yaml

from configz.dump_universal import dump, dump_file
from configz.exceptions import DumpingError


if TYPE_CHECKING:
    from pathlib import Path


# Constants
SAMPLE_DICT = {"key": "value", "nested": {"inner": "content"}}
SAMPLE_LIST = [1, 2, 3, {"key": "value"}]
SAMPLE_INI_DICT = {"section1": {"key1": "value1"}, "section2": {"key2": "value2"}}
INVALID_INI_DICT = {"not_nested": "invalid"}
NESTED_DICT = {"level1": {"level2": {"level3": "value"}}}
SPECIAL_CHARS_DICT = {"special": "!@#$%^&*()"}
UNICODE_DICT = {"unicode": "こんにちは"}
EMPTY_DICT: dict[str, str] = {}
LARGE_DICT = {str(i): i for i in range(1000)}

# File extension mappings for testing
EXTENSION_TEST_CASES = [
    (".yaml", "yaml"),
    (".yml", "yaml"),
    (".toml", "toml"),
    (".tml", "toml"),
    (".json", "json"),
    (".jsonc", "json"),
    (".ini", "ini"),
    (".cfg", "ini"),
    (".conf", "ini"),
    (".config", "ini"),
    (".properties", "ini"),
    (".cnf", "ini"),
    (".env", "ini"),
]


@pytest.fixture
def temp_file(tmp_path) -> Path:
    """Fixture that provides a temporary file path."""
    return tmp_path / "test_file"


def test_dump_yaml_basic():
    result = dump(SAMPLE_DICT, "yaml")
    assert yaml.safe_load(result) == SAMPLE_DICT


def test_dump_yaml_list():
    result = dump(SAMPLE_LIST, "yaml")
    assert yaml.safe_load(result) == SAMPLE_LIST


def test_dump_yaml_nested():
    result = dump(NESTED_DICT, "yaml")
    assert yaml.safe_load(result) == NESTED_DICT


def test_dump_toml_basic():
    result = dump(SAMPLE_DICT, "toml")
    assert tomllib.loads(result) == SAMPLE_DICT


def test_dump_json_basic():
    result = dump(SAMPLE_DICT, "json")
    assert json.loads(result) == SAMPLE_DICT


def test_dump_ini_basic():
    result = dump(SAMPLE_INI_DICT, "ini")
    assert "[section1]" in result
    assert "key1 = value1" in result
    assert "[section2]" in result
    assert "key2 = value2" in result


def test_dump_ini_invalid_structure():
    with pytest.raises(DumpingError, match="INI format requires dict of dicts structure"):
        dump(INVALID_INI_DICT, "ini")


def test_dump_unsupported_format():
    with pytest.raises(ValueError, match="Unsupported format: invalid"):
        dump(SAMPLE_DICT, "invalid")  # type: ignore


def test_dump_special_characters():
    for format_type in ["yaml", "json", "toml"]:
        result = dump(SPECIAL_CHARS_DICT, format_type)  # type: ignore
        assert "!@#$%^&*()" in result


def test_dump_unicode():
    for format_type in ["yaml", "json", "toml"]:
        result = dump(UNICODE_DICT, format_type)  # type: ignore
        # Check if the value is present either as Unicode or encoded
        assert "こんにちは" in result or "\\u3053\\u3093\\u306B\\u3061\\u306F" in result


def test_dump_empty_dict():
    for format_type in ["yaml", "json", "toml"]:
        result = dump(EMPTY_DICT, format_type)  # type: ignore
        # Different formats might represent empty dict differently
        assert result.strip() in ["{}", "{}\\n", ""]


def test_dump_large_dict():
    for format_type in ["yaml", "json", "toml"]:
        result = dump(LARGE_DICT, format_type)  # type: ignore
        assert result


@pytest.mark.parametrize(("extension", "expected_format"), EXTENSION_TEST_CASES)
def test_dump_file_auto_detection(temp_file: Path, extension: str, expected_format: str):
    file_path = temp_file.with_suffix(extension)
    test_data = SAMPLE_INI_DICT if expected_format == "ini" else SAMPLE_DICT
    dump_file(test_data, file_path)
    assert file_path.exists()
    content = file_path.read_text("utf-8")
    assert content.strip()


def test_dump_file_unknown_extension(temp_file: Path):
    file_path = temp_file.with_suffix(".unknown")
    with pytest.raises(ValueError, match="Could not determine format"):
        dump_file(SAMPLE_DICT, file_path)


def test_dump_file_explicit_format(temp_file: Path):
    file_path = temp_file.with_suffix(".txt")
    dump_file(SAMPLE_DICT, file_path, mode="json")
    content = file_path.read_text("utf-8")
    assert json.loads(content) == SAMPLE_DICT


def test_dump_file_permission_error(tmp_path: Path):
    test_file = tmp_path / "test.yaml"
    test_file.touch(mode=0o000)  # Create file with no permissions
    try:
        with pytest.raises(DumpingError, match="Failed to write file"):
            dump_file(SAMPLE_DICT, test_file, overwrite=True)
    finally:
        test_file.chmod(0o666)  # Reset permissions for cleanup


def test_dump_file_directory_not_exists(tmp_path):
    # Try to write to a directory that doesn't exist
    nonexistent_dir = tmp_path / "does_not_exist"
    target_path = nonexistent_dir / "file.yaml"

    with pytest.raises(DumpingError, match="Directory does not exist"):
        dump_file(SAMPLE_DICT, target_path)


@pytest.mark.parametrize("format_type", ["yaml", "json", "toml", "ini"])
def test_dump_file_with_kwargs(format_type: str, tmp_path: Path):
    test_file = tmp_path / f"test.{format_type}"
    if format_type == "json":
        dump_file(SAMPLE_DICT, test_file)
    elif format_type == "yaml":
        dump_file(SAMPLE_DICT, test_file, default_flow_style=False)
    elif format_type == "ini":
        dump_file(SAMPLE_INI_DICT, test_file, default_section="DEFAULT")
    else:
        dump_file(SAMPLE_DICT, test_file)
    assert test_file.exists()


def test_dump_invalid_data():
    class UnserializableObject:
        pass

    with pytest.raises(DumpingError):
        dump(UnserializableObject(), "json")


def test_dump_file_with_path_object(temp_file: Path):
    file_path = temp_file.with_suffix(".yaml")
    dump_file(SAMPLE_DICT, file_path)
    assert file_path.exists()
    assert yaml.safe_load(file_path.read_text("utf-8")) == SAMPLE_DICT


def test_dump_nested_lists():
    nested_list = [[1, 2], [3, 4], {"key": [5, 6]}]
    # Test only YAML and JSON which support top-level lists
    for format_type in ["yaml", "json"]:
        result = dump(nested_list, format_type)  # type: ignore
        assert result

    # For TOML, wrap the list in a dictionary
    result = dump({"array": nested_list}, "toml")
    assert result


def test_dump_file_writes_utf8_regardless_of_locale(tmp_path: Path) -> None:
    """Files are read as UTF-8, so they must be written as UTF-8 (not the locale encoding)."""
    import os
    import subprocess
    import sys

    target = tmp_path / "out.yaml"
    code = (
        "import sys, configz; from configz.yaml_tools.yaml_dumpers import dump_yaml_file;"
        "data = {'name': '\\u00dcber'};"
        "configz.dump_file(data, sys.argv[1], allow_unicode=True);"
        "dump_yaml_file(sys.argv[2], data, allow_unicode=True)"
    )
    other = tmp_path / "other.yaml"
    # POSIX: an ASCII locale; Windows: the ANSI code page (cp1252 on CI) is the default
    env = {**os.environ, "LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0"}
    subprocess.run(
        [sys.executable, "-X", "utf8=0", "-c", code, str(target), str(other)],
        check=True,
        env=env,
    )
    assert target.read_text("utf-8") == other.read_text("utf-8") == "name: Über\n"


@pytest.mark.parametrize("backend", ["pydantic", "msgspec", "stdlib"])
def test_dump_json_naive_datetime_error_type(backend: str) -> None:
    """Backends that refuse naive datetimes raise the documented JsonDumpError."""
    import datetime as dt

    from configz.json_tools import JsonDumpError, dump_json

    if backend != "stdlib":
        pytest.importorskip("pydantic_core" if backend == "pydantic" else backend)
    with pytest.raises(JsonDumpError):
        dump_json({"t": dt.datetime(2024, 1, 1)}, backend=backend)  # type: ignore[arg-type]


def test_dump_json_indent_override():
    """An explicit indent kwarg must override the JSON default instead of clashing."""
    assert dump({"a": 1}, "json", indent=False) == '{"a":1}'


def test_toon_round_trip() -> None:
    from configz import load

    assert load(dump(SAMPLE_DICT, "toon"), "toon") == SAMPLE_DICT


def test_toon_non_dict() -> None:
    with pytest.raises(DumpingError):
        dump(SAMPLE_LIST, "toon")


def test_toon_invalid_indent() -> None:
    with pytest.raises(DumpingError):
        dump(SAMPLE_DICT, "toon", options={"indent": 0})


JSON_BACKENDS = ("orjson", "pydantic", "msgspec", "stdlib")


def test_dump_json_field_types() -> None:
    """All backends write the common field types of models and dataclasses, like pydantic does."""
    import dataclasses
    import datetime as dt
    import enum
    import pathlib

    import pydantic

    class Color(enum.Enum):
        RED = "red"

    class Model(pydantic.BaseModel):
        path: pathlib.PurePosixPath = pathlib.PurePosixPath("/x")
        tags: set[int] = {1}
        secret: pydantic.SecretStr = pydantic.SecretStr("hunter2")
        color: Color = Color.RED
        day: dt.date = dt.date(2024, 1, 2)
        when: dt.datetime = dt.datetime(2024, 1, 2, tzinfo=dt.UTC)

    @dataclasses.dataclass
    class Config:
        path: pathlib.PurePosixPath
        models: list[Model]

    expected = {
        "path": "/x",
        "tags": [1],
        "secret": "**********",
        "color": "red",
        "day": "2024-01-02",
    }
    for backend in JSON_BACKENDS:
        data = json.loads(dump(Model(), "json", backend=backend))
        assert data.pop("when").startswith("2024-01-02T00:00:00")
        assert data == expected
        nested = json.loads(
            dump(Config(pathlib.PurePosixPath("y"), [Model()]), "json", backend=backend)
        )
        assert nested["path"] == "y"
        assert nested["models"][0]["secret"] == "**********"


def test_dump_json_keeps_datetime_options() -> None:
    import datetime as dt

    import pydantic

    class Model(pydantic.BaseModel):
        when: dt.datetime = dt.datetime(2024, 1, 2)

    for backend in ("pydantic", "msgspec", "stdlib"):
        with pytest.raises(DumpingError, match="Naive datetime"):
            dump(Model(), "json", backend=backend)
    for backend in JSON_BACKENDS:
        text = json.loads(dump(Model(), "json", backend=backend, naive_utc=True))["when"]
        assert dt.datetime.fromisoformat(text) == dt.datetime(2024, 1, 2, tzinfo=dt.UTC)
