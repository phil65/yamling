import configparser
import contextlib
import dataclasses
import enum
import importlib.util
from io import StringIO
import logging
import pathlib
import re
from typing import TYPE_CHECKING, Any, get_args
import uuid

import upath

from configz import consts, exceptions, files, typedefs


if TYPE_CHECKING:
    from upath.types import JoinablePathLike


logger = logging.getLogger(__name__)


def _to_plain(data: Any, *, no_null: bool = False, skip_none: bool = False, path: str = "") -> Any:
    """Convert values which TOML and toon don't know, such as enums and paths, also nested ones.

    Args:
        data: The data to convert. What isn't known here (dates, secrets) stays as it is.
        no_null: Raise an error for `None`
        skip_none: Leave out the keys of mappings whose value is `None`
        path: Where the data is, for the error
    """
    options = {"no_null": no_null, "skip_none": skip_none}
    if importlib.util.find_spec("pydantic"):
        import pydantic

        if isinstance(data, pydantic.BaseModel):
            data = data.model_dump()
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        data = dataclasses.asdict(data)
    match data:
        case None if no_null:
            msg = f"{path} is None, TOML has no such value (`skip_none=True` leaves out such keys)"
            raise exceptions.DumpingError(msg)
        case enum.Enum():
            return _to_plain(data.value, path=path, **options)
        case pathlib.PurePath() | upath.UPath() | uuid.UUID():
            return str(data)
        case dict():
            return {
                (key := k.value if isinstance(k, enum.Enum) else k): _to_plain(
                    value, path=f"{path}.{key}" if path else str(key), **options
                )
                for k, value in data.items()
                if not (skip_none and value is None)
            }
        case list() | tuple() | set() | frozenset():
            if isinstance(data, set | frozenset):
                with contextlib.suppress(TypeError):  # the order of a set changes
                    data = sorted(data)
            return [_to_plain(v, path=f"{path}[{i}]", **options) for i, v in enumerate(data)]
        case _:
            return data


def _to_ini_text(value: Any) -> str:
    return str(value.value if isinstance(value, enum.Enum) else value)


def _check_ini_key(key: str, comment_prefixes: tuple[str, ...]) -> None:
    """Refuse keys which would get lost or belong to something else when the text is read."""
    if not key or key[0].isspace() or "\n" in key or key.startswith(comment_prefixes):
        msg = f"{key!r} can't be a key in an INI file"
        raise exceptions.DumpingError(msg)


def _dump_ini(
    data: Any, flat_format: str | None = None, skip_none: bool = False, **kwargs: Any
) -> str:
    """Dump a dictionary of sections as INI text.

    Args:
        data: The data to dump
        flat_format: The suffix of the file. Allows keys at the top level, which are written
                     before the first section. A ".env" file without sections gets the usual
                     syntax of these files.
        skip_none: Leave out keys whose value is `None`
        **kwargs: Options for the parser
    """
    sections: dict[Any, dict[Any, Any]] = {}
    top_level: dict[Any, Any] = {}
    for key, value in data.items() if isinstance(data, dict) else ():
        if isinstance(value, dict):
            sections[key] = {k: v for k, v in value.items() if not (skip_none and v is None)}
        elif not (skip_none and value is None):
            top_level[key] = value
    if not isinstance(data, dict) or (top_level and flat_format is None):
        msg = "INI format requires dict of dicts structure"
        raise exceptions.DumpingError(msg)
    if top_level and flat_format == files.ENV_SUFFIX:
        if sections:
            msg = "A .env file can't have both sections and names outside of them"
            raise exceptions.DumpingError(msg)
        return _dump_env(top_level)

    kwargs.setdefault("interpolation", None)  # as in `load`
    optionxform = kwargs.pop("optionxform", str)  # keep the keys as they are
    comment_prefixes = tuple(kwargs.get("comment_prefixes", ("#", ";")) or ())
    output = StringIO()
    if top_level:  # with a parser of its own, as [DEFAULT] is written before any other section
        options: dict[str, Any] = kwargs | {"allow_unnamed_section": True, "defaults": None}
        parser = configparser.ConfigParser(**options)
        parser.optionxform = optionxform
        parser.add_section(configparser.UNNAMED_SECTION)
        for key, value in top_level.items():
            _check_ini_key(str(key), (*comment_prefixes, "!", "["))
            parser.set(configparser.UNNAMED_SECTION, str(key), _to_ini_text(value))
        parser.write(output)
    parser = configparser.ConfigParser(**kwargs)
    parser.optionxform = optionxform
    for section, values in sections.items():
        for key in values:
            _check_ini_key(str(key), comment_prefixes)
        parser[str(section)] = {str(k): _to_ini_text(v) for k, v in values.items()}
    parser.write(output)
    return output.getvalue()


_ENV_ESCAPES = {"\\": r"\\", '"': r"\"", "\n": r"\n", "\r": r"\r"}


