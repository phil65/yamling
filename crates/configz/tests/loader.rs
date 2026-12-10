//! Loader behaviour: !ENV, !include, !var, !JINJA, rendering, INHERIT.
//! Documents live in an in-memory source unless a test needs the disk.

use std::collections::HashMap;
use std::sync::Arc;

use configz::{BoxError, Error, Format, Loader, Location, Node, Value};

fn memory(files: &[(&str, &str)]) -> impl Fn(&Location) -> Result<String, BoxError> + use<> {
    let files: HashMap<String, String> =
        files.iter().map(|(k, v)| ((*k).to_owned(), (*v).to_owned())).collect();
    move |loc: &Location| {
        files.get(loc.as_str()).cloned().ok_or_else(|| {
            Box::new(std::io::Error::new(std::io::ErrorKind::NotFound, loc.to_string())) as BoxError
        })
    }
}

fn json(node: &Node) -> serde_json::Value {
    node.to_json()
}

fn upper_renderer() -> Arc<dyn configz::Renderer> {
    // Stands in for a template engine: `{{ x }}` -> `X`, `{{ bad` fails.
    Arc::new(|s: &str| -> Result<String, BoxError> {
        if s.contains("{{ bad") {
            return Err("unclosed".into());
        }
        let mut out = s.to_owned();
        while let (Some(a), Some(b)) = (out.find("{{ "), out.find(" }}")) {
            let name = out[a + 3..b].to_uppercase();
            out.replace_range(a..b + 3, &name);
        }
        Ok(out)
    })
}

#[test]
fn env_tag() {
    // SAFETY: the variable names are unique to this test.
    unsafe {
        std::env::set_var("CONFIGZ_T_ENV_NUM", "42");
        std::env::set_var("CONFIGZ_T_ENV_STR", "hello");
    }
    let l = Loader::new();
    let load = |t: &str| json(&l.load_str(t, Format::Yaml, None).unwrap());
    assert_eq!(load("!ENV CONFIGZ_T_ENV_NUM"), serde_json::json!(42));
    assert_eq!(load("!ENV [CONFIGZ_T_UNSET]"), serde_json::Value::Null);
    assert_eq!(load("!ENV [CONFIGZ_T_UNSET, 'default']"), serde_json::json!("default"));
    assert_eq!(load("!ENV [CONFIGZ_T_UNSET, CONFIGZ_T_ENV_STR, 1]"), serde_json::json!("hello"));
    assert_eq!(load("a: !ENV CONFIGZ_T_UNSET"), serde_json::json!({"a": null}));
    assert!(matches!(l.load_str("!ENV {a: 1}", Format::Yaml, None), Err(Error::Tag { .. })));
    // Disabled: the tag stays for the host to decide.
    let node = Loader::new().env(false).load_str("!ENV X", Format::Yaml, None).unwrap();
    assert_eq!(node.tag.as_deref(), Some("!ENV"));
}

#[test]
fn include_relative_to_document_and_base() {
    let src = memory(&[
        ("/cfg/main.yaml", "db: !include parts/db.yaml\n"),
        ("/cfg/parts/db.yaml", "host: !include ../host.json\n"),
        ("/cfg/host.json", r#"{"name": "localhost"}"#),
        ("/base/x.yaml", "x: 1\n"),
    ]);
    let node = Loader::new().source(src).load_file("/cfg/main.yaml", None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"db": {"host": {"name": "localhost"}}}));
    let included = node.as_map().unwrap().get_str("db").unwrap();
    let span = included.span.as_ref().unwrap();
    assert_eq!(span.location.as_deref().map(Location::as_str), Some("/cfg/parts/db.yaml"));

    let src = memory(&[("/base/x.yaml", "x: 1\n")]);
    let l = Loader::new().source(src).include_base(Some(Location::new("/base")));
    let node = l.load_str("v: !include x.yaml", Format::Yaml, None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"v": {"x": 1}}));
}

