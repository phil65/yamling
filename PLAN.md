# configz 4: Rust core + Python bindings

configz 3 (pure Python on PyYAML, pyyaml-include, fsspec, minijinja) is replaced by a
Rust workspace: a core crate any Rust program can use (agentpool-rs will) and a pyo3
binding that keeps the Python API small and close to configz 3. Released as configz 4.0
(a clean break; downstream still uses the old `yamling` package).

Layout (same as `~/dev/oss/shlens`):

```
Cargo.toml                 workspace
crates/configz/            core: no pyo3, no I/O except through `Source`
crates/configz-py/         pyo3 cdylib `configz._configz` + pure-Python layer in python/configz/,
                           own pyproject.toml (maturin), tests/
src/, tests/ (repo root)   configz 3 (Python), kept as the reference until round 3 removes them
```

## Decisions (owner, 2026-12-10)

- **YAML 1.2 core schema**, not 1.1: `yes`/`no`/`on`/`off` are strings, `0777` is the int 777.
  `<<` merge keys are still supported (common in real configs).
- Parser: **`granit-parser` 3** (event stream with byte spans, tags, error recovery), kept
  private behind our own tree (`Node`), so it can be swapped.
- No object construction from tags in the core. Unknown tags stay on the node
  (`Node::tag`); the host decides. Python's `!!python/name:` / `python/object/apply` and
  `YAMLParser` handlers are Python-side handlers in the binding.
- Filesystem: one `Source` trait (`read(location) -> String`), local files by default. Python
  passes a callable (fsspec/upath glue lives in Python). No OpenDAL dependency.
- Templates: one `Renderer` trait (`render(str) -> str`); `MiniJinjaRenderer` in Rust
  (feature `minijinja`), a Python `minijinja.Environment.render_str` callback in Python.
- JSON/TOML via serde_json / toml (`preserve_order`); INI is a hand-written port of
  configparser's reading rules (spans, Python-compatible; rust-ini differed too much). The Python provider zoo (orjson, msgspec,
  rtoml, ...) and "toon" are dropped.

## The contract (round 0, done)

`crates/configz/src/`: `node.rs` (Node, Value, Mapping, Span, Mark), `location.rs`,
`error.rs` (Error, snippet), `source.rs` (Source, Renderer), `formats/mod.rs` (Format,
DumpOptions, dispatch), `loader.rs` (Loader builder API, bodies stubbed), `serde_impl.rs`.

Do not change existing public signatures in these files; additive helpers are fine (say so
in your report). Each task owns its own files listed below.

## Round 1 (parallel)

### A: YAML (`formats/yaml.rs`, may split into `formats/yaml/` submodules)

