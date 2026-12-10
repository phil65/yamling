"""fsspec / upath: `memory://`, `UPath`, filesystems as `include_base_path`."""

from __future__ import annotations

import uuid

import configz
import fsspec
import pytest
from upath import UPath


@pytest.fixture
def root() -> UPath:
    path = UPath(f"memory://configz-{uuid.uuid4().hex}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_load_yaml_file_from_memory(root: UPath) -> None:
    (root / "base.yaml").write_text("a: 1\nb: 1\n")
    (root / "sub").mkdir()
    (root / "sub" / "part.json").write_text('{"p": true}')
    (root / "child.yaml").write_text("INHERIT: base.yaml\nb: 2\nc: !include sub/part.json\n")
    data = configz.load_yaml_file(root / "child.yaml", resolve_inherit=True)
    assert data == {"a": 1, "b": 2, "c": {"p": True}}
    # The same through a URL string (fsspec's global memory store).
    assert configz.load_file(str(root / "child.yaml")) == data


def test_missing_remote_file(root: UPath) -> None:
    with pytest.raises(FileNotFoundError):
        configz.load_yaml_file(root / "nope.yaml")
    (root / "c.yaml").write_text("INHERIT: nope.yaml\n")
    with pytest.raises(FileNotFoundError):
        configz.load_yaml_file(root / "c.yaml", resolve_inherit=True)


def test_filesystem_as_include_base(root: UPath) -> None:
    fs = fsspec.filesystem("memory")
    (root / "inc.yaml").write_text("x: 1")
    rel = root.path.lstrip("/")
    data = configz.load_yaml(f"v: !include {rel}/inc.yaml", include_base_path=fs)
    assert data == {"v": {"x": 1}}


def test_upath_as_include_base(root: UPath) -> None:
    (root / "inc.yaml").write_text("x: 2")
    assert configz.load_yaml("v: !include inc.yaml", include_base_path=root) == {"v": {"x": 2}}


def test_resolve_inherit_with_remote_directory(root: UPath) -> None:
    (root / "base.yaml").write_text("a: 1\n")
    data = configz.load_yaml("INHERIT: base.yaml\nb: 2\n", resolve_inherit=root)
    assert data == {"a": 1, "b": 2}


def test_dump_file_to_memory(root: UPath) -> None:
    target = root / "out.json"
    configz.dump_file({"a": 1}, target)
    assert configz.load_file(target) == {"a": 1}