#[test]
fn include_cycle_and_missing() {
    let src = memory(&[("/a.yaml", "b: !include b.yaml"), ("/b.yaml", "a: !include a.yaml")]);
    let err = Loader::new().source(src).load_file("/a.yaml", None).unwrap_err();
    let Error::Cycle { chain } = err else { panic!("expected a cycle, got {err}") };
    let chain: Vec<_> = chain.iter().map(Location::as_str).collect();
    assert_eq!(chain, ["/a.yaml", "/b.yaml", "/a.yaml"]);

    let err = Loader::new().source(memory(&[])).load_str("!include nope.yaml", Format::Yaml, None);
    assert!(matches!(err, Err(Error::Read { .. })));
}

#[test]
fn variables() {
    let vars = Node::from(serde_json::json!({"temperature": 0.5, "nested": {"a": [1]}}));
    let l = Loader::new().variables(Some(vars));
    let node = l.load_str("t: !var temperature\nn: !var nested", Format::Yaml, None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"t": 0.5, "n": {"a": [1]}}));
    assert!(matches!(l.load_str("!var missing", Format::Yaml, None), Err(Error::Tag { .. })));
    // Without variables the tag is the host's.
    let node = Loader::new().load_str("!var x", Format::Yaml, None).unwrap();
    assert_eq!(node.tag.as_deref(), Some("!var"));
}

#[test]
fn rendering() {
    let text = "greeting: Hello {{ name }}\n'{{ key }}': v\nlist: ['{{ a }}', 1, true]\ncustom: !person '{{ raw }}'\n";
    let l = Loader::new().renderer(upper_renderer(), true, false);
    let node = l.load_str(text, Format::Yaml, None).unwrap();
    assert_eq!(
        json(&node),
        serde_json::json!({"greeting": "Hello NAME", "{{ key }}": "v", "list": ["A", 1, true], "custom": "{{ raw }}"})
    );
    let l = Loader::new().renderer(upper_renderer(), true, true);
    let node = l.load_str(text, Format::Yaml, None).unwrap();
    assert!(node.as_map().unwrap().get_str("KEY").is_some());

    let err = Loader::new().renderer(upper_renderer(), true, false).load_str(
        "a: 1\nb: '{{ bad'\n",
        Format::Yaml,
        None,
    );
    let Err(Error::Render { span: Some(span), .. }) = err else { panic!("{err:?}") };
    assert_eq!(span.start.line, 2);
}

#[test]
fn jinja_tag() {
    let text = "m: !JINJA 'Hi {{ x }}'\nitems: !JINJA ['{{ y }}']\nplain: '{{ z }}'\n";
    let with = Loader::new().renderer(upper_renderer(), false, false);
    let node = with.load_str(text, Format::Yaml, None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"m": "Hi X", "items": ["Y"], "plain": "{{ z }}"}));
    let node = Loader::new().load_str(text, Format::Yaml, None).unwrap();
    assert_eq!(
        json(&node),
        serde_json::json!({"m": "Hi {{ x }}", "items": ["{{ y }}"], "plain": "{{ z }}"})
    );
}

#[test]
fn inherit_chain_and_order() {
    let src = memory(&[
        ("/c/base.yaml", "name: base\nvalue: 1\nnested: {key: base_value}\nlist: [b]\n"),
        ("/c/other.yaml", "name: other\nother_value: 2\nlist: [o]\n"),
        (
            "/c/sub/child.yaml",
            "INHERIT: [../base.yaml, ../other.yaml]\nname: child\nnested: {new_key: c}\nlist: [c]\n",
        ),
    ]);
    let node =
        Loader::new().source(src).inherit(true).load_file("/c/sub/child.yaml", None).unwrap();
    assert_eq!(
        json(&node),
        serde_json::json!({
            "name": "child", "value": 1,
            "nested": {"key": "base_value", "new_key": "c"},
            "list": ["b", "o", "c"],
            "other_value": 2,
        })
    );
}

#[test]
fn inherit_from_is_the_base_layer() {
    let src = memory(&[
        ("/c/extra.yaml", "a: extra\nb: extra\nc: extra\n"),
        ("/c/own.yaml", "a: own\nb: own\n"),
        ("/c/doc.yaml", "INHERIT: own.yaml\na: doc\n"),
    ]);
    let node = Loader::new()
        .source(src)
        .inherit_from(vec!["extra.yaml".into()])
        .load_file("/c/doc.yaml", None)
        .unwrap();
    assert_eq!(json(&node), serde_json::json!({"a": "doc", "b": "own", "c": "extra"}));
}

