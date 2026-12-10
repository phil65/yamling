"""Dumping: `dump`, `dump_file`, `dump_yaml`, `dump_json`, `dump_toml`."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from configz import _configz
from configz._io import is_url
from configz._plain import to_plain
from configz.exceptions import DumpingError, translate
from configz.typedefs import FORMAT_MAPPING, FORMATS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from configz.typedefs import FormatType, PathLike, SupportedFormats


def _native_dump(data: Any, fmt: SupportedFormats, **options: Any) -> str:
    try:
        return _configz.dump(data, fmt, **options)
    except _configz.ConfigzError as e:
        raise translate(e) from None


def dump_yaml(
    obj: Any,
    class_mappings: Mapping[type, Callable[[Any], Any]] | None = None,
    indent: int | None = None,
    default_flow_style: bool | None = None,
    allow_unicode: bool | None = None,
    *,
    sort_keys: bool = False,
) -> str:
    """Dump data to a YAML string (block style, keys in insertion order).

    Args:
        obj: Data to dump. Pydantic models, dataclasses, enums, paths and datetimes are
             converted to plain data first.
        class_mappings: Classes to convert before dumping, `{OrderedDict: dict}`: each
             instance of a key class is passed to the value (a type or function).
        indent: Spaces per level (default 2).
        default_flow_style: `True`: write collections in flow style (`{a: 1}`).
        allow_unicode: `False`: escape non-ASCII characters (default: write them as-is).
        sort_keys: Sort mapping keys.

    Raises:
        DumpingError: The data cannot be represented.
    """
    data = to_plain(obj, class_mappings)
    return _native_dump(
        data,
        "yaml",
        indent=indent,
        sort_keys=sort_keys,
        flow_style=bool(default_flow_style),
        allow_unicode=allow_unicode is not False,
    )


def dump_json(
    data: Any,
    indent: bool | int = False,
    naive_utc: bool = False,
    serialize_numpy: bool = False,
    sort_keys: bool = False,
    *,
    allow_unicode: bool = True,
) -> str:
    """Serialize data to a JSON string.

    Args:
        data: The data (pydantic models, dataclasses, enums, paths and datetimes are
              converted first; datetimes become ISO 8601 strings).
        indent: `True` (2 spaces) or a number of spaces; `False`: one line.
        naive_utc: Write naive datetimes as UTC (`+00:00`).
        serialize_numpy: Convert objects with a `tolist()` method (numpy arrays).
        sort_keys: Sort mapping keys.
        allow_unicode: `False`: escape non-ASCII characters as `\\uXXXX`.

    Raises:
        JsonDumpError: The data cannot be represented in JSON.
    """
    plain = to_plain(data, naive_utc=naive_utc, serialize_numpy=serialize_numpy)
    spaces = (2 if indent else None) if isinstance(indent, bool) else indent
    return _native_dump(
        plain, "json", indent=spaces, sort_keys=sort_keys, allow_unicode=allow_unicode
    )


def dump_toml(data: Any, *, sort_keys: bool = False) -> str:
    """Serialize a mapping to a TOML string.

    Raises:
        TomlDumpError: The data cannot be represented in TOML (not a mapping, a `None`).
    """
    return _native_dump(to_plain(data), "toml", sort_keys=sort_keys)


def _dump_ini(data: Any) -> str:
    plain = to_plain(data)
    if not isinstance(plain, dict) or not all(isinstance(v, dict) for v in plain.values()):
        msg = "INI format requires dict of dicts structure"
        raise DumpingError(msg)
    return _native_dump(plain, "ini")


def dump(data: Any, mode: SupportedFormats, **kwargs: Any) -> str:
    """Dump data to a string in the given format.

    Args:
        data: The data (pydantic models and dataclasses are accepted too).
        mode: `"yaml"`, `"toml"`, `"json"` or `"ini"`.
        **kwargs: Options of the format's dump function (`dump_yaml`, `dump_json`,
            `dump_toml`); INI takes none.

    Raises:
        ValueError: Unknown format.
        DumpingError: The data cannot be dumped in the format.
    """
    match mode:
        case "yaml":
            return dump_yaml(data, **kwargs)
        case "json":
            kwargs.setdefault("indent", True)
            return dump_json(data, **kwargs)
        case "toml":
            return dump_toml(data, **kwargs)
        case "ini":
            if kwargs:
                msg = f"unexpected keyword arguments for ini: {', '.join(kwargs)}"
                raise TypeError(msg)
            return _dump_ini(data)
    msg = f"Unsupported format: {mode}"
    raise ValueError(msg)


def _upath(path: Any) -> Any:
    try:
        from upath import UPath
    except ImportError as e:
        msg = f"writing {path!s} needs universal_pathlib: pip install 'configz[remote]'"
        raise ImportError(msg) from e
    return path if isinstance(path, UPath) else UPath(path)


def dump_file(
    data: Any,
    path: PathLike,
    mode: FormatType = "auto",
    overwrite: bool = False,
    create_dirs: bool = False,
    **kwargs: Any,
) -> None:
    """Dump data to a file, picking the format from the extension unless `mode` names one.

    Args:
        data: The data to write.
        path: The file (local path, URL or `UPath`; remote ones need `configz[remote]`).
        mode: `"yaml"`, `"toml"`, `"json"`, `"ini"` or `"auto"`.
        overwrite: Replace an existing file.
        create_dirs: Create missing parent directories.
        **kwargs: Options of the format's dump function.

    Raises:
        ValueError: The format is unknown or cannot be determined.
        DumpingError: The data cannot be dumped or the file cannot be written.
    """
    remote = hasattr(path, "fs") or is_url(os.fspath(path))
    file_path: Any = _upath(path) if remote else Path(path)
    if mode == "auto":
        detected = FORMAT_MAPPING.get(file_path.suffix.lower())
        if detected is None:
            msg = f"Could not determine format from file extension: {path}"
            raise ValueError(msg)
        mode = detected
    if mode not in FORMATS:
        msg = f"Unsupported format: {mode}"
        raise ValueError(msg)
    text = dump(data, mode, **kwargs)
    try:
        _write(file_path, text, overwrite=overwrite, create_dirs=create_dirs)
    except DumpingError:
        raise
    except OSError as e:
        msg = f"Failed to write file {path}: {e!s}"
        raise DumpingError(msg, e) from e


def _write(file_path: Any, text: str, *, overwrite: bool, create_dirs: bool) -> None:
    if file_path.exists() and not overwrite:
        msg = f"File already exists: {file_path}"
        raise FileExistsError(msg)
    if create_dirs:
        file_path.parent.mkdir(parents=True, exist_ok=True)
    elif not file_path.parent.exists():
        msg = f"Directory does not exist: {file_path.parent}"
        raise DumpingError(msg)
    file_path.write_text(text, encoding="utf-8")
