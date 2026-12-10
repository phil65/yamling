import os
from textwrap import dedent
from typing import TYPE_CHECKING

import minijinja
import pytest
from configz import YAMLError, dump_yaml, load_yaml, load_yaml_file
from upath import UPath

if TYPE_CHECKING:
    from pathlib import Path


# Test Constants
BASIC_STR = "Hello {{ name }}!"
BASIC_DICT = {"greeting": BASIC_STR}
NESTED_DICT = {"user": {"greeting": BASIC_STR, "farewell": "Goodbye {{ name }}!"}}
BASIC_LIST = ["Hello {{ name }}!", "Hi {{ name }}!"]
DICT_WITH_TEMPLATE_KEYS = {"{{ key }}": "value"}
COMPLEX_NESTED = {
    "users": [
        {"name": "{{ name }}", "age": "{{ age }}"},
        {"name": "Static Name", "age": 30},
    ],
    "{{ dynamic_key }}": {"nested": "{{ nested_value }}"},
}
PARENT_YAML = """
name: parent
parent_value: inherited
"""

INHERIT_YAML = """
INHERIT: parent.yaml
name: child
value: "{{ parent_value }}"
"""


@pytest.fixture
def basic_jinja_env() -> minijinja.Environment:
    return minijinja.Environment(
        globals={
            "name": "John",
            "age": "25",
            "key": "dynamic_key",
            "dynamic_key": "section",
            "nested_value": "test",
            "parent_value": "parent_test",
        }
    )


@pytest.fixture
def temp_yaml_files(tmp_path: Path) -> tuple[Path, Path]:
    parent = tmp_path / "parent.yaml"
    child = tmp_path / "child.yaml"
    parent.write_text(PARENT_YAML)
    child.write_text(INHERIT_YAML)
    return parent, child


