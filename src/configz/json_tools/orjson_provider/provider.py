"""OrJSON provider implementation."""

import dataclasses
import datetime as dt
from enum import Enum
from io import TextIOWrapper
import json
import re
from typing import Any

from configz.json_tools.base import JsonDumpError, JsonLoadError, JsonProviderBase
from configz.json_tools.stdlib_provider.provider import StdLibProvider
from configz.json_tools.utils import prepare_json_data, prepare_numpy_arrays


# Integers with >= 19 digits can exceed 64 bits; orjson parses those as float64.
_BIG_INT_RE = re.compile(rb"(?<![0-9.])\d{19,}(?![0-9.eE])")
# Every digit as 0, and all that can stand before a number as a comma: finding `,000...` this way is
# many times faster than the regex, which then only has to look at the few texts that have it.
_NUMBER_STARTS = bytes.maketrans(b"123456789[: \t\r\n-", b"000000000,,,,,,,")
_LONG_NUMBER = b"0" * 19


def _may_have_big_int(raw: bytes) -> bool:
    marked = raw.translate(_NUMBER_STARTS)
    if b"," + _LONG_NUMBER not in marked and not marked.startswith(_LONG_NUMBER):
        return False
    return _BIG_INT_RE.search(raw) is not None


def _reject_non_finite_floats(data: Any) -> None:
    """Raise ValueError for NaN and Infinity, which orjson writes as null.

    Encodes with the stdlib, whose C encoder is several times faster than a walk in Python.
    """

    def contents(obj: Any) -> Any:
        if dataclasses.is_dataclass(obj):
            # Like orjson: the instance's attributes, which can be more or fewer than the fields
            values = {f.name: getattr(obj, f.name, None) for f in dataclasses.fields(obj)}
            values = getattr(obj, "__dict__", values)
            return {name: value for name, value in values.items() if not name.startswith("_")}
        if isinstance(obj, Enum):
            return obj.value
        # numpy arrays and scalars
        return obj.tolist() if hasattr(obj, "tolist") else None

    json.dumps(data, allow_nan=False, default=contents)


class OrJsonProvider(JsonProviderBase):
    """OrJSON implementation of the JSON provider interface."""

    @staticmethod
    def load_json(data: str | bytes | TextIOWrapper) -> Any:
        """Load JSON using orjson."""
        import orjson

        try:
            source_content: str | None = None
            raw_bytes: bytes
            match data:
                case TextIOWrapper():
                    text = data.read()
                    source_content = text
                    raw_bytes = text.encode()
                case str():
                    source_content = data
                    raw_bytes = data.encode()
                case bytes():
                    source_content = data.decode(errors="replace")
                    raw_bytes = data
            if _may_have_big_int(raw_bytes):
                return StdLibProvider.load_json(raw_bytes)
            return orjson.loads(raw_bytes)
        except orjson.JSONDecodeError as exc:
            raise JsonLoadError(
                f"Invalid JSON: {exc.msg}",
                line=exc.lineno,
                column=exc.colno,
                source_content=source_content,
            ) from exc

    @staticmethod
    def dump_json(
        data: Any,
        indent: bool = False,
        naive_utc: bool = False,
        serialize_numpy: bool = False,
        sort_keys: bool = False,
    ) -> str:
        """Dump data to JSON string using orjson."""
        import orjson

        def default(obj: Any) -> Any:
            if isinstance(obj, dt.datetime):
                return prepare_json_data(obj, naive_utc=naive_utc).isoformat()
            if isinstance(obj, dt.date | dt.time):
                return obj.isoformat()
            msg = f"Type is not JSON serializable: {type(obj).__name__}"
            raise TypeError(msg)

        try:
            options = orjson.OPT_PASSTHROUGH_DATETIME
            if indent:
                options |= orjson.OPT_INDENT_2
            if serialize_numpy:
                options |= orjson.OPT_SERIALIZE_NUMPY
            if sort_keys:
                options |= orjson.OPT_SORT_KEYS
            try:
                result = orjson.dumps(data, default=default, option=options)
            except TypeError:
                # Refused: normalize what the other backends take too, or get the reason
                if serialize_numpy:
                    data = prepare_numpy_arrays(data)
                data = prepare_json_data(data, naive_utc=naive_utc)
                try:
                    result = orjson.dumps(data, default=default, option=options)
                except TypeError as exc:
                    if "Integer exceeds 64-bit range" in str(exc):
                        return StdLibProvider.dump_json(
                            data,
                            indent=indent,
                            naive_utc=naive_utc,
                            serialize_numpy=serialize_numpy,
                            sort_keys=sort_keys,
                        )
                    raise
            if b"null" in result:
                _reject_non_finite_floats(data)
            return result.decode()
        except (TypeError, ValueError, RecursionError) as exc:
            error_msg = f"Cannot serialize to JSON: {exc}"
            raise JsonDumpError(error_msg) from exc