`parse(text, location) -> Result<Node>` on `granit_parser` events:
- One document: no document -> `Null`; more than one -> `Error::Syntax` ("expected a single
  document"). Also `pub fn parse_all(text, location) -> Result<Vec<Node>>`.
- Every node gets a `Span` (1-based line/column, byte offset; `location` from the argument).
- Plain scalars resolve with the **YAML 1.2 core schema**: null (`~`, `null`/`Null`/`NULL`,
  empty), bool (`true`/`True`/`TRUE`, `false`/...), int (`[-+]?[0-9]+`, `0o[0-7]+`,
  `0x[0-9a-fA-F]+`; out of i64 range -> keep the string), float
  (`[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?`, `.inf`/`-.inf`/`.nan` variants).
  Quoted and block scalars are strings. Export this as
  `pub fn resolve_plain(s: &str) -> Value` (the loader uses it for `!ENV` values).
- Tags: `!!str !!int !!float !!bool !!null !!seq !!map` are applied and cleared (bad value ->
  `Error::Syntax`); the non-specific `!` gives a string. Every other tag stays on the node in
  full form: `!!python/name:os.getcwd` -> `tag:yaml.org,2002:python/name:os.getcwd`, local
  tags as written (`!ENV`, `!person`), `%TAG` handles expanded. A scalar with a kept tag is a
  `Str` (no implicit typing), like PyYAML's `construct_scalar`.
- Anchors/aliases: an alias is a clone of the anchored node. Guard against alias bombs
  (a budget on nodes produced by alias expansion; error when exceeded).
- Merge keys: an untagged plain `<<` key with a mapping or a sequence of mappings; explicit
  keys win, earlier mappings in the sequence win over later ones; the `<<` entry disappears.
- Duplicate keys: last value wins, the key keeps its first position (`Mapping::insert`).
- Non-string keys (int, bool, null, sequences, mappings) are allowed.
- Errors: `Error::syntax(message, span, Some(text))` so the snippet is filled.

`dump(node, options) -> Result<String>`: our own emitter (full control over quoting and
tags), block style by default:
- `indent` (default 2), `sort_keys`, `flow_style`, `allow_unicode` (false: escape non-ASCII
  in double quotes).
- Quote a string whenever the plain form would not parse back as the same string under
  1.2 **or** 1.1 (`yes`, `no`, `on`, `off`, `y`, `n`, `0777`, `1_000`, ...: other readers
  still use 1.1), or contains indicators / leading or trailing spaces / `: ` / ` #` etc.
- Multi-line strings as literal blocks (`|`, `|-`, `|+` as needed).
- Tagged nodes keep their tag (`!person {...}`, full `tag:yaml.org,2002:x` written as `!!x`).
- Empty collections as `{}` / `[]`; floats `.inf`, `-.inf`, `.nan`; non-string keys
  (complex keys with `? `).
- Round trip: `parse(dump(n)) == n` for a broad set of tricky cases (test it).

Tests: unit tests in the module and/or `crates/configz/tests/yaml.rs`. Use the yaml-test-suite
style edge cases you know; no network.

### B: JSON, TOML, INI (`formats/json.rs`, `formats/toml.rs`, `formats/ini.rs`)

- JSON: serde_json (`preserve_order`) -> Node; errors with line/column as `Span` and a
  snippet. Spans per value are optional (serde_json has none). Dump like Python's
  `json.dumps`: `indent` None -> one line with `", "`/`": "` separators, `sort_keys`,
  `allow_unicode` false -> `\uXXXX` escapes; non-string keys stringified (`key_string`);
  NaN/inf like Python (`NaN`, `Infinity`). Check configz 3's `dump_json` defaults
  (`src/configz/json_tools/`) and match them where sensible.
- TOML: the `toml` crate 1.x. Values get spans if the crate gives them cheaply
  (`toml::de::DeTable` / `Spanned`). Datetimes become strings (RFC 3339 text as written).
  Dump: tables/arrays of tables; a non-mapping root or a `Null` anywhere -> `Error::Dump`
  (like tomli_w).
- INI: rust-ini. Match configz 3's `load(text, "ini")` result shape (read
  `src/configz/load_universal.py`: configparser -> dict of sections -> dict of str); values
  stay strings. Dump: mapping of sections (mappings of scalars) -> INI; anything else ->
  `Error::Dump`.

Tests per format, including the error spans.

## Round 2 (after round 1 is merged)

### C: Loader (`loader.rs`, `resolve/` submodules)

Semantics are configz 3's (`src/configz/yaml_tools/yaml_loaders.py`,
`load_universal.py`); its tests (`tests/test_yaml_load.py`, `test_jinja_load.py`,
`test_resolve_inherit.py`, `test_load_file.py`, `test_load_unversal.py`) are the spec,
read through YAML 1.2 eyes.

- `!ENV NAME` -> env value typed with `yaml::resolve_plain`; `!ENV [A, B, default]`: first
  set variable wins, with more than one item the last is the default (any node); unset ->
  default or `Null`; a mapping -> `Error::Tag`.
