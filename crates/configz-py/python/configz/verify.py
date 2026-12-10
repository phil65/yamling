"""Check loaded data against a type."""

from __future__ import annotations

from typing import Any


def verify_type[T](data: Any, type_hint: type[T]) -> T:
    """Verify that data matches the expected type, using pydantic for complex types.

    A plain class without annotations is checked with `isinstance`; anything else
    (TypedDict, dataclasses, pydantic models, generics) goes through pydantic's
    `TypeAdapter`, which also converts the data.

    Args:
        data: Data to verify
        type_hint: Type to verify against (including TypedDict)

    Returns:
        The validated data

    Raises:
        TypeError: If validation fails (or pydantic is needed but not installed)
    """
    if isinstance(type_hint, type) and not hasattr(type_hint, "__annotations__"):
        if isinstance(data, type_hint):
            return data
        msg = f"Expected {type_hint.__name__}, got {type(data).__name__}"
        raise TypeError(msg)

    try:
        from pydantic import TypeAdapter

        adapter = TypeAdapter(type_hint)
        return adapter.validate_python(data)
    except Exception as e:
        name = getattr(type_hint, "__name__", str(type_hint))
        msg = f"Data doesn't match type {name}: {e}"
        raise TypeError(msg) from e
