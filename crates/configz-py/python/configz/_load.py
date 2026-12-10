"""Loading: `load_yaml`, `load_yaml_file`, `load`, `load_file`, `load_json`, `load_toml`."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Any, overload

from configz import _configz, verify
from configz._io import Reader, include_base, join, to_location
from configz._plain import to_plain
from configz._tags import make_tag_handler
from configz.exceptions import translate
from configz.typedefs import FORMAT_MAPPING, FORMATS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import minijinja

    from configz.typedefs import FormatType, LoaderStr, PathLike, SupportedFormats, YAMLInput

_ENV_VAR_PATTERN = re.compile(r"\{env:([^:}]+)(?::([^}]*))?\}")
_STRING_NAME = "<string>"


def _read_input(text: Any) -> tuple[str, str | None]:
    """The text of `text` and, for a named stream, its name."""
    if isinstance(text, str):
        return text, None
    if isinstance(text, bytes | bytearray | memoryview):
        return bytes(text).decode("utf-8-sig"), None
    data = text.read()
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")
    name = getattr(text, "name", None)
    return data, name if isinstance(name, str) else None


def _inherit_list(inherit_from: list[str] | str | None) -> list[str]:
    if not inherit_from:
        return []
    return [inherit_from] if isinstance(inherit_from, str) else list(inherit_from)


def _expand_env_vars(data: Any) -> Any:
    """configz 3's `{env:NAME}` / `{env:NAME:default}` substitution, in Python (for YAML)."""
    if isinstance(data, str):

        def replace(match: re.Match[str]) -> str:
            return os.environ.get(match.group(1), match.group(2) or match.group(0))

        return _ENV_VAR_PATTERN.sub(replace, data)
    if isinstance(data, dict):
        return {key: _expand_env_vars(value) for key, value in data.items()}
    if isinstance(data, list):
        return [_expand_env_vars(item) for item in data]
    return data


def _ini_compat(data: Any) -> Any:
    """Lowercase INI keys, as configparser (and so configz 3) does."""
    if not isinstance(data, dict):
        return data
    return {
        section: {k.lower(): v for k, v in values.items()} if isinstance(values, dict) else values
        for section, values in data.items()
    }


def _verify[T](data: Any, verify_type: type[T] | None, what: str) -> Any:
    if verify_type is None:
        return data
    try:
        return verify.verify_type(data, verify_type)
    except TypeError as e:
        msg = f"{what} doesn't match expected type: {e}"
        raise TypeError(msg) from e


def _options(
    reader: Reader,
    *,
    include_base_path: Any = None,
    variables: Mapping[str, Any] | None = None,
    jinja_env: minijinja.Environment | None = None,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit: bool = False,
    inherit_from: list[str] | str | None = None,
    expand_env: bool = False,
) -> dict[str, Any]:
    """Keyword arguments for the native `load` / `load_file`."""
    return {
        "env": enable_env,
        "include": enable_include,
        "include_base": include_base(include_base_path, reader),
        "variables": to_plain(dict(variables)) if variables else None,
        "render": jinja_env.render_str if jinja_env is not None else None,
        "render_strings": resolve_strings,
        "render_keys": resolve_dict_keys,
        "inherit": inherit,
        "inherit_from": _inherit_list(inherit_from),
        "expand_env": expand_env,
        "reader": reader,
    }


def _native_load(
    func: Callable[..., Any],
    *args: Any,
    doc_path: Any = None,
    source: str | None = None,
    **kwargs: Any,
) -> Any:
    try:
        return func(*args, **kwargs)
    except _configz.ConfigzError as e:
        raise translate(e, doc_path, source) from None


