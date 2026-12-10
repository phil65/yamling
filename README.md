# configz

[![PyPI](https://img.shields.io/pypi/v/configz.svg)](https://pypi.org/project/configz/)
[![CI](https://github.com/phil65/yamling/actions/workflows/ci.yml/badge.svg)](https://github.com/phil65/yamling/actions/workflows/ci.yml)

Load config files (YAML 1.2, JSON, TOML, INI) with environment variables, includes,
template strings and inheritance. A Rust library with Python bindings: the same
documents load the same way in both.

```yaml
# app.yaml
INHERIT: base.yaml            # deep-merge a parent document (any format)
database:
  host: !ENV [DB_HOST, localhost]
  password: !ENV DB_PASSWORD
logging: !include logging.toml
greeting: "Hello {{ user }}"  # rendered when a template renderer is set
```

## Python

```bash
pip install configz            # extras: remote (fsspec/upath), minijinja, rich
```

```python
import configz

config = configz.load_yaml_file("app.yaml", resolve_inherit=True)
data = configz.load_file("pyproject.toml")       # format from the extension
text = configz.dump_yaml(config)
```

Details and the differences to configz 3: [crates/configz-py/README.md](crates/configz-py/README.md).

## Rust

```rust
use configz::{Format, Loader};

let node = Loader::new().inherit(true).load_file("app.yaml", None)?;
let database = node.as_map().unwrap().get_str("database").unwrap();
let config: MyConfig = node.deserialize()?;   // any serde type
let yaml = configz::dump(&node, Format::Yaml)?;
```

A document loads into a `Node` tree that remembers where every value was written
(`Span`: file, line, column), across includes and inherited files. Files are read through
a `Source` (local disk by default; pass a closure for anything else) and templates are
rendered through a `Renderer` (`MiniJinjaRenderer` with the default `minijinja` feature).
Tags configz does not know stay on their nodes for the caller to interpret.

## What a document can use

| Feature | Formats | |
| --- | --- | --- |
| `!ENV NAME`, `!ENV [A, B, default]` | YAML | environment variables, typed like YAML values |
| `!include path` | YAML | another document of any format, relative to the including one |
| `!var name` | YAML | a value passed in by the caller |
| `!JINJA '...'`, string rendering | YAML | template strings |
| `INHERIT: base.yaml` / `[a.yaml, b.toml]` | all | mappings merge, lists concatenate, the child wins |
| `{env:NAME}`, `{env:NAME:default}` | JSON, TOML, INI | opt-in substitution in strings |

YAML follows the **1.2 core schema**: `yes`/`no`/`on`/`off` are strings and `0777` is the
integer 777 (PyYAML reads YAML 1.1). Merge keys (`<<`) are supported.

## configz 3

configz 4 replaces the pure-Python configz 3 (PyYAML, pyyaml-include, fsspec). The Python
API keeps its names. configz 3 stays on PyPI and in the git history (tag `v3.0.2`).

## License

MIT