- `!include path`: relative to `include_base`, else to the including document's directory,
  else as given (cwd). Format from the extension (YAML if unknown). The included document
  is processed with the same options (tags, rendering), but not `INHERIT`. Cycles ->
  `Error::Cycle`.
- `!var name`: from `variables` (a mapping); missing -> `Error::Tag`.
- Rendering: with `render_strings`, every untagged `Str` value is rendered once (included
  subtrees and inherited parents are rendered when they are loaded, never twice); mapping
  keys only with `render_keys` (check what configz 3's tests expect). Errors ->
  `Error::Render` with the node's span.
- `INHERIT` (top-level key of a mapping document, string or list) plus `inherit_from`:
  parents are relative to the document's directory (absolute paths and URLs as given),
  loaded recursively with the same loader; deep merge with configz 3's rules: mappings
  merge recursively, sequences concatenate (parent items first), otherwise the child wins;
  a tagged node is a leaf. Later `INHERIT` entries override earlier ones; the document's
  own `INHERIT` overrides `inherit_from`; the document overrides all. Cycles ->
  `Error::Cycle`. Applies to every format, not only YAML.
- configz 3's `{env:VAR}` / `{env:VAR:default}` substitution for non-YAML formats
  (`resolve_env_vars` in `load_universal.py`): add as an additive builder option.

### D: Python binding (`crates/configz-py/`)

pyproject (maturin, `python-source = "python"`, `module-name = "configz._configz"`,
abi3-py314) modelled on `~/dev/oss/shlens/crates/shlens-py`. The public Python API keeps
configz 3's names and keyword arguments where they still make sense: `load_yaml`,
`load_yaml_file`, `load`, `load_file`, `dump`, `dump_file`, `dump_yaml`, `load_json`,
`dump_json`, `load_toml`, `dump_toml`, `YAMLParser`, `YAMLError`, `ParsingError`,
`DumpingError`, `JsonLoadError`, `JsonDumpError`, `TomlLoadError`, `TomlDumpError`,
`SupportedFormats`, `FormatType`, `verify_type`. Dropped: `get_loader`, `LoaderType`,
loader classes as `mode`, the provider classes. Details in the task brief.

## Round 3 (coordinator, done 2026-12-10)

The configz 3 package at the root is removed; README, AGENTS.md, CI and release workflows
(from shlens) are in place.

Verification beyond the tests: all 1130 YAML files under `~/dev/oss` loaded with PyYAML
and with configz 4 (unknown tags normalised on both sides). 812 identical; every other
difference is YAML 1.1 -> 1.2 (`on:` keys of GitHub workflows, `yes`/`no`, a timestamp).
One real bug found that way and fixed (granit adds a line break to a block scalar at the
end of the input).

## Open

- **Review:** no Gemini review yet (weekly quota at 7 % on 2026-12-10, resets
  2026-12-12). One review of the whole range `606dbdd..HEAD` before pushing to main.
- **Release:** PyPI Trusted Publisher for `configz` -> `release_python.yml` (environment
  `pypi`); then a GitHub release publishes 4.0.0. crates.io publishing is not set up.
- **Docs:** the mknodes site (phil65.github.io/yamling) is gone with the old package.
- **Downstream:** agentpool, schemez, mknodes and llmling still use `yamling` 2.x;
  switching them to configz 4 is a separate task (YAML 1.2, `YAMLError` base class).
- **Core ideas from the binding work:** more extensions in `Format::from_extension`
  (`tml`, `cnf`, ...) for included/inherited files; `expand_env` for YAML (Python does a
  post-pass today); `#[non_exhaustive]` on `Error`; `Mapping` lookups are linear.

## Conventions

- `cargo fmt --all`, `cargo clippy --workspace --all-targets -- -D warnings`,
  `cargo test --workspace` must pass (the commit hooks run them).
- Commit messages: conventional commits (`feat(yaml): ...`). Commit on your branch, never
  push, never `--no-verify`, never `git stash` (shared with the owner's stashes).