def test_basic_string_resolution(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(dump_yaml(BASIC_STR), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == "Hello John!"


def test_basic_dict_resolution(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(dump_yaml(BASIC_DICT), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == {"greeting": "Hello John!"}


def test_nested_dict_resolution(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(dump_yaml(NESTED_DICT), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == {"user": {"greeting": "Hello John!", "farewell": "Goodbye John!"}}


def test_list_resolution(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(dump_yaml(BASIC_LIST), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == ["Hello John!", "Hi John!"]


def test_dict_key_resolution(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(
        dump_yaml(DICT_WITH_TEMPLATE_KEYS),
        resolve_strings=True,
        resolve_dict_keys=True,
        jinja_env=basic_jinja_env,
    )
    assert result == {"dynamic_key": "value"}


def test_complex_nested_resolution(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(
        dump_yaml(COMPLEX_NESTED),
        resolve_strings=True,
        resolve_dict_keys=True,
        jinja_env=basic_jinja_env,
    )
    expected = {
        "users": [{"name": "John", "age": "25"}, {"name": "Static Name", "age": 30}],
        "section": {"nested": "test"},
    }
    assert result == expected


def test_no_resolution_when_disabled(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(dump_yaml(BASIC_DICT), resolve_strings=False, jinja_env=basic_jinja_env)
    assert result == BASIC_DICT


def test_resolution_without_env() -> None:
    """Should not resolve templates when no environment is provided."""
    result = load_yaml(dump_yaml(BASIC_DICT), resolve_strings=True)
    assert result == BASIC_DICT


def test_non_string_values(basic_jinja_env: minijinja.Environment) -> None:
    data = {"number": 42, "bool": True, "none": None}
    result = load_yaml(dump_yaml(data), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == data


def test_empty_string(basic_jinja_env: minijinja.Environment) -> None:
    result = load_yaml(dump_yaml(""), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == ""  # ruff: ignore[compare-to-empty-string]


def test_invalid_template(basic_jinja_env: minijinja.Environment) -> None:
    with pytest.raises(minijinja.TemplateError):
        load_yaml(dump_yaml("{{ invalid"), resolve_strings=True, jinja_env=basic_jinja_env)


def test_file_loading_with_resolution(
    basic_jinja_env: minijinja.Environment, temp_yaml_files: tuple[Path, Path]
) -> None:
    _parent_path, child_path = temp_yaml_files
    result = load_yaml_file(
        child_path, resolve_strings=True, resolve_inherit=True, jinja_env=basic_jinja_env
    )
    assert isinstance(result, dict)  # Add type check
    assert result.get("name") == "child"
    assert result.get("value") == "parent_test"


# Add a test for invalid YAML
def test_invalid_yaml_structure() -> None:
    invalid_yaml = """
    !!python/name:os.system
    - test
    """
    with pytest.raises(YAMLError):
        load_yaml(invalid_yaml)


def test_resolution_with_include_tag(
    tmp_path: Path, basic_jinja_env: minijinja.Environment
) -> None:
    include_file = tmp_path / "include.yaml"
    include_file.write_text("included_value: '{{ name }}'")

    main_yaml = f"""
    main: !include {include_file}
    direct: '{{{{ name }}}}'
    """

    result = load_yaml(
        dedent(main_yaml),
        resolve_strings=True,
        include_base_path=tmp_path,
        jinja_env=basic_jinja_env,
    )
    assert result["main"]["included_value"] == "John"
    assert result["direct"] == "John"


def test_resolution_with_env_tag(basic_jinja_env: minijinja.Environment) -> None:
    os.environ["TEST_ENV_VAR"] = "env_value"
    yaml_content = """
    env_var: !ENV TEST_ENV_VAR
    template: '{{ name }}'
    """
    result = load_yaml(dedent(yaml_content), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result["env_var"] == "env_value"
    assert result["template"] == "John"


def test_resolution_with_different_modes(basic_jinja_env: minijinja.Environment) -> None:
    for mode in ["unsafe", "full", "safe"]:
        result = load_yaml(
            dump_yaml(BASIC_DICT),
            mode=mode,
            resolve_strings=True,
            jinja_env=basic_jinja_env,
        )
        assert result == {"greeting": "Hello John!"}


def test_resolution_with_fsspec_filesystem(basic_jinja_env: minijinja.Environment) -> None:
    # Write and load through the same path object: memory:// may be backed by a
    # per-instance store (upathtools registers IsolatedMemoryFileSystem).
    path = UPath("memory://test/test.yaml")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_yaml(BASIC_DICT))

    result = load_yaml_file(path, resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == {"greeting": "Hello John!"}


def test_unicode_strings(basic_jinja_env: minijinja.Environment) -> None:
    unicode_dict = {"greeting": "Hello {{ name }} 👋"}
    result = load_yaml(dump_yaml(unicode_dict), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == {"greeting": "Hello John 👋"}


def test_mixed_resolution(basic_jinja_env: minijinja.Environment) -> None:
    """Test mixing template and non-template strings."""
    mixed_dict = {
        "template": "Hello {{ name }}!",
        "static": "Hello World!",
        "nested": {"template": "{{ name }}", "static": "static"},
    }
    result = load_yaml(dump_yaml(mixed_dict), resolve_strings=True, jinja_env=basic_jinja_env)
    assert result == {
        "template": "Hello John!",
        "static": "Hello World!",
        "nested": {"template": "John", "static": "static"},
    }


# configz 3 tested `register_jinja_constructor` on a PyYAML loader class; the same
# behaviour now goes through `load_yaml(..., jinja_env=...)` (no `resolve_strings`).
def test_jinja_tag(basic_jinja_env: minijinja.Environment) -> None:
    """Test !JINJA tag for scalars, sequences, and mappings."""
    yaml_text = dedent("""
        message: !JINJA "Hello {{ name }}!"
        items: !JINJA
          - "{{ name }}"
          - "{{ name | upper }}"
        mapping: !JINJA
          greeting: "Hi {{ name }}"
          age: "{{ age }}"
        untouched: "{{ name }}"
    """)
    result = load_yaml(yaml_text, jinja_env=basic_jinja_env)
    assert result == {
        "message": "Hello John!",
        "items": ["John", "JOHN"],
        "mapping": {"greeting": "Hi John", "age": "25"},
        "untouched": "{{ name }}",
    }


def test_jinja_tag_without_env() -> None:
    """Test !JINJA tag returns raw template strings when env is None."""
    result = load_yaml('message: !JINJA "Hello {{ name }}!"')
    assert result == {"message": "Hello {{ name }}!"}


def test_jinja_tag_error(basic_jinja_env: minijinja.Environment) -> None:
    """A template error in a !JINJA value propagates unchanged (configz 3 wrapped it
    in JinjaConstructionError)."""
    with pytest.raises(minijinja.TemplateError):
        load_yaml('bad: !JINJA "{{ invalid"', jinja_env=basic_jinja_env)
