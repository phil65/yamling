import io
import os
from typing import TYPE_CHECKING, Any

import pytest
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


def test_include_http_base_path_preserves_url_scheme(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Relative !include against an HTTP(S) base must join as a URL, not via pathlib."""
    import http.server
    import threading

    from upathtools import core
    from upathtools.filesystems.httpx_fs import HTTPFileSystem

    files = {
        "/sub/leaf.yaml": b"leaf: 1\n",
        "/dir/sub/leaf.yaml": b"leaf: 2\n",
        "/dir/sibling.yaml": b"leaf: 3\n",
        "/dir/leaf.yaml?v=1": b"leaf: 4\n",
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = files.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    http_fs = HTTPFileSystem()
    monkeypatch.setattr(core, "url_to_fs", lambda url, **kw: (http_fs, url))

    try:
        base = f"http://127.0.0.1:{port}"
        assert configz.load_yaml(
            "a: !include sub/leaf.yaml",
            mode="safe",
            include_base_path=f"{base}/",
        ) == {"a": {"leaf": 1}}
        assert configz.load_yaml(
            "a: !include sub/leaf.yaml",
            mode="safe",
            include_base_path=f"{base}/dir",
        ) == {"a": {"leaf": 2}}
        assert configz.load_yaml(
            "a: !include ../sibling.yaml",
            mode="safe",
            include_base_path=f"{base}/dir/sub/",
        ) == {"a": {"leaf": 3}}
        assert configz.load_yaml(
            "a: !include leaf.yaml?v=1",
            mode="safe",
            include_base_path=f"{base}/dir/",
        ) == {"a": {"leaf": 4}}
    finally:
        server.shutdown()
        server.server_close()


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


def test_undefined_variable():
    with pytest.raises(configz.YAMLError, match="undefined variable 'prot'"):
        configz.load_yaml("port: !var prot", variables={"port": 1})
    assert configz.load_yaml("port: !var port", variables={"port": None}) == {"port": None}


def test_default_mode_runs_no_code() -> None:
    """Python tags need an explicit mode="unsafe": the default must not execute anything."""
    text = "x: !!python/object/apply:os.getpid []"
    with pytest.raises(configz.YAMLError):
        configz.load_yaml(text)
    with pytest.raises(configz.ParsingError):
        configz.load(text, "yaml")
    assert configz.load_yaml(text, mode="unsafe") == {"x": os.getpid()}
