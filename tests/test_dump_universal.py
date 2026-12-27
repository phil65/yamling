import dataclasses
import datetime as dt
import enum
import errno
import json
import os
import pathlib
from pathlib import Path
import tempfile
import tomllib
from typing import Any
import uuid

import pydantic
import pytest
import yaml

from configz import load
from configz.dump_universal import dump, dump_file
from configz.exceptions import DumpingError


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


class Color(enum.Enum):
    RED = "r"


class Inner(pydantic.BaseModel):
    color: Color = Color.RED
    path: pathlib.PurePath = pathlib.PurePosixPath("a/b")


@dataclasses.dataclass
class Outer:
    inner: Inner
    uid: uuid.UUID
    names: set[str]
    by_color: dict[Color, int]
    day: dt.date


OUTER = Outer(Inner(), uuid.UUID(int=1), set("cba"), {Color.RED: 1}, dt.date(2024, 1, 2))
PLAIN_OUTER = {
    "inner": {"color": "r", "path": "a/b"},
    "uid": "00000000-0000-0000-0000-000000000001",
    "names": ["a", "b", "c"],
    "by_color": {"r": 1},
    "day": dt.date(2024, 1, 2),
}


@pytest.mark.parametrize("data", [OUTER, {"x": [OUTER]}])
def test_dump_toml_of_common_types(data: Any):
    expected = PLAIN_OUTER if data is OUTER else {"x": [PLAIN_OUTER]}
    assert tomllib.loads(dump(data, "toml")) == expected


def test_dump_toml_none():
    data = {"a": None, "b": [{"c": None, "d": 1}]}
    with pytest.raises(DumpingError, match=r"^a is None.*skip_none"):
        dump(data, "toml")
    with pytest.raises(DumpingError, match=r"^b\[0\]\.c is None"):
        dump({"b": data["b"]}, "toml")
    assert tomllib.loads(dump(data, "toml", skip_none=True)) == {"b": [{"d": 1}]}
    with pytest.raises(DumpingError, match=r"^a\[1\] is None"):  # not a key
        dump({"a": [1, None]}, "toml", skip_none=True)


def test_dump_toml_does_not_mask_secrets():
    with pytest.raises(DumpingError, match="SecretStr"):
        dump({"a": pydantic.SecretStr("x")}, "toml")


def test_dump_ini_values():
    data = {"s": {"color": Color.RED, "none": None}}
    assert load(dump(data, "ini"), "ini") == {"s": {"color": "r", "none": "None"}}
    assert load(dump(data, "ini", skip_none=True), "ini") == {"s": {"color": "r"}}


def test_dump_toon_enum():
    pytest.importorskip("toon")
    assert "color: r" in dump({"a": Inner()}, "toon")
    assert "color: null" in dump({"a": {"color": None}}, "toon")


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


def test_failed_encoding_preserves_existing_file(tmp_path: Path):
    target = tmp_path / "config.ini"
    target.write_text("original")
    with pytest.raises(DumpingError):
        dump_file({"section": {"filename": "caf\udce9"}}, target, overwrite=True)
    assert target.read_text() == "original"


@pytest.mark.parametrize("yaml_only", [False, True])
def test_failed_write_preserves_existing_file(tmp_path: Path, yaml_only: bool):
    import subprocess
    import sys

    pytest.importorskip("resource")
    target = tmp_path / "config.yaml"
    target.write_text("original")
    # Limit only the child process, so the actual write fails after a partial flush.
    script = """
import resource, signal, sys
from configz import DumpingError, dump_file, dump_yaml_file

signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
_, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (1024, hard))
data = {"key": "x" * 8192}
try:
    if sys.argv[2] == "True":
        dump_yaml_file(sys.argv[1], data, overwrite=True)
    else:
        dump_file(data, sys.argv[1], overwrite=True)
except DumpingError:
    sys.exit(0)
sys.exit(1)
"""
    subprocess.run([sys.executable, "-c", script, str(target), str(yaml_only)], check=True)
    assert target.read_text() == "original"
    assert list(tmp_path.iterdir()) == [target]


