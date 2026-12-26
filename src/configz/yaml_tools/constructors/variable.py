from typing import TYPE_CHECKING, Any

from yaml.constructor import Constructor, ConstructorError


if TYPE_CHECKING:
    from collections.abc import Mapping


class ConfigConstructor(Constructor):
    """Custom YAML constructor with variable support."""

    def __init__(self, variables: Mapping[str, Any] | None = None) -> None:
        super().__init__()
        self.variables: Mapping[str, Any] = variables or {}

    def construct_variable(self, loader: Any, node: Any) -> Any:
        """Construct a variable reference."""
        value = loader.construct_scalar(node)
        if not isinstance(value, str):
            msg = f"Invalid variable reference: {value}"
            raise TypeError(msg)
        if value not in self.variables:
            msg = f"undefined variable {value!r}"
            raise ConstructorError(None, None, msg, node.start_mark)
        return self.variables[value]


if __name__ == "__main__":
    import configz

    text = """
llm_settings:
    temperature: !var temperature
    max_tokens: !var max_tokens
"""
    variables = {"temperature": 0.5, "max_tokens": 50}
    dct = configz.load_yaml(text, variables=variables)
    print(configz.dump_json(dct))
