# AGENTS.md (`configz`)

## Overview

Config file loading (YAML 1.2, JSON, TOML, INI) with `!ENV`, `!include`, `!var`,
`!JINJA`/template strings and `INHERIT`: a Rust core crate and a pyo3 binding. PyPI
`configz` (4.x; 3.x was pure Python), GitHub repo `phil65/yamling`. Design and decisions:
[PLAN.md](PLAN.md).

## Layout

- `crates/configz/` — the core, no pyo3 and no I/O except through `Source`:
  - `node.rs` — the tree (`Node` = value + unresolved tag + `Span`), `Mapping` (ordered,
    any key; equality ignores spans).
  - `formats/` — per format `parse(text, location)` / `dump(node, options)`:
    `yaml/` (granit-parser events → tree, YAML 1.2 core schema in `schema.rs`, own emitter
    in `emit.rs`), `json.rs`, `toml.rs`, `ini.rs` (a port of configparser's reading rules),
    `common.rs` (byte offset → line/column).
  - `loader.rs` (builder API) + `resolve.rs` (the pipeline: parse → built-in tags and
    rendering, depth first → `INHERIT` merge; cycle detection).
  - `location.rs` (paths and URLs as strings, join/parent), `source.rs` (`Source`,
    `Renderer`), `error.rs` (`Error`, snippets), `serde_impl.rs`.
- `crates/configz-py/` — PyO3 + maturin, import `configz`: `src/lib.rs` (native
  `_configz`: `load`, `load_file`, `dump`, `ConfigzError`), `python/configz/` (the public
  API: `_load.py`, `_dump.py`, `_io.py` fsspec reader, `_tags.py` Python tags and custom
  tags, `_plain.py` object normalisation, `exceptions.py`, `yamlparser.py`, `verify.py`).

## Rules

- Unknown tags never construct anything in the core: they stay on the node with their
  children resolved, and the host decides (Python: `tag_handler`, called bottom-up).
- An exception raised by a Python callback (`reader`, `render`, a tag handler) must reach
  the caller unchanged: the binding carries the `PyErr` through `BoxError`.
- granit-parser stays private to `formats/yaml/parse.rs`. Its quirks are worked around
  there (block scalar at end of input, empty tag handles, recursive aliases): keep the
  comments when changing it.
- YAML dumps must read back the same under 1.2 **and** 1.1 (other tools still use 1.1):
  `tests/yaml.rs` round-trips a set of ambiguous strings.

## Commands

```bash
cargo fmt --all --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace

cd crates/configz-py && uv sync && uv run pytest -q   # uv sync rebuilds after Rust changes
uvx ruff@0.17.6 check . && uvx ruff@0.17.6 format --check .
uvx ty check --python .venv python tests
```

Release (Python): a published GitHub release runs `release_python.yml` (abi3 wheels for
CPython >= 3.14 plus free-threaded 3.14t, Trusted Publishing to PyPI). The version is the
Cargo workspace version.
