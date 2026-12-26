import fnmatch
import io
import os
from typing import TYPE_CHECKING, Any, ClassVar

import fsspec  # type: ignore[import-untyped]
import pytest
from upathtools import core
import yaml
import yaml_include

import configz
from configz.yaml_tools import yaml_loaders


if TYPE_CHECKING:
    import pathlib


def test_basic_load():
    assert configz.load_yaml("foo: bar") == {"foo": "bar"}
    assert configz.load_yaml("[1, 2, 3]") == [1, 2, 3]
    assert configz.load_yaml("42") == 42  # noqa: PLR2004


def test_load_modes():
    yaml_str = "!!python/name:os.system"
    with pytest.raises(configz.YAMLError):  # Now catches YAMLError
        configz.load_yaml(yaml_str, mode="safe")
    assert configz.load_yaml(yaml_str, mode="unsafe") is os.system


def test_env_tag():
    os.environ["TEST_VAR"] = "42"
    assert configz.load_yaml("!ENV TEST_VAR") == 42  # noqa: PLR2004
    assert configz.load_yaml("!ENV [NONEXISTENT]") is None
    assert configz.load_yaml("!ENV [NONEXISTENT, 'default']") == "default"


@pytest.mark.parametrize(
    ("text", "unset", "expected"),
    [
        ("${CONFIGZ_HOST}", None, "prod"),
        ("${CONFIGZ_HOST:localhost}", "localhost", "prod"),
        ("${CONFIGZ_HOST:http://localhost:80}", "http://localhost:80", "prod"),
        ("${CONFIGZ_HOST:8080}", 8080, "prod"),
        ("${CONFIGZ_HOST:}", None, "prod"),
        ("CONFIGZ_HOST", None, "prod"),
    ],
)
def test_env_tag_with_braces(
    monkeypatch: pytest.MonkeyPatch, text: str, unset: Any, expected: str
) -> None:
    monkeypatch.delenv("CONFIGZ_HOST", raising=False)
    assert configz.load_yaml(f"host: !ENV {text}  # comment") == {"host": unset}
    monkeypatch.setenv("CONFIGZ_HOST", "prod")
    assert configz.load_yaml(f"host: !ENV {text}  # comment") == {"host": expected}


