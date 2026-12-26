"""YAML dump functionality."""

import dataclasses
import enum
import importlib.util
import pathlib
from typing import TYPE_CHECKING, Any

import yaml

from configz import exceptions, utils
from configz.exceptions import DumpingError


if TYPE_CHECKING:
    from upath.types import JoinablePathLike

    from configz import typedefs


class _Dumper(yaml.Dumper):
    """Writes values of common field types without Python tags, so that any loader can read them."""

    in_tagged_object = False

    def represent_mapping(self, tag: str, mapping: Any, flow_style: bool | None = None) -> Any:
        node = super().represent_mapping(tag, mapping, flow_style)
        for key, _ in node.value:
            _restore_tuple(key)
        return node

    def represent_tagged(self, obj: Any) -> yaml.Node:
        """Represent an object, and everything in it, the way PyYAML does."""
        outer, self.in_tagged_object = self.in_tagged_object, True
        try:
            return self.represent_tuple(obj) if type(obj) is tuple else self.represent_object(obj)
        finally:
            self.in_tagged_object = outer


def _restore_tuple(node: yaml.Node) -> None:
    """Keep the tag of tuples in mapping keys, a list can't be a key."""
    if isinstance(node, yaml.SequenceNode) and node.tag == "tag:yaml.org,2002:seq":
        node.tag = "tag:yaml.org,2002:python/tuple"
        for item in node.value:
            _restore_tuple(item)


def _represent_object(dumper: _Dumper, obj: Any) -> yaml.Node:
    import pydantic
    from pydantic_core import to_jsonable_python

    match obj:
        case pydantic.SecretStr() | pydantic.SecretBytes() | pydantic.Secret():
            data: Any = to_jsonable_python(obj)  # masked
        case _ if dumper.in_tagged_object:
            return dumper.represent_tagged(obj)
        case pydantic.BaseModel():
            data = obj.model_dump()
        case enum.Enum():
            data = obj.value
        case pathlib.PurePath():
            data = str(obj)
        case tuple():
            data = list(obj)
        case dict() | list() | set():  # see `class_mappings`
            return dumper.represent_tagged(obj)
        case _ if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            data = {field.name: getattr(obj, field.name) for field in dataclasses.fields(obj)}
        case _:
            try:  # times, URLs, ...
                data = to_jsonable_python(obj)
            except Exception:  # noqa: BLE001
                return dumper.represent_tagged(obj)
    return dumper.represent_data(data)


_Dumper.add_representer(tuple, _represent_object)
_Dumper.add_multi_representer(object, _represent_object)


def map_class_to_builtin_type(
    dumper_class: typedefs.DumperType,
    class_type: type,
    target_type: type,
) -> None:
    """Maps a Python class to use an existing PyYAML representer for a built-in type.

    The original type is preserved, only the representation format is borrowed.

    Args:
        dumper_class: The YAML Dumper class
        class_type: The custom Python class to map
        target_type: The built-in type whose representer should be used
    """
    representer = dumper_class.yaml_representers.get(
        target_type
    ) or dumper_class.yaml_multi_representers.get(target_type)
    if representer is None:
        msg = f"No representer found for type {target_type}"
        raise ValueError(msg)
    dumper_class.add_representer(class_type, representer)


def dump_yaml(
    obj: Any,
    class_mappings: dict[type, type] | None = None,
    indent: int | None = None,
    default_flow_style: bool | None = None,
    allow_unicode: bool | None = None,
    **kwargs: Any,
) -> str:
    """Dump a data structure to a YAML string.

    Enums, paths, times, pydantic secrets and similar values are written the way pydantic
    writes them to JSON (secrets are masked), tuples as lists. Other objects get a Python tag,
    which only the "unsafe" mode can load.

    Args:
        obj: Object to serialize (also accepts pydantic models)
        class_mappings: Dict mapping classes to built-in types for YAML representation
        indent: Indentation level for YAML output
        default_flow_style: Whether to use flow style for YAML output
        allow_unicode: Whether to allow unicode characters in YAML output
        kwargs: Additional arguments for yaml.dump

    Returns:
        YAML string representation
    """
    dumper_cls = utils.create_subclass(_Dumper)
    if class_mappings:
        for class_type, target_type in class_mappings.items():
            map_class_to_builtin_type(dumper_cls, class_type, target_type)
    if importlib.util.find_spec("pydantic"):
        import pydantic

        if isinstance(obj, pydantic.BaseModel):
            obj = obj.model_dump()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        obj = dataclasses.asdict(obj)
    kwargs = kwargs or {}
    if default_flow_style is not None:
        kwargs["default_flow_style"] = default_flow_style
    return yaml.dump(  # type: ignore[no-any-return]
        obj,
        Dumper=dumper_cls,
        indent=indent,
        allow_unicode=allow_unicode,
        **kwargs,
    )


def dump_yaml_file(
    path: JoinablePathLike,
    obj: Any,
    class_mappings: dict[type, type] | None = None,
    overwrite: bool = False,
    create_dirs: bool = False,
    **kwargs: Any,
) -> None:
    from upathtools import to_upath

    yaml_str = dump_yaml(obj, class_mappings, **kwargs)
    try:
        file_path = to_upath(path)
        if file_path.exists() and not overwrite:
            msg = f"File already exists: {path}"
            raise FileExistsError(msg)  # noqa: TRY301
        if create_dirs:
            file_path.parent.mkdir(parents=True, exist_ok=True)
        elif not file_path.parent.exists():
            msg = f"Directory does not exist: {file_path.parent}"
            raise exceptions.DumpingError(msg)  # noqa: TRY301
        file_path.write_text(yaml_str, encoding="utf-8")
    except Exception as exc:
        msg = f"Failed to save configuration to {path}"
        raise DumpingError(msg) from exc


if __name__ == "__main__":
    from collections import OrderedDict

    test_data = OrderedDict([("b", 2), ("a", 1)])
    text = dump_yaml(test_data, class_mappings={OrderedDict: dict})
    print(text)
