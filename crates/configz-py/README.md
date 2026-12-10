# configz

Load config files (YAML 1.2, JSON, TOML, INI) with `!ENV`, `!include`, `!var`, template
strings and `INHERIT`. Python bindings of the Rust crate
[configz](https://github.com/phil65/yamling); no required Python dependencies.

```python
import configz

data = configz.load_yaml_file("config.yaml", resolve_inherit=True)
port = configz.load_yaml("port: !ENV [PORT, 8080]")["port"]
text = configz.dump_yaml({"name": "app", "debug": False})
data = configz.load_file("pyproject.toml")  # format from the extension
```

## What a YAML document can use

- `!ENV NAME`, `!ENV [NAME, OTHER, default]`: environment variables, typed like YAML values.
- `!include path`: another document (any format), relative to `include_base_path` or to the
  including document.
- `!var name`: a value from `variables=`.
- `!JINJA '...'` and `resolve_strings=True` / `resolve_dict_keys=True` with
  `jinja_env=minijinja.Environment(...)`: template strings.
- `INHERIT: base.yaml` (or a list) with `resolve_inherit=True`: deep-merge parent documents
  (mappings merge, lists concatenate, the child wins). Works for every format.
- Custom tags through `YAMLParser().register("person")`.
- `!!python/name:os.getcwd`, `!!python/object/apply:...`: PyYAML's Python tags, controlled by
  `mode` (`"unsafe"` default, `"full"` without code execution, `"safe"` none).

YAML follows the 1.2 core schema: `yes`/`no`/`on`/`off` are strings, `0777` is the integer 777.

## Extras

- `configz[remote]`: `UPath` objects, URLs (`s3://`, `memory://`, `https://`, ...) and
  `storage_options` through fsspec / universal_pathlib.
- `configz[minijinja]`: template strings.
- `configz[rich]`: colored error output (`YAMLError.render()`).

Errors: syntax errors raise `YAMLError` / `JsonLoadError` / `TomlLoadError` (all
`ParsingError`) with `doc_path`, `line`, `column` and `snippet`; a missing file raises
`FileNotFoundError`; an `!include`/`INHERIT` cycle raises `CycleError` (a `RecursionError`).
