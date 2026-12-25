"""Standard library JSON provider implementation."""

import datetime as dt
from io import TextIOWrapper
import json
from typing import Any

from configz.json_tools.base import JsonDumpError, JsonLoadError, JsonProviderBase
from configz.json_tools.utils import prepare_json_data, prepare_numpy_arrays


def _reject_non_finite_constant(constant: str) -> Any:
    msg = f"Non-standard JSON constant is not allowed: {constant}"
    raise ValueError(msg)


class StdLibProvider(JsonProviderBase):
    """Standard library implementation of the JSON provider interface."""

    @staticmethod
    def load_json(data: str | bytes | TextIOWrapper) -> Any:
        """Load JSON using stdlib json."""
        source_content: str | None = None
        try:
            match data:
                case TextIOWrapper():
                    data = data.read()
                    source_content = data
                case bytes():
                    source_content = data.decode(errors="replace")
                    data = data.decode()
                case str():
                    source_content = data
            return json.loads(data, parse_constant=_reject_non_finite_constant)
        except json.JSONDecodeError as exc:
            raise JsonLoadError(
                f"Invalid JSON: {exc.msg}",
                line=exc.lineno,
                column=exc.colno,
                source_content=source_content,
            ) from exc
        except ValueError as exc:
            raise JsonLoadError(
                f"Invalid JSON: {exc}",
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
        """Dump data to JSON string using stdlib json."""
        try:
            # Convert numpy scalars/arrays before validation so non-finite floats are caught
            if serialize_numpy:
                data = prepare_numpy_arrays(data)

            data = prepare_json_data(data, naive_utc=naive_utc)

            # Standard library's json can't handle datetime objects directly
            # So we need a custom encoder
            class CustomEncoder(json.JSONEncoder):
                def default(self, o: Any) -> Any:
                    if isinstance(o, dt.datetime):
                        return o.isoformat()
                    return super().default(o)

            return json.dumps(
                data,
                indent=2 if indent else None,
                cls=CustomEncoder,
                sort_keys=sort_keys,
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            error_msg = f"Cannot serialize to JSON: {exc}"
            raise JsonDumpError(error_msg) from exc
