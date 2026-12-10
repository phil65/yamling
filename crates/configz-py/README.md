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

## Differences to configz 3

- **YAML 1.2** instead of PyYAML's 1.1 (see above); PyYAML, pyyaml-include and pydantic are
  no longer dependencies.
- **Removed:** `get_loader`, `LoaderType`, loader classes as `mode`, the JSON/TOML provider
  classes and `backend=`, the "toon" format, `YAMLParser.create_constructor` /
  `register_with_loader`, `dump_toml(pretty=)`, PyYAML `**kwargs` on `dump_yaml` and
  configparser kwargs on INI. Unknown keyword arguments raise `TypeError`.
- **Errors:** `YAMLError` is a `ParsingError` (no longer a `yaml.YAMLError`); a missing
  `!var` raises `YAMLError` instead of returning a `VariableReference`; `CycleError` is new.
- **Dumping:** `dump_yaml` keeps insertion order (PyYAML sorted keys; `sort_keys=True`
  sorts) and writes unicode as-is; naive datetimes are written as ISO strings.
- **Formats:** TOML datetimes load as strings, integers beyond 64 bits are errors in TOML
  and become floats in JSON; INI has no `%(name)s` interpolation (keys are still
  lowercased, like configparser).
- **Added:** `enable_include` and `inherit_from` on `load_yaml`/`load_yaml_file`,
  `dump_yaml(sort_keys=)`, `dump_json(allow_unicode=)`; a stream's `.name` also anchors
  `!include` paths.
