from collections.abc import Callable, Sequence
from typing import Any

__version__: str

class ConfigzError(Exception):
    """An error from the native core; the public API turns it into its own exceptions."""

    kind: str
    """`syntax`, `tag`, `render`, `cycle`, `dump` or `host`."""
    message: str
    format: str | None
    """The format of the document the error is about (`yaml`, `json`, `toml`, `ini`)."""
    location: str | None
    line: int | None
    column: int | None
    snippet: str | None
    tag: str | None
    chain: list[str]
    """For `cycle`: the locations that form the cycle."""

def load(
    text: str,
    format: str = "yaml",
    *,
    location: str | None = None,
    env: bool = True,
    include: bool = True,
    include_base: str | None = None,
    variables: dict[str, Any] | None = None,
    render: Callable[[str], str] | None = None,
    render_strings: bool = False,
    render_keys: bool = False,
    inherit: bool = False,
    inherit_from: Sequence[str] = (),
    expand_env: bool = False,
    reader: Callable[[str], str] | None = None,
    tag_handler: Callable[[str, Any], Any] | None = None,
) -> Any:
    """Load `text` in `format` and return plain Python data.

    `location` is the document's own path or URL (relative `!include` and `INHERIT`
    paths resolve against its directory). Local paths and `file://` URLs are read from
    disk; any other URL goes to `reader(location) -> str`. `render(template) -> str`
    renders strings (`render_strings`), mapping keys (`render_keys`) and `!JINJA` values.
    A node with a tag configz does not resolve goes to `tag_handler(tag, value)`;
    returning `NotImplemented` (or having no handler) raises `ConfigzError`.
    Exceptions raised in a callback propagate unchanged.
    """

def load_file(
    location: str,
    format: str | None = None,
    *,
    env: bool = True,
    include: bool = True,
    include_base: str | None = None,
    variables: dict[str, Any] | None = None,
    render: Callable[[str], str] | None = None,
    render_strings: bool = False,
    render_keys: bool = False,
    inherit: bool = False,
    inherit_from: Sequence[str] = (),
    expand_env: bool = False,
    reader: Callable[[str], str] | None = None,
    tag_handler: Callable[[str, Any], Any] | None = None,
) -> Any:
    """Read `location` (a path or URL) and load it; see `load`.

    `format=None` picks the format from the extension (YAML if unknown).
    """

def dump(
    obj: Any,
    format: str = "yaml",
    *,
    indent: int | None = None,
    sort_keys: bool = False,
    flow_style: bool = False,
    allow_unicode: bool = True,
) -> str:
    """Write plain data (dict, list, tuple, str, int, float, bool, None) in `format`."""
