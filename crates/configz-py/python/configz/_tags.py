"""Tags the core leaves to the host: PyYAML's `!!python/...` family and `YAMLParser` tags.

The native loader calls the handler built here with `(tag, value)` for every node that
still carries a tag (bottom-up, so `value` is already converted). `NotImplemented` means
"unknown tag" and makes the loader raise a `YAMLError` that points at the node.
"""

from __future__ import annotations

import base64
import builtins
import importlib
import math
import sys
from typing import TYPE_CHECKING, Any

from configz.exceptions import YAMLError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from configz.typedefs import LoaderStr


PYTHON_PREFIX = "tag:yaml.org,2002:python/"
MODES: tuple[LoaderStr, ...] = ("unsafe", "full", "safe")
_TRUE = {"true", "yes", "on", "y"}
_FALSE = {"false", "no", "off", "n"}


def _scalar(tag: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool | int | float):
        return str(value).lower() if isinstance(value, bool) else str(value)
    msg = f"expected a scalar value for the tag '{tag}', got {type(value).__name__}"
    raise YAMLError(msg)


def _bool(tag: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = _scalar(tag, value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    msg = f"invalid boolean for the tag '{tag}': {value!r}"
    raise YAMLError(msg)


def _float(tag: str, value: Any) -> float:
    text = _scalar(tag, value).strip().lower().replace("_", "")
    specials = {".inf": math.inf, "+.inf": math.inf, "-.inf": -math.inf, ".nan": math.nan}
    if text in specials:
        return specials[text]
    try:
        return float(text)
    except ValueError:
        msg = f"invalid float for the tag '{tag}': {value!r}"
        raise YAMLError(msg) from None


def _int(tag: str, value: Any) -> int:
    text = _scalar(tag, value).strip().replace("_", "")
    try:
        return int(text, 0)
    except ValueError:
        msg = f"invalid integer for the tag '{tag}': {value!r}"
        raise YAMLError(msg) from None


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value)


def _empty(tag: str, value: Any) -> None:
    if not _is_empty(value):
        msg = f"expected the empty value for the tag '{tag}', but found {value!r}"
        raise YAMLError(msg)


def _import(module_name: str, unsafe: bool, tag: str) -> Any:
    if not unsafe and module_name not in sys.modules:
        msg = f"module {module_name!r} is not imported (mode 'full' does not import modules)"
        raise YAMLError(msg)
    try:
        return importlib.import_module(module_name)
    except ImportError as e:
        msg = f"cannot find module {module_name!r} for the tag '{tag}': {e}"
        raise YAMLError(msg) from e


def find_name(name: str, unsafe: bool, tag: str) -> Any:
    """`os.path.join` -> the object; a name without a module is a builtin."""
    if not name:
        msg = f"expected a non-empty name in the tag '{tag}'"
        raise YAMLError(msg)
    module_name, _, object_name = name.rpartition(".")
    module = _import(module_name, unsafe, tag) if module_name else builtins
    try:
        return getattr(module, object_name)
    except AttributeError:
        msg = f"cannot find {object_name!r} in the module {module.__name__!r} (tag '{tag}')"
        raise YAMLError(msg) from None


def _set_state(instance: Any, state: Any) -> None:
    if hasattr(instance, "__setstate__") and not isinstance(state, dict):
        instance.__setstate__(state)
        return
    slot_state: dict[str, Any] = {}
    if isinstance(state, tuple) and len(state) == 2:
        state, slot_state = state
    if hasattr(instance, "__dict__"):
        instance.__dict__.update(state or {})
    elif state:
        slot_state.update(state)
    for key, value in (slot_state or {}).items():
        setattr(instance, key, value)


def _make_object(cls: Any, value: Any, *, new: bool, tag: str) -> Any:
    """`python/object/apply` (`new=False`) and `python/object/new` (`new=True`)."""
    if isinstance(value, list):
        args, kwds, state, listitems, dictitems = value, {}, {}, [], {}
    elif isinstance(value, dict):
        args = value.get("args", [])
        kwds = value.get("kwds", {})
        state = value.get("state", {})
        listitems = value.get("listitems", [])
        dictitems = value.get("dictitems", {})
    else:
        msg = f"expected a sequence or a mapping for the tag '{tag}', got {type(value).__name__}"
        raise YAMLError(msg)
    if new and isinstance(cls, type):
        instance = cls.__new__(cls, *args, **kwds)
    else:
        instance = cls(*args, **kwds)
    if state:
        _set_state(instance, state)
    if listitems:
        instance.extend(listitems)
    if dictitems:
        for key, item in dictitems.items():
            instance[key] = item
    return instance


def construct_python(tag: str, value: Any, *, unsafe: bool) -> Any:  # ruff: ignore[too-many-return-statements, too-many-branches]
    """Build the object a `tag:yaml.org,2002:python/...` tag describes."""
    kind, _, name = tag.removeprefix(PYTHON_PREFIX).partition(":")
    match kind:
        case "none":
            _empty(tag, value)
            return None
        case "bool":
            return _bool(tag, value)
        case "str" | "unicode":
            return _scalar(tag, value)
        case "bytes":
            return base64.decodebytes(_scalar(tag, value).encode("ascii"))
        case "int" | "long":
            return _int(tag, value)
        case "float":
            return _float(tag, value)
        case "complex":
            return complex(_scalar(tag, value).replace(" ", ""))
        case "list" if isinstance(value, list | tuple):  # a tuple when used as a key
            return list(value)
        case "tuple" if isinstance(value, list | tuple):
            return tuple(value)
        case "dict" if isinstance(value, dict):
            return value
        case "name":
            _empty(tag, value)
            return find_name(name, unsafe, tag)
        case "module":
            _empty(tag, value)
            return _import(name, unsafe, tag)
        case "object" if unsafe:
            cls = find_name(name, unsafe, tag)
            instance = cls.__new__(cls)
            if not _is_empty(value):
                _set_state(instance, value)
            return instance
        case "object/new" if unsafe:
            return _make_object(find_name(name, unsafe, tag), value, new=True, tag=tag)
        case "object/apply" if unsafe:
            return _make_object(find_name(name, unsafe, tag), value, new=False, tag=tag)
    return NotImplemented


def make_tag_handler(
    mode: LoaderStr,
    handlers: Mapping[str, Callable[[Any], Any]] | None = None,
) -> Callable[[str, Any], Any]:
    """The `tag_handler` for the native loader: `handlers` (full tag -> function)
    first, then the `!!python/...` tags the `mode` allows."""
    if mode not in MODES:
        msg = f"mode must be one of {', '.join(MODES)}, got {mode!r}"
        raise ValueError(msg)
    python_tags = mode != "safe"
    unsafe = mode == "unsafe"

    def handle(tag: str, value: Any) -> Any:
        if handlers and (handler := handlers.get(tag)) is not None:
            return handler(value)
        if python_tags and tag.startswith(PYTHON_PREFIX):
            return construct_python(tag, value, unsafe=unsafe)
        return NotImplemented

    return handle
