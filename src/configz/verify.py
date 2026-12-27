from typing import TYPE_CHECKING, Any, get_args, get_origin, is_typeddict


if TYPE_CHECKING:
    from typing import TypedDict


def _has_typed_dict(type_hint: Any) -> bool:
    """Whether a type is a TypedDict or has one as argument, such as `list[Item]`."""
    if is_typeddict(get_origin(type_hint) or type_hint):
        return True
    return any(_has_typed_dict(arg) for arg in get_args(type_hint))


def verify_type[T](data: Any, type_hint: type[T]) -> T:
    """Verify that data matches the expected type using pydantic.

    Args:
        data: Data to verify
        type_hint: Type to verify against (including TypedDict). Keys that a TypedDict
                   doesn't have are kept.

    Returns:
        The validated data

    Raises:
        TypeError: If validation fails
    """
    if isinstance(type_hint, type) and not hasattr(type_hint, "__annotations__"):
        if isinstance(data, type_hint):
            return data
        msg = f"Expected {type_hint.__name__}, got {type(data).__name__}"
        raise TypeError(msg)

    # Use pydantic for complex types
    try:
        from pydantic import ConfigDict, PydanticSchemaGenerationError, TypeAdapter

        config = ConfigDict()
        hint: Any = type_hint
        if _has_typed_dict(type_hint):
            config = ConfigDict(extra="allow")
            # pydantic refuses options for a TypedDict itself, but not for an alias of it
            type Alias = type_hint  # ty: ignore[invalid-type-form]
            hint = Alias
        try:
            adapter = TypeAdapter(hint, config=config or None)
        except PydanticSchemaGenerationError:  # plain classes: only check the instance
            config["arbitrary_types_allowed"] = True
            adapter = TypeAdapter(hint, config=config)
        return adapter.validate_python(data)
    except Exception as e:
        msg = f"Data doesn't match type {type_hint.__name__}: {e}"
        raise TypeError(msg) from e


if __name__ == "__main__":
    from typing import TypedDict

    # Test with regular class
    class MyClass:
        def __init__(self, x: int) -> None:
            self.x = x

    obj = MyClass(42)
    result = verify_type(obj, MyClass)
    print("Class validation:", result)

    try:
        verify_type("not a class", MyClass)
    except TypeError as e:
        print("Class error (good):", e)

    # Test with TypedDict
    class Config(TypedDict):
        name: str
        value: int

    data = {"name": "test", "value": 123}
    result_2 = verify_type(data, Config)
    print("TypedDict validation:", result_2)

    try:
        verify_type({"name": "test", "value": "not an int"}, Config)
    except TypeError as e:
        print("TypedDict error (good):", e)
