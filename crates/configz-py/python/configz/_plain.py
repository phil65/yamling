"""Turn Python objects into the plain data the native core understands.

The core takes dict, list, tuple, str, int, float, bool and None. Before dumping (and
for `variables`), richer objects are converted here: pydantic models (`model_dump()`),
dataclasses, enums, paths, datetimes, sets, other mappings and sequences, and whatever
`class_mappings` says. Anything else is left alone, and the core reports it.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import enum
import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable


class _Normalizer:
    def __init__(
        self,
        class_mappings: Mapping[type, Callable[[Any], Any]] | None = None,
        *,
        naive_utc: bool = False,
        serialize_numpy: bool = False,
    ) -> None:
        self.class_mappings = dict(class_mappings or {})
        self.naive_utc = naive_utc
        self.serialize_numpy = serialize_numpy

    def __call__(self, obj: Any) -> Any:  # ruff: ignore[too-many-return-statements, too-many-branches]
        if obj is None or type(obj) in {str, int, float, bool}:
            return obj
        if (target := self.class_mappings.get(type(obj))) is not None:
            return self(target(obj))
        if isinstance(obj, enum.Enum):
            return self(obj.value)
        if isinstance(obj, str | int | float):  # subclasses of the plain types
            return obj
        if isinstance(obj, dict | Mapping):
            return {self(k): self(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple | set | frozenset):
            return [self(item) for item in obj]
        if isinstance(obj, dt.datetime):
            if obj.tzinfo is None and self.naive_utc:
                obj = obj.replace(tzinfo=dt.UTC)
            return obj.isoformat()
        if isinstance(obj, dt.date | dt.time):
            return obj.isoformat()
        if isinstance(obj, os.PathLike):
            return os.fspath(obj)
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return {f.name: self(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        model_dump = getattr(obj, "model_dump", None)
        if callable(model_dump) and not isinstance(obj, type):
            return self(model_dump())
        if self.serialize_numpy and callable(getattr(obj, "tolist", None)):
            return self(obj.tolist())
        return obj


def to_plain(
    obj: Any,
    class_mappings: Mapping[type, Callable[[Any], Any]] | None = None,
    *,
    naive_utc: bool = False,
    serialize_numpy: bool = False,
) -> Any:
    """Plain data for the core (see the module docstring)."""
    normalize = _Normalizer(class_mappings, naive_utc=naive_utc, serialize_numpy=serialize_numpy)
    return normalize(obj)
