"""OrJSON provider implementation."""

from io import TextIOWrapper
import re
from typing import Any

from configz.json_tools.base import JsonDumpError, JsonLoadError, JsonProviderBase
from configz.json_tools.stdlib_provider.provider import StdLibProvider
from configz.json_tools.utils import prepare_json_data


# Integers with >= 19 digits can exceed 64 bits; orjson parses those as float64.
_BIG_INT_RE = re.compile(rb"(?<![0-9.])\d{19,}(?![0-9.eE])")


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
            if _BIG_INT_RE.search(raw_bytes) is not None:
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

        try:
            data = prepare_json_data(data, naive_utc=naive_utc)
            options = 0
            if indent:
                options = orjson.OPT_INDENT_2
            if naive_utc:
                options |= orjson.OPT_NAIVE_UTC
            if serialize_numpy:
                options |= orjson.OPT_SERIALIZE_NUMPY
            if sort_keys:
                options |= orjson.OPT_SORT_KEYS
            try:
                result = orjson.dumps(data, option=options)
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
            return result.decode()
        except (TypeError, ValueError) as exc:
            error_msg = f"Cannot serialize to JSON: {exc}"
            raise JsonDumpError(error_msg) from exc