@pytest.mark.parametrize("value", ["=", "<<", "*", "&", "!"])
def test_env_var_with_the_text_of_a_special_key(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TEST_VAR", value)
    assert configz.load_yaml("a: !ENV TEST_VAR", mode="safe") == {"a": value}
    assert configz.load_yaml(f"a: !ENV ${{MISSING_VAR:{value}}}", mode="safe") == {"a": value}


@pytest.fixture
def temp_yaml_file(tmp_path: pathlib.Path) -> pathlib.Path:
    content = "test: value"
    file_path = tmp_path / "test.yaml"
    file_path.write_text(content)
    return file_path


def test_include_constructor(temp_yaml_file: pathlib.Path):
    yaml_str = f"!include {temp_yaml_file!s}"
    result = configz.load_yaml(yaml_str)
    assert result == {"test": "value"}


def test_invalid_yaml():
    with pytest.raises(configz.YAMLError):
        configz.load_yaml("{invalid: yaml: content")


def test_empty_yaml():
    assert configz.load_yaml("") is None
    assert configz.load_yaml("   ") is None


def test_safe_loader():
    loader = yaml_loaders.get_safe_loader(yaml.SafeLoader)
    assert loader.yaml_constructors["!relative"] is not None


def test_get_include_constructor():
    """Test get_include_constructor with different filesystem types."""
    constructor = yaml_loaders.get_include_constructor()
    assert isinstance(constructor, yaml_include.Constructor)

    constructor = yaml_loaders.get_include_constructor(fs="file")
    assert isinstance(constructor, yaml_include.Constructor)

    with pytest.raises(TypeError):
        yaml_loaders.get_include_constructor(
            fs=123  # Invalid type  # type: ignore
        )


def test_get_loader():
    """Test get_loader with different configurations."""
    loader = yaml_loaders.get_loader(yaml.SafeLoader)
    assert loader.yaml_constructors["!include"] is not None
    assert loader.yaml_constructors["!ENV"] is not None

    loader = yaml_loaders.get_loader(yaml.SafeLoader, enable_include=False)
    assert "!include" not in loader.yaml_constructors

    loader = yaml_loaders.get_loader(yaml.SafeLoader, enable_env=False)
    assert "!ENV" not in loader.yaml_constructors


def test_load_yaml_with_include(tmp_path: pathlib.Path):
    """Test load_yaml with include path."""
    include_file = tmp_path / "include.yaml"
    include_file.write_text("included: true")

    yaml_str = f"!include {include_file!s}"
    result = configz.load_yaml(yaml_str, include_base_path=tmp_path)
    assert result == {"included": True}


def test_load_yaml_with_modes():
    """Test load_yaml with different modes."""
    yaml_str = "!!python/name:os.system"
    with pytest.raises(configz.YAMLError):  # Now catches YAMLError
        configz.load_yaml(yaml_str, mode="safe")

    assert configz.load_yaml(yaml_str, mode="unsafe") is os.system


def test_load_yaml_accepts_textio():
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


def test_include_base_path_is_the_include_directory(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import upath

    (tmp_path / "part.yml").write_text("a: 1\n")
    (tmp_path / "main.yml").write_text("x: !include part.yml\n")
    monkeypatch.chdir(tmp_path.parent)  # not the directory of the files
    for base in (str(tmp_path), tmp_path, upath.UPath(tmp_path)):
        data = configz.load_yaml_file(tmp_path / "main.yml", include_base_path=base)
        assert data == {"x": {"a": 1}}


def test_include_base_path_upath_keeps_filesystem() -> None:
    import fsspec
    import upath

    fsspec.filesystem("memory").pipe("/configz-include/part.yml", b"a: 2\n")
    base = upath.UPath("memory:///configz-include")
    assert configz.load_yaml("x: !include part.yml", include_base_path=base) == {"x": {"a": 2}}


def test_load_errors_do_not_log_the_document(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(configz.YAMLError):
        configz.load_yaml("api_key: hunter2\n  bad: [indent")
    assert caplog.records
    assert "hunter2" not in caplog.text


@pytest.mark.parametrize(
    ("urlpath", "base_dir_used"),
    [("C:\\data\\part.yml", False), ("d:/data/part.yml", False), ("sub/part.yml", True)],
)
def test_include_absolute_windows_path_ignores_base_dir(
    monkeypatch: pytest.MonkeyPatch, urlpath: str, base_dir_used: bool
) -> None:
    """yaml_include would turn a drive path plus a base dir into ``c:C:/base/x.yml``."""
    seen: list[object] = []
    monkeypatch.setattr(
        yaml_include.Constructor, "load", lambda self, loader_type, data: seen.append(self.base_dir)
    )
    constructor = yaml_loaders.get_include_constructor("/base")
    constructor.load(yaml.SafeLoader, yaml_include.Data(urlpath))
    (base_dir,) = seen
    assert (base_dir is not None) is base_dir_used  # Windows makes "/base" "D:/base"


class FakeHTTP(fsspec.AbstractFileSystem):  # type: ignore[misc]
    """A filesystem which has the whole URL as path, like those for HTTP."""

    files: ClassVar = {
        "http://host:80/sub/leaf.yaml": "leaf: 1",
        "http://host:80/dir/sub/leaf.yaml": "leaf: 2",
        "http://host:80/dir/sibling.yaml": "leaf: 3",
        "http://host:80/dir/leaf.yaml?v=1": "leaf: 4",
        "http://host:80/lists/a.yaml": "[a]",
        "http://host:80/lists/b.yaml": "[b]",
    }

    @classmethod
    def _strip_protocol(cls, path: str) -> str:
        return path

    def glob(self, path: str, **kwargs: object) -> list[str]:
        return [name for name in self.files if fnmatch.fnmatchcase(name, path)]

    def _open(self, path: str, mode: str = "rb", **kwargs: object) -> io.BytesIO:
        return io.BytesIO(self.files[path].encode())


@pytest.mark.parametrize(
    ("base", "urlpath", "leaf"),
    [
        ("http://host:80/", "sub/leaf.yaml", 1),
        ("http://host:80", "sub/leaf.yaml", 1),
        ("http://host:80/dir", "sub/leaf.yaml", 2),
        ("http://host:80/dir/sub/", "../sibling.yaml", 3),
        ("http://host:80/dir/", "leaf.yaml?v=1", 4),
    ],
)
def test_include_url_base_keeps_the_scheme(
    monkeypatch: pytest.MonkeyPatch, base: str, urlpath: str, leaf: int
) -> None:
    """Relative !include against an HTTP(S) base must join as a URL, not via pathlib."""
    monkeypatch.setattr(core, "url_to_fs", lambda url, **kw: (FakeHTTP(), url))
    text = f"a: !include {urlpath}"
    assert configz.load_yaml(text, mode="safe", include_base_path=base) == {"a": {"leaf": leaf}}


def test_include_url_base_with_absolute_url_include(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absolute URL in !include ignores a URL base_dir instead of joining paths."""
    seen: list[tuple[object, str]] = []
    monkeypatch.setattr(
        yaml_include.Constructor,
        "load",
        lambda self, loader_type, data: seen.append((self.base_dir, data.urlpath)),
    )
    constructor = yaml_loaders.get_include_constructor(
        fs=None, base_dir="https://example.com/base/"
    )
    constructor.load(yaml.SafeLoader, yaml_include.Data("https://other.example/x.yaml"))
    assert seen == [(None, "https://other.example/x.yaml")]


@pytest.mark.parametrize(("flatten", "expected"), [(False, [["a"], ["b"]]), (True, ["a", "b"])])
def test_include_wildcard_with_url_base_uses_the_given_filesystem(
    flatten: bool, expected: object
) -> None:
    """The filesystem has options (like headers), which a new one would not have."""
    constructor = yaml_loaders.get_include_constructor(fs=FakeHTTP(), base_dir="http://host:80")
    data = yaml_include.Data("lists/*.yaml", flatten=flatten)
    assert constructor.load(yaml.SafeLoader, data) == expected


@pytest.mark.parametrize("urlpath", ["lists/a.yaml", "lists/*.yaml"])
def test_include_with_url_base_passes_the_parameters_on(
    monkeypatch: pytest.MonkeyPatch, urlpath: str
) -> None:
    fs = FakeHTTP(skip_instance_cache=True)
    monkeypatch.setattr(fs, "files", {"http://host:80/lists/a.yaml": "é"})
    constructor = yaml_loaders.get_include_constructor(fs=fs, base_dir="http://host:80")
    params = {"mode": "r", "encoding": "latin-1"}  # the file is in UTF-8
    result = constructor.load(yaml.SafeLoader, yaml_include.Data(urlpath, mapping_params=params))
    assert result == (["Ã©"] if "*" in urlpath else "Ã©")


def test_undefined_variable():
    with pytest.raises(configz.YAMLError, match="undefined variable 'prot'"):
        configz.load_yaml("port: !var prot", variables={"port": 1})
    assert configz.load_yaml("port: !var port", variables={"port": None}) == {"port": None}
