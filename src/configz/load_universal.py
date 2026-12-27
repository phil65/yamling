import configparser
import logging
import os
import re
from typing import TYPE_CHECKING, Any, get_args, overload

import upath
from upathtools import to_upath

from configz import consts, deepmerge, exceptions, files, typedefs, verify


if TYPE_CHECKING:
    from upath.types import JoinablePathLike

logger = logging.getLogger(__name__)

ENV_VAR_PATTERN = re.compile(r"\{env:([^:}]+)(?::([^}]*))?\}")
# What is not closed is one token up to the end of the text, which the JSON parser then refuses
_JSONC_STRING = r'"(?:\\.|[^"\\])*+"?'
_JSONC_TOKEN_RE = re.compile(rf"{_JSONC_STRING}|//[^\r\n]*|/\*.*?(\*/|\Z)", re.DOTALL)
# A comma right after an opening bracket is not a trailing one, and stays for the parser to refuse
_JSONC_TRAILING_COMMA_RE = re.compile(rf"{_JSONC_STRING}|[\[{{]\s*,|(,)(?=\s*[}}\]])", re.DOTALL)


def _strip_jsonc(text: str) -> str:
    """Strip ``//`` and ``/* ... */`` comments and trailing commas outside JSON strings."""

    def _replace_comment(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith('"') or match.group(1) == "":
            return token
        return "".join(ch if ch in "\r\n" else " " for ch in token)

    no_comments = _JSONC_TOKEN_RE.sub(_replace_comment, text)
    return _JSONC_TRAILING_COMMA_RE.sub(
        lambda m: " " if m.group(1) else m.group(0),
        no_comments,
    )


def _parse_ini(text: str, flat_format: str | None = None, **kwargs: Any) -> dict[str, Any]:
    """Parse INI text into a dictionary, with the keys before any section at the top level.

    Args:
        text: The text to parse
        flat_format: ".env" or ".properties" for the rules of these files, which apply when
                     the text does not start with a section
        **kwargs: Options for the parser
    """
    # A "%" is usually meant literally: no interpolation unless the caller asks for it
    kwargs.setdefault("interpolation", None)
    optionxform = kwargs.pop("optionxform", None)  # no argument of the parser
    parser = configparser.ConfigParser(**kwargs)
    if optionxform:
        parser.optionxform = optionxform
    top_level: dict[str, str] = {}
    try:
        parser.read_string(text)
    except configparser.MissingSectionHeaderError:
        if flat_format == ".env":
            return _parse_env(text)
        if flat_format == ".properties":  # the last one of several equal keys counts
            kwargs |= {"comment_prefixes": ("#", ";", "!"), "strict": False}
        parser = configparser.ConfigParser(allow_unnamed_section=True, **kwargs)
        if flat_format == ".properties":
            optionxform = optionxform or str
        if optionxform:
            parser.optionxform = optionxform  # ty: ignore[invalid-assignment]
        parser.read_string(text)
        unnamed = configparser.UNNAMED_SECTION
        # `items` also has the defaults, `remove_option` tells whether a key is the section's own
        items = parser.items(unnamed)
        top_level = {key: value for key, value in items if parser.remove_option(unnamed, key)}
        parser.remove_section(unnamed)

    sections: dict[str, Any] = {}
    if defaults := parser.defaults():  # `items` also applies them to each section
        sections[parser.default_section] = dict(defaults)
    sections |= {section: dict(parser.items(section)) for section in parser.sections()}
    if ambiguous := top_level.keys() & sections.keys():
        msg = f"{min(ambiguous)!r} is both a key and a section"
        raise configparser.Error(msg)
    return top_level | sections


_ENV_ASSIGNMENT = re.compile(r"(?:export\s+)?([^\s=#'\"]+)\s*=\s*(.*)")
_ENV_QUOTED = {"'": re.compile(r"([^']*+)'"), '"': re.compile(r'((?:[^"\\]|\\.)*+)"')}
_ENV_ESCAPES = {"n": "\n", "r": "\r", "t": "\t"}


def _parse_env(text: str) -> dict[str, str]:
    r"""Parse the usual syntax of `.env` files, where the last one of several equal names counts.

    That is `NAME=value`, with an optional `export` and comments. Values in quotes can have
    several lines, and escapes like `\n` if they are double quotes. `$NAME` is not replaced.
    """
    data: dict[str, str] = {}
    lines = iter(enumerate(text.replace("\r\n", "\n").split("\n"), start=1))
    for number, line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if (match := _ENV_ASSIGNMENT.fullmatch(line.lstrip())) is None:
            msg = f"line {number} is not an assignment"
            raise configparser.Error(msg)
        name, value = match.groups()
        if value.startswith(("'", '"')):
            quote, last, parts = value[0], value[1:], []
            while (closed := _ENV_QUOTED[quote].match(last)) is None:
                parts.append(last)
                if (following := next(lines, None)) is None:
                    msg = f"the quote in line {number} is not closed"
                    raise configparser.Error(msg)
                last = following[1]
            if not re.match(r"\s*(#|$)", last[closed.end() :]):
                msg = f"unexpected text after the quotes which start in line {number}"
                raise configparser.Error(msg)
            value = "\n".join([*parts, closed[1]])
            if quote == '"':
                value = re.sub(r"\\(.)", lambda m: _ENV_ESCAPES.get(m[1], m[1]), value)
        else:
            value = re.split(r"(?:^|\s)#", value, maxsplit=1)[0].rstrip()
        data[name] = value
    return data


def _resolve_inherit(
    data: Any,
    base_dir: JoinablePathLike | None,
    mode: typedefs.SupportedFormats,
    inherit_from: list[str] | str | None = None,
    resolve_env_vars: bool = False,
    load_kwargs: dict[str, Any] | None = None,
    load_kwargs_mode: typedefs.SupportedFormats | None = None,
) -> Any:
    """Resolve INHERIT directive in YAML data.

    Args:
        data: The loaded YAML data
        base_dir: Directory to resolve inherited paths from. Without it, the INHERIT directive
                  is ignored and `inherit_from` is relative to the working directory.
        mode: YAML loader mode or YAML loader class
        inherit_from: Additional paths to inherit from. These form the base layer,
                      meaning explicit INHERIT directives in the file take precedence.
        resolve_env_vars: Whether to resolve {env:VAR_NAME} patterns in the parent files
        load_kwargs: Extra keyword arguments to pass when loading parent files of the same format
        load_kwargs_mode: Format that `load_kwargs` belong to

    Returns:
        Merged configuration data
    """
    if data is None and inherit_from:  # an empty document
        data = {}
    if not isinstance(data, dict) or (base_dir is None and not inherit_from):
        return data

    if base_dir is None:
        parent_path, base_dir = None, "."
    else:
        parent_path = data.pop("INHERIT", None)

    # Build combined inheritance chain: inherit_from is base, INHERIT has priority
    file_paths: list[str] = []

    # Add inherit_from first (processed last = true base layer)
    if inherit_from:
        if isinstance(inherit_from, str):
            file_paths.append(inherit_from)
        else:
            file_paths.extend(inherit_from)

    # Add explicit INHERIT paths (higher priority, processed earlier)
    if parent_path:
        if isinstance(parent_path, str):
            file_paths.append(parent_path)
        else:
            file_paths.extend(parent_path)

    if not file_paths:
        return data

    base_dir = to_upath(base_dir)
    context = deepmerge.DeepMerger()
    # Process inheritance in reverse order (last file is base configuration)
    for p_path in reversed(file_paths):
        p_upath = upath.UPath(p_path)
        parent_mode = consts.FORMAT_MAPPING.get(files.get_format_suffix(p_upath), mode)
        parent_cfg = base_dir / p_path if not p_upath.is_absolute() else p_upath
        logger.debug("Loading parent configuration file %r relative to %r", parent_cfg, base_dir)
        parent_data = _load_file(
            parent_cfg,
            mode=parent_mode,
            resolve_inherit=True,
            resolve_env_vars=resolve_env_vars,
            load_kwargs=load_kwargs,
            load_kwargs_mode=load_kwargs_mode,
        )
        if parent_data is not None:  # an empty file
            data = context.merge(data, parent_data)

    return data


def _resolve_env_vars(data: Any) -> Any:
    """Resolve environment variables in data using {env:VAR_NAME} or {env:VAR_NAME:default} syntax.

    Args:
        data: The data structure to resolve environment variables in

    Returns:
        Data with environment variables resolved
    """
    if isinstance(data, str):

        def replace_env(match: re.Match[str]) -> str:
            var_name, default_value = match.group(1), match.group(2)
            if var_name in os.environ:
                return os.environ[var_name]
            # `{env:VAR:}` has an empty default; `{env:VAR}` stays as it is
            return match.group(0) if default_value is None else default_value

        return ENV_VAR_PATTERN.sub(replace_env, data)

    if isinstance(data, dict):
        return {key: _resolve_env_vars(value) for key, value in data.items()}

    if isinstance(data, list):
        return [_resolve_env_vars(item) for item in data]

    return data


@overload
def load(
    text: str,
    mode: typedefs.SupportedFormats,
    verify_type: None = None,
    resolve_inherit: bool | JoinablePathLike = False,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    **kwargs: Any,
) -> Any: ...


@overload
def load[T](
    text: str,
    mode: typedefs.SupportedFormats,
    verify_type: type[T],
    resolve_inherit: bool | JoinablePathLike = False,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    **kwargs: Any,
) -> T: ...


def load[T](
    text: str,
    mode: typedefs.SupportedFormats,
    verify_type: type[T] | None = None,
    resolve_inherit: bool | JoinablePathLike = False,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    **kwargs: Any,
) -> Any | T:
    """Load data from a string in the specified format.

    Args:
        text: String containing data in the specified format
        mode: Format of the input data ("yaml", "toml", "json", or "ini")
        verify_type: Type to verify and cast the output to (supports TypedDict)
        resolve_inherit: Whether to resolve inheritance in the loaded data
        resolve_env_vars: Whether to resolve {env:VAR_NAME} or {env:VAR_NAME:default} patterns
        inherit_from: Additional paths to inherit from, relative to the `resolve_inherit`
                      directory, or else to the working directory. These form the base layer,
                      meaning explicit INHERIT directives in the file take precedence.
        **kwargs: Additional keyword arguments passed to the underlying load functions.
                  For INI also `optionxform`: by default, all keys become lower case, `str`
                  keeps them as they are.

    Returns:
        Parsed data structure, typed according to verify_type if provided

    Raises:
        ValueError: If the format is not supported
        ParsingError: If the text cannot be parsed in the specified format
        TypeError: If verify_type is provided and the loaded data doesn't match

    Example:
        ```python
        from typing import TypedDict

        class Config(TypedDict):
            name: str
            port: int

        # Without type verification
        data = load("key: value", mode="yaml")

        # With TypedDict verification
        config = load('{"name": "test", "port": 8080}', mode="json", verify_type=Config)
        ```
    """
    match mode:
        case "yaml":
            from yaml import YAMLError

            from configz.yaml_tools.yaml_loaders import load_yaml

            try:
                data = load_yaml(text, **kwargs)
            except YAMLError as e:
                logger.exception("Failed to load YAML data")
                msg = f"Failed to parse YAML data: {e}"
                raise exceptions.ParsingError(msg, e) from e

        case "toml":
            import tomllib

            try:
                data = tomllib.loads(text, **kwargs)
            except ValueError as e:  # TOMLDecodeError, or a number with too many digits
                logger.exception("Failed to load TOML data")
                msg = f"Failed to parse TOML data: {e}"
                raise exceptions.ParsingError(msg, e) from e

        case "json":
            import configz

            try:
                data = configz.load_json(text, **kwargs)
            except configz.JsonLoadError as e:
                logger.exception("Failed to load JSON data with json")
                msg = f"Failed to parse JSON data: {e}"
                raise exceptions.ParsingError(msg, e) from e

        case "toon":
            import toon

            try:
                data = toon.decode(text, **kwargs)
            except toon.ToonDecodeError as e:
                msg = f"Failed to parse TOON data: {e}"
                raise exceptions.ParsingError(msg, e) from e

        case "ini":
            try:
                data = _parse_ini(text, **kwargs)
            except (
                configparser.Error,
                configparser.ParsingError,
                configparser.MissingSectionHeaderError,
            ) as e:
                logger.exception("Failed to load INI data")
                msg = f"Failed to parse INI data: {e}"
                raise exceptions.ParsingError(msg, e) from e

        case _:
            msg = f"Unsupported format: {mode}"
            raise ValueError(msg)

    if resolve_env_vars:
        data = _resolve_env_vars(data)

    if resolve_inherit or inherit_from:
        if isinstance(text, typedefs.NamedStream) and isinstance(text.name, str):
            base_dir = upath.UPath(text.name).parent
        elif resolve_inherit is not None and not isinstance(resolve_inherit, bool):
            base_dir = to_upath(resolve_inherit)
        else:
            base_dir = None
        if base_dir or inherit_from:
            data = _resolve_inherit(
                data,
                base_dir,
                mode=mode,
                inherit_from=inherit_from,
                resolve_env_vars=resolve_env_vars,
                load_kwargs=kwargs or None,
                load_kwargs_mode=mode if kwargs else None,
            )

    if verify_type is not None:
        try:
            return verify.verify_type(data, verify_type)
        except TypeError as e:
            msg = f"Data loaded from {mode} format doesn't match expected type: {e}"
            raise TypeError(msg) from e
    return data


def _load_file[T](
    path: JoinablePathLike,
    mode: typedefs.FormatType = "auto",
    *,
    storage_options: dict[str, Any] | None = None,
    verify_type: type[T] | None = None,
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
    load_kwargs: dict[str, Any] | None = None,
    load_kwargs_mode: typedefs.SupportedFormats | None = None,
) -> Any | T:
    import upath

    if isinstance(path, upath.UPath) and not storage_options:
        path_obj = path
    else:
        p = os.fspath(path) if isinstance(path, os.PathLike) else path
        path_obj = upath.UPath(p, **storage_options or {})

    # Determine format from extension if auto mode
    ext = files.get_format_suffix(path_obj)
    if mode == "auto":
        detected_mode = consts.FORMAT_MAPPING.get(ext)
        if detected_mode is None:
            msg = f"Could not determine format from file extension: {path}"
            raise ValueError(msg)
        mode = detected_mode

    # At this point, mode can't be "auto"
    if mode not in get_args(typedefs.SupportedFormats):
        msg = f"Unsupported format: {mode}"
        raise ValueError(msg)

    try:
        text = path_obj.read_text(encoding="utf-8-sig")  # tolerate a BOM (Windows editors)
        if mode == "json" and ext == ".jsonc":
            text = _strip_jsonc(text)
        effective_kwargs = dict(load_kwargs) if load_kwargs and load_kwargs_mode == mode else {}
        if mode == "ini":
            effective_kwargs["flat_format"] = ext
        data = load(text, mode, resolve_env_vars=resolve_env_vars, **effective_kwargs)
        if resolve_inherit or inherit_from:
            data = _resolve_inherit(
                data,
                path_obj.parent,
                mode=mode,
                inherit_from=inherit_from,
                resolve_env_vars=resolve_env_vars,
                load_kwargs=load_kwargs,
                load_kwargs_mode=load_kwargs_mode,
            )
        if verify_type is not None:  # after the inheritance: parents may add required keys
            try:
                data = verify.verify_type(data, verify_type)
            except TypeError as e:
                msg = f"Data loaded from {path} doesn't match expected type: {e}"
                raise TypeError(msg) from e
    except (OSError, FileNotFoundError, PermissionError) as e:
        logger.exception("Failed to read file %r", path)
        msg = f"Failed to read file {path}: {e!s}"
        raise
    except Exception as e:
        logger.exception("Failed to load file %r as %s", path, mode)
        msg = f"Failed to load {path} as {mode} format: {e!s}"
        raise
    else:
        return data


@overload
def load_file(
    path: JoinablePathLike,
    mode: typedefs.FormatType = "auto",
    *,
    storage_options: dict[str, Any] | None = None,
    verify_type: None = None,
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
) -> Any: ...


@overload
def load_file[T](
    path: JoinablePathLike,
    mode: typedefs.FormatType = "auto",
    *,
    storage_options: dict[str, Any] | None = None,
    verify_type: type[T],
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
) -> T: ...


def load_file[T](
    path: JoinablePathLike,
    mode: typedefs.FormatType = "auto",
    *,
    storage_options: dict[str, Any] | None = None,
    verify_type: type[T] | None = None,
    resolve_inherit: bool = True,
    resolve_env_vars: bool = False,
    inherit_from: list[str] | str | None = None,
) -> Any | T:
    """Load data from a file, automatically detecting the format from extension if needed.

    Args:
        path: Path to the file to load
        mode: Format of the file ("yaml", "toml", "json", "ini" or "auto")
        storage_options: Additional keyword arguments to pass to the fsspec backend
        verify_type: Type to verify and cast the output to (supports TypedDict)
        resolve_inherit: Whether to resolve inheritance in the loaded data
        resolve_env_vars: Whether to resolve {env:VAR_NAME} or {env:VAR_NAME:default} patterns
        inherit_from: Additional paths to inherit from. These form the base layer,
                      meaning explicit INHERIT directives in the file take precedence.

    Returns:
        Parsed data structure, typed according to verify_type if provided

    Raises:
        ValueError: If the format cannot be determined or is not supported
        OSError: If the file cannot be read
        FileNotFoundError: If the file does not exist
        PermissionError: If file permissions prevent reading
        ParsingError: If the text cannot be parsed in the specified format
        TypeError: If verify_type is provided and the loaded data doesn't match

    Example:
        ```python
        from typing import TypedDict

        class ServerConfig(TypedDict):
            host: str
            port: int
            debug: bool

        # Auto-detect format and return as Any
        data = load_file("config.yml")

        # Specify format and verify as TypedDict
        config = load_file(
            "config.json",
            mode="json",
            verify_type=ServerConfig
        )
        ```
    """
    return _load_file(
        path,
        mode=mode,
        storage_options=storage_options,
        verify_type=verify_type,
        resolve_inherit=resolve_inherit,
        resolve_env_vars=resolve_env_vars,
        inherit_from=inherit_from,
    )


if __name__ == "__main__":
    from typing import TypedDict

    class Config(TypedDict):
        host: str
        port: int
        debug: bool

    json_str = '{"host": "localhost", "port": 8080, "debug": true}'
    config = load(json_str, mode="json", verify_type=Config)