def test_overwrite_preserves_symlink_and_permissions(tmp_path: Path):
    import stat

    if os.name == "nt":
        pytest.skip("POSIX file permissions")
    target = tmp_path / "original.yaml"
    target.write_text("original")
    mode = 0o640
    target.chmod(mode)
    link = tmp_path / "link.yaml"
    link.symlink_to(target)
    dump_file(SAMPLE_DICT, link, overwrite=True)
    assert link.is_symlink()
    assert stat.S_IMODE(target.stat().st_mode) == mode
    assert yaml.safe_load(target.read_text()) == SAMPLE_DICT


@pytest.mark.parametrize(
    ("refused", "code"),
    [("create", errno.EACCES), ("create", errno.EROFS), ("replace", errno.EBUSY)],
)
def test_overwrite_works_where_files_cannot_be_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refused: str, code: int
):
    """A folder without write access, and a file mounted on its own into a container."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError(code, os.strerror(code))

    target = tmp_path / "config.yaml"
    target.write_text("original")
    if refused == "create":
        monkeypatch.setattr(tempfile, "NamedTemporaryFile", refuse)
    else:
        monkeypatch.setattr(Path, "replace", refuse)
    dump_file(SAMPLE_DICT, target, overwrite=True)
    assert yaml.safe_load(target.read_text()) == SAMPLE_DICT
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("refused", ["create", "replace"])
def test_full_disk_preserves_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refused: str
):
    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    target = tmp_path / "config.yaml"
    target.write_text("original")
    if refused == "create":
        monkeypatch.setattr(tempfile, "NamedTemporaryFile", refuse)
    else:
        monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(DumpingError):
        dump_file(SAMPLE_DICT, target, overwrite=True)
    assert target.read_text() == "original"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file owners")
@pytest.mark.parametrize("may_chown", [True, False])
def test_overwrite_keeps_the_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, may_chown: bool
):
    """A file of someone else keeps its owner: handed over, or written in place."""
    target = tmp_path / "config.yaml"
    target.write_text("original")
    inode = target.stat().st_ino
    original_stat = Path.stat
    chowned = []

    def stat_of_other(self: Path, **kwargs: bool) -> os.stat_result:
        result = original_stat(self, **kwargs)
        if self != target:
            return result
        return os.stat_result([*result[:4], 12345, 12345, *result[6:10]])

    def chown(path: Path, uid: int, gid: int) -> None:
        if not may_chown:
            raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))
        chowned.append((uid, gid))

    monkeypatch.setattr(Path, "stat", stat_of_other)
    monkeypatch.setattr(os, "chown", chown)
    dump_file(SAMPLE_DICT, target, overwrite=True)
    monkeypatch.undo()
    assert yaml.safe_load(target.read_text()) == SAMPLE_DICT
    assert chowned == ([(12345, 12345)] if may_chown else [])
    assert (target.stat().st_ino == inode) is not may_chown


def test_overwrite_keeps_hard_links(tmp_path: Path):
    target = tmp_path / "config.yaml"
    target.write_text("original")
    link = tmp_path / "link.yaml"
    link.hardlink_to(target)
    dump_file(SAMPLE_DICT, target, overwrite=True)
    assert yaml.safe_load(link.read_text()) == SAMPLE_DICT


def test_toon_round_trip() -> None:
    from configz import load

    assert load(dump(SAMPLE_DICT, "toon"), "toon") == SAMPLE_DICT


def test_toon_non_dict() -> None:
    with pytest.raises(DumpingError):
        dump(SAMPLE_LIST, "toon")


def test_toon_invalid_indent() -> None:
    with pytest.raises(DumpingError):
        dump(SAMPLE_DICT, "toon", options={"indent": 0})