def _dump_env(data: dict[Any, Any]) -> str:
    """Write `NAME=value` lines, with quotes around values which would be read differently."""
    lines = []
    for key, value in data.items():
        name, text = str(key), _to_ini_text(value)
        if not re.fullmatch(r"[^\s=#'\"]+", name) or name.startswith(("[", ";")):
            msg = f"{name!r} can't be a name in a .env file"
            raise exceptions.DumpingError(msg)
        if not re.fullmatch(r"[^\s'\"#$`\\]*", text):
            if re.search(r"['\n\r]", text):
                text = f'"{re.sub(r'[\\"\n\r]', lambda m: _ENV_ESCAPES[m[0]], text)}"'
            else:  # taken literally, also by programs which replace $NAME
                text = f"'{text}'"
        lines.append(f"{name}={text}\n")
    return "".join(lines)


def dump(data: Any, mode: typedefs.SupportedFormats, **kwargs: Any) -> str:
    """Dump data to a string in the specified format.

    Args:
        data: Data structure to dump (also accepts pydantic v2 models and dataclasses)
        mode: Format to dump the data in ("yaml", "toml", "json", or "ini")
        **kwargs: Additional keyword arguments passed to the underlying dump functions.
                  For TOML and INI, `skip_none=True` leaves out keys whose value is `None`: TOML
                  has no such value (an error by default), and INI gets the text "None".
                  For INI, `optionxform=str.lower` writes the keys in lower case.

    Returns:
        str: String containing the formatted data

    Raises:
        ValueError: If the format is not supported
        DumpingError: If the data cannot be dumped in the specified format
    """
    # Handle pydantic models
    if importlib.util.find_spec("pydantic"):
        import pydantic

        if isinstance(data, pydantic.BaseModel):
            data = data.model_dump()

    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        data = dataclasses.asdict(data)

    match mode:
        case "yaml":
            from yaml import YAMLError

            from configz import dump_yaml

            try:
                return dump_yaml(data, **kwargs)
            except YAMLError as e:
                logger.exception("Failed to dump YAML data")
                msg = f"Failed to dump data to YAML: {e}"
                raise exceptions.DumpingError(msg, e) from e

        case "toml":
            import tomli_w

            try:
                assert isinstance(data, dict)
                data = _to_plain(data, no_null=True, skip_none=kwargs.pop("skip_none", False))
                return tomli_w.dumps(data, **kwargs)
            except exceptions.DumpingError:
                raise
            except Exception as e:
                logger.exception("Failed to dump TOML data")
                msg = f"Failed to dump data to TOML: {e}"
                raise exceptions.DumpingError(msg, e) from e

        case "json":
            import configz

            try:
                indent = kwargs.pop("indent", True)
                return configz.dump_json(data, indent=indent, **kwargs)
            except configz.JsonDumpError as e:
                logger.exception("Failed to dump JSON data with json")
                msg = f"Failed to dump data to JSON: {e}"
                raise exceptions.DumpingError(msg, e) from e

        case "toon":
            import toon

            if not isinstance(data, dict):
                msg = "TOON format requires a dict"
                raise exceptions.DumpingError(msg)
            try:
                return toon.encode(_to_plain(data), **kwargs)
            except (TypeError, ValueError) as e:
                msg = f"Failed to dump data to TOON: {e}"
                raise exceptions.DumpingError(msg, e) from e

        case "ini":
            try:
                return _dump_ini(data, **kwargs)
            except exceptions.DumpingError:
                raise
            except Exception as e:
                logger.exception("Failed to dump INI data")
                msg = f"Failed to dump data to INI: {e}"
                raise exceptions.DumpingError(msg, e) from e

        case _:
            msg = f"Unsupported format: {mode}"
            raise ValueError(msg)


def dump_file(
    data: Any,
    path: JoinablePathLike,
    mode: typedefs.FormatType = "auto",
    overwrite: bool = False,
    create_dirs: bool = False,
    **kwargs: Any,
) -> None:
    """Dump data to a file, automatically detecting the format from extension if needed.

    Args:
        data: Data structure to dump
        path: Path to the file to write
        mode: Format to write the file in ("yaml", "toml", "json", "ini" or "auto")
        overwrite: Whether to overwrite the file if it already exists
        create_dirs: Whether to create parent directories if they don't exist
        **kwargs: Additional keyword arguments passed to the underlying dump functions

    Raises:
        ValueError: If the format cannot be determined or is not supported
        DumpingError: If the data cannot be dumped or the file cannot be written
    """
    from upathtools import to_upath

    path_obj = to_upath(path)

    # Determine format from extension if auto mode
    if mode == "auto":
        detected_mode = consts.FORMAT_MAPPING.get(files.get_format_suffix(path_obj))
        if detected_mode is None:
            msg = f"Could not determine format from file extension: {path}"
            raise ValueError(msg)
        mode = detected_mode

    # At this point, mode can't be "auto"
    if mode not in get_args(typedefs.SupportedFormats):
        msg = f"Unsupported format: {mode}"
        raise ValueError(msg)

    try:
        if mode == "ini":  # as in `load_file`
            kwargs.setdefault("flat_format", files.get_format_suffix(path_obj))
        text = dump(data, mode, **kwargs)
        file_path = to_upath(path)
        if file_path.exists() and not overwrite:
            msg = f"File already exists: {path}"
            raise FileExistsError(msg)  # noqa: TRY301
        if create_dirs:
            file_path.parent.mkdir(parents=True, exist_ok=True)
        elif not file_path.parent.exists():
            msg = f"Directory does not exist: {file_path.parent}"
            raise exceptions.DumpingError(msg)  # noqa: TRY301
        file_path.write_text(text, encoding="utf-8")

    except (OSError, PermissionError) as e:
        logger.exception("Failed to write file %r", path)
        msg = f"Failed to write file {path}: {e!s}"
        raise exceptions.DumpingError(msg, e) from e
    except Exception as e:
        logger.exception("Failed to dump data to %r as %s", path, mode)
        msg = f"Failed to dump data to {path} as {mode} format: {e!s}"
        raise exceptions.DumpingError(msg, e) from e
