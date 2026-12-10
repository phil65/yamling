"""`YAMLParser`: custom YAML tags mapped to Python functions or classes."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, overload

from configz import _load

if TYPE_CHECKING:
    from collections.abc import Mapping

    import minijinja

    from configz.typedefs import LoaderStr, PathLike, YAMLInput


type HandlerFunc[T] = Callable[[Any], T]


class YAMLParser:
    """Manages custom YAML tags and loads YAML with them.

    A handler gets the tagged node's value already converted (a str for a scalar, a
    list or a dict) and returns what the node becomes.
    """

    def __init__(self) -> None:
        self._tag_handlers: dict[str, HandlerFunc[Any]] = {}
        self._tag_prefix: str = "!"

    def register(self, tag_name: str | None = None) -> Callable[[Any], Any]:
        """Decorator to register a tag handler function or a class.

        A class is instantiated with the mapping as keyword arguments; without
        `tag_name` its lowercase name is the tag. Functions need a `tag_name`.

        ```python
        @yaml_parser.register("person")
        def handle_person(data: dict) -> Person:
            return Person(**data)

        @yaml_parser.register()  # tag "!person"
        class Person: ...
        ```
        """

        def decorator(func_or_cls: Any) -> Any:
            if isinstance(func_or_cls, type):
                self.register_class(func_or_cls, tag_name)
                return func_or_cls
            if tag_name is None:
                msg = "tag_name is required when decorating functions"
                raise ValueError(msg)
            self.register_handler(tag_name, func_or_cls)
            return func_or_cls

        return decorator

    def register_handler(self, tag_name: str, handler: HandlerFunc[Any]) -> None:
        """Register a handler for `!tag_name` (the name without the `!`)."""
        self._tag_handlers[f"{self._tag_prefix}{tag_name}"] = handler

    def register_class(self, cls: type, tag_name: str | None = None) -> None:
        """Register a class: `!tag_name {..}` becomes `cls(**mapping)`.

        Without `tag_name` the lowercase class name is the tag.
        """
        tag = tag_name or cls.__name__.lower()

        def class_handler(data: Any) -> Any:
            if not isinstance(data, dict):
                msg = f"Data for {tag} must be a mapping, got {type(data)}"
                raise TypeError(msg)
            return cls(**data)

        self.register_handler(tag, class_handler)

    def process_tag(self, tag: str, data: Any) -> Any:
        """Run the handler of `tag` (full tag, with prefix) on `data`.

        Raises:
            ValueError: No handler is registered for the tag.
        """
        if tag not in self._tag_handlers:
            msg = f"No handler registered for tag: {tag}"
            raise ValueError(msg)
        return self._tag_handlers[tag](data)

    def get_handler(self, tag: str) -> HandlerFunc[Any] | None:
        """The handler of `tag` (full tag, with prefix), if any."""
        return self._tag_handlers.get(tag)

    def list_tags(self) -> list[str]:
        """The registered tags (with prefix)."""
        return list(self._tag_handlers)

    @overload
    def load_yaml(
        self,
        text: YAMLInput,
        *,
        mode: LoaderStr = "unsafe",
        include_base_path: Any = None,
        resolve_strings: bool = False,
        resolve_dict_keys: bool = False,
        resolve_inherit: bool = False,
        variables: Mapping[str, Any] | None = None,
        jinja_env: minijinja.Environment | None = None,
        verify_type: None = None,
    ) -> Any: ...

    @overload
    def load_yaml[T](
        self,
        text: YAMLInput,
        *,
        mode: LoaderStr = "unsafe",
        include_base_path: Any = None,
        resolve_strings: bool = False,
        resolve_dict_keys: bool = False,
        resolve_inherit: bool = False,
        variables: Mapping[str, Any] | None = None,
        jinja_env: minijinja.Environment | None = None,
        verify_type: type[T],
    ) -> T: ...

    def load_yaml[T](
        self,
        text: YAMLInput,
        *,
        mode: LoaderStr = "unsafe",
        include_base_path: Any = None,
        resolve_strings: bool = False,
        resolve_dict_keys: bool = False,
        resolve_inherit: bool = False,
        variables: Mapping[str, Any] | None = None,
        jinja_env: minijinja.Environment | None = None,
        verify_type: type[T] | None = None,
    ) -> Any | T:
        """`configz.load_yaml` with this parser's tags."""
        data = _load._load_yaml(
            text,
            mode,
            handlers=self._tag_handlers,
            include_base_path=include_base_path,
            resolve_strings=resolve_strings,
            resolve_dict_keys=resolve_dict_keys,
            resolve_inherit=resolve_inherit,
            variables=variables,
            jinja_env=jinja_env,
        )
        return _load._verify(data, verify_type, "YAML data")

    @overload
    def load_yaml_file(
        self,
        path: PathLike,
        *,
        mode: LoaderStr = "unsafe",
        include_base_path: Any = None,
        resolve_inherit: bool = False,
        resolve_strings: bool = False,
        resolve_dict_keys: bool = False,
        jinja_env: minijinja.Environment | None = None,
        variables: Mapping[str, Any] | None = None,
        storage_options: Mapping[str, Any] | None = None,
        verify_type: None = None,
    ) -> Any: ...

    @overload
    def load_yaml_file[T](
        self,
        path: PathLike,
        *,
        mode: LoaderStr = "unsafe",
        include_base_path: Any = None,
        resolve_inherit: bool = False,
        resolve_strings: bool = False,
        resolve_dict_keys: bool = False,
        jinja_env: minijinja.Environment | None = None,
        variables: Mapping[str, Any] | None = None,
        storage_options: Mapping[str, Any] | None = None,
        verify_type: type[T],
    ) -> T: ...

    def load_yaml_file[T](
        self,
        path: PathLike,
        *,
        mode: LoaderStr = "unsafe",
        include_base_path: Any = None,
        resolve_inherit: bool = False,
        resolve_strings: bool = False,
        resolve_dict_keys: bool = False,
        jinja_env: minijinja.Environment | None = None,
        variables: Mapping[str, Any] | None = None,
        storage_options: Mapping[str, Any] | None = None,
        verify_type: type[T] | None = None,
    ) -> Any | T:
        """`configz.load_yaml_file` with this parser's tags."""
        data = _load._load_yaml_file(
            path,
            mode,
            handlers=self._tag_handlers,
            include_base_path=include_base_path,
            resolve_inherit=resolve_inherit,
            resolve_strings=resolve_strings,
            resolve_dict_keys=resolve_dict_keys,
            jinja_env=jinja_env,
            variables=variables,
            storage_options=storage_options,
        )
        return _load._verify(data, verify_type, "YAML data")