def _load_yaml(
    text: YAMLInput,
    mode: LoaderStr = "unsafe",
    *,
    handlers: Mapping[str, Callable[[Any], Any]] | None = None,
    include_base_path: Any = None,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    resolve_inherit: bool | PathLike = False,
    variables: Mapping[str, Any] | None = None,
    jinja_env: minijinja.Environment | None = None,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> Any:
    tag_handler = make_tag_handler(mode, handlers)
    source, name = _read_input(text)
    reader = Reader()
    location: str | None = None
    if name is not None:
        location = to_location(name, reader)
    elif resolve_inherit is not None and not isinstance(resolve_inherit, bool):
        location = join(to_location(resolve_inherit, reader), _STRING_NAME)
    options = _options(
        reader,
        include_base_path=include_base_path,
        variables=variables,
        jinja_env=jinja_env,
        resolve_strings=resolve_strings,
        resolve_dict_keys=resolve_dict_keys,
        enable_env=enable_env,
        enable_include=enable_include,
        inherit=bool(resolve_inherit),
        inherit_from=inherit_from,
    )
    return _native_load(
        _configz.load,
        source,
        "yaml",
        doc_path=name,
        source=source,
        location=location,
        tag_handler=tag_handler,
        **options,
    )


def _load_yaml_file(
    path: PathLike,
    mode: LoaderStr = "unsafe",
    *,
    handlers: Mapping[str, Callable[[Any], Any]] | None = None,
    include_base_path: Any = None,
    resolve_inherit: bool = False,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    jinja_env: minijinja.Environment | None = None,
    variables: Mapping[str, Any] | None = None,
    storage_options: Mapping[str, Any] | None = None,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> Any:
    tag_handler = make_tag_handler(mode, handlers)
    reader = Reader(storage_options)
    location = to_location(path, reader)
    options = _options(
        reader,
        include_base_path=include_base_path,
        variables=variables,
        jinja_env=jinja_env,
        resolve_strings=resolve_strings,
        resolve_dict_keys=resolve_dict_keys,
        enable_env=enable_env,
        enable_include=enable_include,
        inherit=resolve_inherit,
        inherit_from=inherit_from,
    )
    return _native_load(
        _configz.load_file,
        location,
        "yaml",
        doc_path=location,
        tag_handler=tag_handler,
        **options,
    )


@overload
def load_yaml(
    text: YAMLInput,
    mode: LoaderStr = "unsafe",
    *,
    include_base_path: Any = None,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    resolve_inherit: bool | PathLike = False,
    variables: Mapping[str, Any] | None = None,
    jinja_env: minijinja.Environment | None = None,
    verify_type: None = None,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> Any: ...


@overload
def load_yaml[T](
    text: YAMLInput,
    mode: LoaderStr = "unsafe",
    *,
    include_base_path: Any = None,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    resolve_inherit: bool | PathLike = False,
    variables: Mapping[str, Any] | None = None,
    jinja_env: minijinja.Environment | None = None,
    verify_type: type[T],
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> T: ...


def load_yaml[T](
    text: YAMLInput,
    mode: LoaderStr = "unsafe",
    *,
    include_base_path: Any = None,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    resolve_inherit: bool | PathLike = False,
    variables: Mapping[str, Any] | None = None,
    jinja_env: minijinja.Environment | None = None,
    verify_type: type[T] | None = None,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> Any | T:
    """Load a YAML document (YAML 1.2 core schema).

    Args:
        text: The YAML content: a string, bytes or a readable stream. A stream's `name`
              is the document's location (relative `!include` and `INHERIT` paths).
        mode: Which `!!python/...` tags are allowed: `"unsafe"` (all), `"full"` (those
              that do not run code) or `"safe"` (none).
        include_base_path: Directory (path, URL, `UPath`) or fsspec filesystem that
              `!include` paths are relative to. Default: the document's directory.
        resolve_strings: Render every string value as a MiniJinja template.
        resolve_dict_keys: Render mapping keys as templates.
        resolve_inherit: Resolve `INHERIT`. Needs a location: a named stream, or a
              directory path given here instead of `True`.
        variables: Values for `!var name`.
        jinja_env: MiniJinja environment for `resolve_strings`, keys and `!JINJA`.
        verify_type: Type to verify and convert the result to (supports TypedDict).
        enable_env: Resolve `!ENV`.
        enable_include: Resolve `!include`.
        inherit_from: Extra parents below the document's own `INHERIT`.

    Returns:
        The parsed data, typed according to `verify_type` if given.

    Raises:
        YAMLError: The document is invalid or uses an unknown tag.
        FileNotFoundError: An included or inherited document does not exist.
        CycleError: `!include` or `INHERIT` loops.
    """
    data = _load_yaml(
        text,
        mode,
        include_base_path=include_base_path,
        resolve_strings=resolve_strings,
        resolve_dict_keys=resolve_dict_keys,
        resolve_inherit=resolve_inherit,
        variables=variables,
        jinja_env=jinja_env,
        enable_env=enable_env,
        enable_include=enable_include,
        inherit_from=inherit_from,
    )
    return _verify(data, verify_type, "YAML data")


@overload
def load_yaml_file(
    path: PathLike,
    mode: LoaderStr = "unsafe",
    *,
    include_base_path: Any = None,
    resolve_inherit: bool = False,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    jinja_env: minijinja.Environment | None = None,
    variables: Mapping[str, Any] | None = None,
    storage_options: Mapping[str, Any] | None = None,
    verify_type: None = None,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> Any: ...


@overload
def load_yaml_file[T](
    path: PathLike,
    mode: LoaderStr = "unsafe",
    *,
    include_base_path: Any = None,
    resolve_inherit: bool = False,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    jinja_env: minijinja.Environment | None = None,
    variables: Mapping[str, Any] | None = None,
    storage_options: Mapping[str, Any] | None = None,
    verify_type: type[T],
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> T: ...


def load_yaml_file[T](
    path: PathLike,
    mode: LoaderStr = "unsafe",
    *,
    include_base_path: Any = None,
    resolve_inherit: bool = False,
    resolve_strings: bool = False,
    resolve_dict_keys: bool = False,
    jinja_env: minijinja.Environment | None = None,
    variables: Mapping[str, Any] | None = None,
    storage_options: Mapping[str, Any] | None = None,
    verify_type: type[T] | None = None,
    enable_env: bool = True,
    enable_include: bool = True,
    inherit_from: list[str] | str | None = None,
) -> Any | T:
    """Load a YAML file (local path, URL or `UPath`); see `load_yaml` for the options.

    Args:
        path: The file. URLs and `UPath` objects need `configz[remote]`.
        mode: Which `!!python/...` tags are allowed (see `load_yaml`).
        include_base_path: Base for `!include` paths (see `load_yaml`).
        resolve_inherit: Resolve `INHERIT` relative to the file's directory.
        resolve_strings: Render every string value as a MiniJinja template.
        resolve_dict_keys: Render mapping keys as templates.
        jinja_env: MiniJinja environment for template resolution.
        variables: Values for `!var name`.
        storage_options: fsspec options for remote locations.
        verify_type: Type to verify and convert the result to (supports TypedDict).
        enable_env: Resolve `!ENV`.
        enable_include: Resolve `!include`.
        inherit_from: Extra parents below the file's own `INHERIT` (they apply even
              without `resolve_inherit`).

    Returns:
        The parsed data, typed according to `verify_type` if given.
    """
    data = _load_yaml_file(
        path,
        mode,
        include_base_path=include_base_path,
        resolve_inherit=resolve_inherit,
        resolve_strings=resolve_strings,
        resolve_dict_keys=resolve_dict_keys,
        jinja_env=jinja_env,
        variables=variables,
        storage_options=storage_options,
        enable_env=enable_env,
        enable_include=enable_include,
        inherit_from=inherit_from,
    )
    return _verify(data, verify_type, "YAML data")


def _check_format(mode: str) -> SupportedFormats:
    if mode not in FORMATS:
        msg = f"Unsupported format: {mode}"
        raise ValueError(msg)
    return mode


@overload
def load(
    text: YAMLInput,
    mode: SupportedFormats,
    verify_type: None = None,
    resolve_inherit: bool | PathLike = False,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    **kwargs: Any,
) -> Any: ...


@overload
def load[T](
    text: YAMLInput,
    mode: SupportedFormats,
    verify_type: type[T],
    resolve_inherit: bool | PathLike = False,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    **kwargs: Any,
) -> T: ...


def load[T](
    text: YAMLInput,
    mode: SupportedFormats,
    verify_type: type[T] | None = None,
    resolve_inherit: bool | PathLike = False,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    **kwargs: Any,
) -> Any | T:
    """Load data from a string in the given format.

    Args:
        text: The document (a string, bytes or a readable stream).
        mode: Its format: `"yaml"`, `"toml"`, `"json"` or `"ini"`.
        verify_type: Type to verify and convert the result to (supports TypedDict).
        resolve_inherit: Resolve `INHERIT` (needs a named stream, or a directory path
            given here instead of `True`).
        resolve_env_vars: Replace `{env:NAME}` / `{env:NAME:default}` in strings.
        inherit_from: Extra parents below the document's own `INHERIT`.
        **kwargs: For YAML, the options of `load_yaml` (`include_base_path`,
            `jinja_env`, ...). Other formats take none.

    Returns:
        The parsed data, typed according to `verify_type` if given.

    Raises:
        ValueError: Unknown format.
        ParsingError: The text is not valid in the format.
        TypeError: The data doesn't match `verify_type`.
    """
    fmt = _check_format(mode)
    if fmt == "yaml":
        data = _load_yaml(
            text, resolve_inherit=resolve_inherit, inherit_from=inherit_from, **kwargs
        )
        if resolve_env_vars:
            data = _expand_env_vars(data)
    else:
        if kwargs:
            msg = f"unexpected keyword arguments for {fmt}: {', '.join(kwargs)}"
            raise TypeError(msg)
        source, name = _read_input(text)
        reader = Reader()
        location: str | None = None
        if name is not None:
            location = to_location(name, reader)
        elif resolve_inherit is not None and not isinstance(resolve_inherit, bool):
            location = join(to_location(resolve_inherit, reader), _STRING_NAME)
        options = _options(
            reader,
            inherit=bool(resolve_inherit),
            inherit_from=inherit_from,
            expand_env=resolve_env_vars,
        )
        data = _native_load(
            _configz.load, source, fmt, doc_path=name, source=source, location=location, **options
        )
        if fmt == "ini":
            data = _ini_compat(data)
    return _verify(data, verify_type, f"Data loaded from {fmt} format")


def _format_from_path(path: PathLike, location: str) -> SupportedFormats:
    name = location.rstrip("/").rsplit("/", 1)[-1]
    ext = os.path.splitext(name)[1].lower()
    if (fmt := FORMAT_MAPPING.get(ext)) is None:
        msg = f"Could not determine format from file extension: {path}"
        raise ValueError(msg)
    return fmt


@overload
def load_file(
    path: PathLike,
    mode: FormatType = "auto",
    *,
    storage_options: Mapping[str, Any] | None = None,
    verify_type: None = None,
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
) -> Any: ...


@overload
def load_file[T](
    path: PathLike,
    mode: FormatType = "auto",
    *,
    storage_options: Mapping[str, Any] | None = None,
    verify_type: type[T],
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
) -> T: ...


def load_file[T](
    path: PathLike,
    mode: FormatType = "auto",
    *,
    storage_options: Mapping[str, Any] | None = None,
    verify_type: type[T] | None = None,
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
) -> Any | T:
    """Load a file, picking the format from its extension unless `mode` names one.

    Args:
        path: The file (local path, URL or `UPath`; remote ones need `configz[remote]`).
        mode: `"yaml"`, `"toml"`, `"json"`, `"ini"` or `"auto"`.
        storage_options: fsspec options for remote locations.
        verify_type: Type to verify and convert the result to (supports TypedDict).
        resolve_inherit: Resolve `INHERIT` relative to the file's directory.
        resolve_env_vars: Replace `{env:NAME}` / `{env:NAME:default}` in strings.
        inherit_from: Extra parents below the file's own `INHERIT`.

    Returns:
        The parsed data, typed according to `verify_type` if given.

    Raises:
        ValueError: The format is unknown or cannot be determined.
        FileNotFoundError: The file (or a parent) does not exist.
        ParsingError: The file is not valid in its format.
        TypeError: The data doesn't match `verify_type`.
    """
    reader = Reader(storage_options)
    location = to_location(path, reader)
    fmt = _format_from_path(path, location) if mode == "auto" else _check_format(mode)
    options = _options(
        reader, inherit=resolve_inherit, inherit_from=inherit_from, expand_env=resolve_env_vars
    )
    tag_handler = make_tag_handler("unsafe") if fmt == "yaml" else None
    data = _native_load(
        _configz.load_file, location, fmt, doc_path=location, tag_handler=tag_handler, **options
    )
    if resolve_env_vars and fmt == "yaml":
        data = _expand_env_vars(data)
    elif fmt == "ini":
        data = _ini_compat(data)
    return _verify(data, verify_type, f"Data loaded from {fmt} format")


def load_json[T = Any](data: YAMLInput, return_type: type[T] | None = None) -> T:
    """Load JSON (a string, bytes or a readable stream).

    Raises:
        JsonLoadError: The text is not valid JSON.
        TypeError: The data doesn't match `return_type`.
    """
    source, name = _read_input(data)
    result = _native_load(_configz.load, source, "json", doc_path=name, source=source)
    return _verify(result, return_type, "JSON data")


def load_toml[T = dict[str, Any]](
    data: YAMLInput | os.PathLike[str], return_type: type[T] | None = None
) -> T:
    """Load TOML (a string, bytes, a readable stream or a path).

    Raises:
        TomlLoadError: The text is not valid TOML.
        TypeError: The data doesn't match `return_type`.
    """
    if isinstance(data, os.PathLike):
        reader = Reader()
        location = to_location(data, reader)
        result = _native_load(
            _configz.load_file, location, "toml", doc_path=location, reader=reader
        )
    else:
        source, name = _read_input(data)
        result = _native_load(_configz.load, source, "toml", doc_path=name, source=source)
    return _verify(result, return_type, "TOML data")


__all__ = [
    "load",
    "load_file",
    "load_json",
    "load_toml",
    "load_yaml",
    "load_yaml_file",
]
