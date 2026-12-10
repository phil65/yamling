"""Type aliases of the public API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    import os

SupportedFormats = Literal["yaml", "toml", "json", "ini"]
"""The formats configz reads and writes."""

FormatType = SupportedFormats | Literal["auto"]
"""A format, or `"auto"`: pick it from the file extension."""

LoaderStr = Literal["unsafe", "full", "safe"]
"""How much of PyYAML's `!!python/...` tag family a YAML document may use.

- `unsafe`: all of them, including `python/object/apply` (runs code from the document);
- `full`: only the ones that do not run code: `python/name` and `python/module` (of
  modules that are already imported), `python/tuple` and the simple scalar ones;
- `safe`: none.
"""


class FilesystemPath(Protocol):
    """A path on an fsspec filesystem, such as `upath.UPath`."""

    @property
    def fs(self) -> Any: ...

    @property
    def protocol(self) -> str: ...


type PathLike = str | os.PathLike[str] | FilesystemPath
"""A local path, a URL or a `UPath`."""


class SupportsRead[T](Protocol):
    def read(self, length: int = ..., /) -> T: ...


type YAMLInput = str | bytes | SupportsRead[str] | SupportsRead[bytes]
"""What `load_yaml` accepts: text, bytes or a readable stream."""

FORMAT_MAPPING: dict[str, SupportedFormats] = {
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".tml": "toml",
    ".json": "json",
    ".jsonc": "json",
    ".ini": "ini",
    ".cfg": "ini",
    ".conf": "ini",
    ".config": "ini",
    ".properties": "ini",
    ".cnf": "ini",
    ".env": "ini",
}
"""File extension -> format, for `"auto"`."""

FORMATS: tuple[SupportedFormats, ...] = ("yaml", "toml", "json", "ini")