#[test]
fn inherit_edge_cases() {
    let src = memory(&[
        ("/c/a.yaml", "INHERIT: b.yaml\nx: 1\n"),
        ("/c/b.yaml", "INHERIT: a.yaml\ny: 1\n"),
        ("/c/empty.yaml", "INHERIT:\nkey: value\n"),
        ("/c/emptylist.yaml", "INHERIT: []\nkey: value\n"),
        ("/c/mixed.yaml", "INHERIT: [a.yaml, 1]\nkey: value\n"),
        ("/c/missing.yaml", "INHERIT: nope.yaml\n"),
        ("/c/list.yaml", "INHERIT: a.yaml\n"),
    ]);
    let l = Loader::new().source(src).inherit(true);
    assert!(matches!(l.load_file("/c/a.yaml", None), Err(Error::Cycle { .. })));
    for f in ["/c/empty.yaml", "/c/emptylist.yaml"] {
        assert_eq!(json(&l.load_file(f, None).unwrap()), serde_json::json!({"key": "value"}));
    }
    assert!(matches!(l.load_file("/c/mixed.yaml", None), Err(Error::Tag { .. })));
    assert!(matches!(l.load_file("/c/missing.yaml", None), Err(Error::Read { .. })));
    // Without a location INHERIT stays in the data.
    let node = l.load_str("INHERIT: base.yaml\nk: v\n", Format::Yaml, None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"INHERIT": "base.yaml", "k": "v"}));
    // With a location it is resolved against that location's directory.
    let node = l
        .load_str("INHERIT: emptylist.yaml\nk: v\n", Format::Yaml, Some(Location::new("/c/x.yaml")))
        .unwrap();
    assert_eq!(json(&node), serde_json::json!({"key": "value", "k": "v"}));
}

#[test]
fn inherit_in_other_formats() {
    let src = memory(&[
        ("/c/base.toml", "[tool]\na = 1\nb = 2\n"),
        ("/c/child.json", r#"{"INHERIT": "base.toml", "tool": {"b": 3}}"#),
    ]);
    let node = Loader::new().source(src).inherit(true).load_file("/c/child.json", None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"tool": {"a": 1, "b": 3}}));
}

#[test]
fn expand_env_for_other_formats() {
    // SAFETY: unique variable name.
    unsafe { std::env::set_var("CONFIGZ_T_EXPAND", "secret") };
    let l = Loader::new().expand_env(true);
    let node = l
        .load_str(
            r#"{"a": "{env:CONFIGZ_T_EXPAND}", "b": "{env:CONFIGZ_T_NOPE:d}"}"#,
            Format::Json,
            None,
        )
        .unwrap();
    assert_eq!(json(&node), serde_json::json!({"a": "secret", "b": "d"}));
}

#[test]
fn local_files() {
    let dir = std::env::temp_dir().join(format!("configz-loader-{}", std::process::id()));
    std::fs::create_dir_all(dir.join("sub")).unwrap();
    std::fs::write(dir.join("base.yaml"), "a: 1\nb: 1\n").unwrap();
    std::fs::write(
        dir.join("sub/child.yaml"),
        "INHERIT: ../base.yaml\nb: 2\ninc: !include ../base.yaml\n",
    )
    .unwrap();
    let node =
        Loader::new().inherit(true).load_file(dir.join("sub/child.yaml").as_path(), None).unwrap();
    assert_eq!(json(&node), serde_json::json!({"a": 1, "b": 2, "inc": {"a": 1, "b": 1}}));
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn unknown_tags_survive_with_resolved_children() {
    // SAFETY: unique variable name.
    unsafe { std::env::set_var("CONFIGZ_T_CHILD", "7") };
    let node = Loader::new()
        .load_str("p: !person {age: !ENV CONFIGZ_T_CHILD}", Format::Yaml, None)
        .unwrap();
    let p = node.as_map().unwrap().get_str("p").unwrap();
    assert_eq!(p.tag.as_deref(), Some("!person"));
    assert_eq!(p.as_map().unwrap().get_str("age").unwrap().value, Value::Int(7));
}
