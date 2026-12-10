"""Paths, URLs and the reader for non-local locations (fsspec / upath glue).

The native core reads local paths and `file://` URLs itself; every other URL goes to
a `Reader`, which uses fsspec (imported only when such a URL is read).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

INCLUDE_FS_ROOT = "configz-include-fs://root"
"""Stands for the root of an fsspec filesystem passed as `include_base_path`."""

_LOCAL_PROTOCOLS = frozenset({"", "file", "local"})
_MISSING_EXTRA = (
    "reading {location!r} needs fsspec (and universal_pathlib for UPath objects): "
    "pip install 'configz[remote]'"
)


def is_url(location: str) -> bool:
    scheme, sep, _ = location.partition("://")
    return bool(sep) and len(scheme) > 1 and scheme.replace("+", "").replace("-", "").isalnum()


def _protocols(fs: Any) -> tuple[str, ...]:
    protocol = getattr(fs, "protocol", ())
    return (protocol,) if isinstance(protocol, str) else tuple(protocol)


def is_filesystem(obj: Any) -> bool:
    """An fsspec `AbstractFileSystem` (checked without importing fsspec)."""
    return hasattr(obj, "cat_file") and hasattr(obj, "protocol") and not hasattr(obj, "fs")


def _is_upath(obj: Any) -> bool:
    return hasattr(obj, "fs") and hasattr(obj, "protocol") and hasattr(obj, "storage_options")


def _decode(data: bytes | str) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8-sig")
    return data


class Reader:
    """Reads non-local locations for the native core.

    Filesystems are reused per protocol (a `UPath` brings its own instance, which
    matters for stores like `memory://`); other URLs open through fsspec with the
    `storage_options`.
    """

    def __init__(self, storage_options: Mapping[str, Any] | None = None) -> None:
        self.storage_options = dict(storage_options or {})
        self.filesystems: dict[str, Any] = {}
        self.include_fs: Any = None

    def add_filesystem(self, fs: Any) -> None:
        for protocol in _protocols(fs):
            self.filesystems.setdefault(protocol, fs)

    def __call__(self, location: str) -> str:
        if self.include_fs is not None and location.startswith(INCLUDE_FS_ROOT):
            path = location.removeprefix(INCLUDE_FS_ROOT).lstrip("/")
            return _decode(self.include_fs.cat_file(path))
        protocol = location.partition("://")[0]
        if (fs := self.filesystems.get(protocol)) is not None:
            return _decode(fs.cat_file(fs._strip_protocol(location)))
        try:
            import fsspec
        except ImportError as e:
            raise ImportError(_MISSING_EXTRA.format(location=location)) from e
        with fsspec.open(location, "rb", **self.storage_options) as f:
            return _decode(f.read())


def to_location(path: Any, reader: Reader) -> str:
    """The location string of a path-like (str, `os.PathLike`, `UPath`).

    Local paths become absolute; a `UPath` on a remote filesystem registers its
    filesystem with `reader` and becomes its URL.
    """
    if _is_upath(path):
        if path.protocol in _LOCAL_PROTOCOLS:
            return os.path.abspath(path.path)
        reader.add_filesystem(path.fs)
        return str(path)
    location = os.fspath(path)
    if isinstance(location, bytes):
        location = location.decode()
    if is_url(location):
        return location
    return os.path.abspath(os.path.expanduser(location))


def include_base(base: Any, reader: Reader) -> str | None:
    """The `include_base` for the core: a directory location, or for an fsspec
    filesystem a placeholder root that `reader` maps onto it."""
    if base is None:
        return None
    if is_filesystem(base):
        if set(_protocols(base)) & {"file", "local"}:
            return os.getcwd()
        reader.include_fs = base
        return INCLUDE_FS_ROOT
    return to_location(base, reader)


def join(directory: str, name: str) -> str:
    """`directory/name` for a location (local or URL)."""
    if is_url(directory):
        return directory.rstrip("/") + "/" + name
    return os.path.join(directory, name)
