//! YAML parser and emitter: spans, core schema, tags, anchors, merge keys,
//! errors, dump options and round trips.

use std::sync::Arc;

use configz::formats::yaml;
use configz::{DumpOptions, Error, Location, Node, Value};

fn y(text: &str) -> Node {
    yaml::parse(text, None).unwrap_or_else(|e| panic!("{text:?}: {e}"))
}

fn err(text: &str) -> Error {
    match yaml::parse(text, None) {
        Ok(n) => panic!("{text:?} parsed as {n:?}"),
        Err(e) => e,
    }
}

fn s(v: &str) -> Node {
    Node::str(v)
}

fn i(v: i64) -> Node {
    Node::new(Value::Int(v))
}

fn f(v: f64) -> Node {
    Node::new(Value::Float(v))
}

fn b(v: bool) -> Node {
    Node::new(Value::Bool(v))
}

fn null() -> Node {
    Node::null()
}

fn seq(items: Vec<Node>) -> Node {
    Node::new(Value::Seq(items))
}

fn map(entries: Vec<(Node, Node)>) -> Node {
    Node::new(Value::Map(entries.into_iter().collect()))
}

fn smap(entries: Vec<(&str, Node)>) -> Node {
    map(entries.into_iter().map(|(k, v)| (s(k), v)).collect())
}

fn get<'a>(n: &'a Node, key: &str) -> &'a Node {
    n.as_map().and_then(|m| m.get_str(key)).unwrap_or_else(|| panic!("no key {key:?} in {n:?}"))
}

fn dump(n: &Node) -> String {
    yaml::dump(n, &DumpOptions::default()).unwrap()
}

fn dump_with(n: &Node, o: DumpOptions) -> String {
    yaml::dump(n, &o).unwrap()
}

// ---------------------------------------------------------------- parsing

#[test]
fn documents() {
    assert_eq!(y(""), null());
    assert_eq!(y("# just a comment\n"), null());
    assert_eq!(y("---\n"), null());
    assert_eq!(y("--- 5\n...\n"), i(5));
    let e = err("a: 1\n---\nb: 2\n");
    assert!(e.to_string().contains("single document"), "{e}");
    assert_eq!(e.span().unwrap().start.line, 2);
    let docs = yaml::parse_all("a: 1\n---\nb: 2\n--- \n", None).unwrap();
    assert_eq!(docs, vec![smap(vec![("a", i(1))]), smap(vec![("b", i(2))]), null()]);
    assert!(yaml::parse_all("", None).unwrap().is_empty());
}

#[test]
fn spans() {
    let loc = Arc::new(Location::new("/etc/app.yaml"));
    let text = "a: 1\nlist:\n  - x\n  - {k: é}\ntagged: !t  v\n";
    let n = yaml::parse(text, Some(loc.clone())).unwrap();
    let root = n.span.as_ref().unwrap();
    assert_eq!(root.location.as_deref(), Some(&*loc));
    assert_eq!((root.start.line, root.start.column, root.start.offset), (1, 1, 0));

    let one = get(&n, "a").span.clone().unwrap();
    assert_eq!((one.start.line, one.start.column, one.start.offset), (1, 4, 3));
    assert_eq!((one.end.line, one.end.column, one.end.offset), (1, 5, 4));

    let list = get(&n, "list");
    let x = list.as_seq().unwrap()[0].span.clone().unwrap();
    assert_eq!((x.start.line, x.start.column, x.start.offset), (3, 5, 15));
    let flow = list.as_seq().unwrap()[1].clone();
    let fs = flow.span.clone().unwrap();
    assert_eq!((fs.start.line, fs.start.column), (4, 5));
    assert_eq!((fs.end.line, fs.end.column, fs.end.offset), (4, 11, 28));
    assert_eq!(&text[fs.start.offset..fs.end.offset], "{k: é}");

    // Keys have spans too; a tagged node starts at its tag.
    let key = n.as_map().unwrap().keys().nth(1).unwrap().span.clone().unwrap();
    assert_eq!((key.start.line, key.start.column), (2, 1));
    let t = get(&n, "tagged").span.clone().unwrap();
    assert_eq!(&text[t.start.offset..t.end.offset], "!t  v");
    assert_eq!(t.to_string(), "/etc/app.yaml:5:9");
}

#[test]
fn core_schema() {
    let n = y("
nulls: [~, null, Null, NULL, ]
empty:
bool: [true, True, TRUE, false, False, FALSE]
yaml11: [yes, no, on, off, y, n]
int: [0, -1, +2, 0777, 0o17, 0x1f, 9223372036854775807]
big: 9223372036854775808
float: [1.5, -.5, 1., 1e3, 6.02E+23, .inf, -.Inf, +.INF]
nan: .nan
str: [1_000, 0b10, '1', \"true\", 12:30, 1.2.3]
block: |
  123
");
    assert_eq!(get(&n, "nulls"), &seq(vec![null(), null(), null(), null()]));
    assert_eq!(get(&n, "empty"), &null());
    assert_eq!(
        get(&n, "bool"),
        &seq(vec![b(true), b(true), b(true), b(false), b(false), b(false)])
    );
    assert_eq!(get(&n, "yaml11"), &seq(["yes", "no", "on", "off", "y", "n"].map(s).to_vec()));
    assert_eq!(get(&n, "int"), &seq(vec![i(0), i(-1), i(2), i(777), i(15), i(31), i(i64::MAX)]));
    assert_eq!(get(&n, "big"), &s("9223372036854775808"));
    assert_eq!(
        get(&n, "float"),
        &seq(vec![
            f(1.5),
            f(-0.5),
            f(1.0),
            f(1000.0),
            f(6.02e23),
            f(f64::INFINITY),
            f(f64::NEG_INFINITY),
            f(f64::INFINITY)
        ])
    );
    assert!(matches!(get(&n, "nan").value, Value::Float(x) if x.is_nan()));
    assert_eq!(
        get(&n, "str"),
        &seq(["1_000", "0b10", "1", "true", "12:30", "1.2.3"].map(s).to_vec())
    );
    assert_eq!(get(&n, "block"), &s("123\n"));
}

#[test]
fn resolve_plain_is_exported() {
    assert_eq!(yaml::resolve_plain("42"), Value::Int(42));
    assert_eq!(yaml::resolve_plain("yes"), Value::Str("yes".into()));
    assert_eq!(yaml::resolve_plain(""), Value::Null);
}

#[test]
fn core_tags_are_applied() {
    let n = y("
- !!str 12
- !!str
- !!int '12'
- !!float 1
- !!bool \"true\"
- !!null ''
- !!seq [a]
- !!map {a: 1}
- ! 12
- ! [1]
- !<tag:yaml.org,2002:int> 7
");
    assert_eq!(
        n,
        seq(vec![
            s("12"),
            s(""),
            i(12),
            f(1.0),
            b(true),
            null(),
            seq(vec![s("a")]),
            smap(vec![("a", i(1))]),
            s("12"),
            seq(vec![i(1)]),
            i(7),
        ])
    );
    assert!(n.as_seq().unwrap().iter().all(|n| n.tag.is_none()));
    for bad in [
        "!!int x",
        "!!int 1.5",
        "!!bool yes",
        "!!null 0",
        "!!float abc",
        "!!map [1]",
        "!!seq {}",
        "!!str [a]",
        "!!int {}",
        "!!seq x",
    ] {
        let e = err(bad);
        assert!(matches!(e, Error::Syntax { snippet: Some(_), .. }), "{bad}: {e:?}");
    }
}

#[test]
fn other_tags_are_kept() {
    let n = y("
%TAG !e! tag:example.com,2000:app/
---
fn: !!python/name:os.getcwd
env: !ENV HOME
num: !person 12
person: !person {name: x}
list: !list [1]
binary: !!binary aGk=
expanded: !e!thing x
verbatim: !<tag:other.org,2001:v> y
local_verbatim: !<!local> z
");
    let tag = |k| get(&n, k).tag.as_deref();
    assert_eq!(tag("fn"), Some("tag:yaml.org,2002:python/name:os.getcwd"));
    assert_eq!(get(&n, "fn").value, Value::Str(String::new()));
    assert_eq!(tag("env"), Some("!ENV"));
    assert_eq!(get(&n, "env").as_str(), Some("HOME"));
    // A scalar with a kept tag is not typed.
    assert_eq!(get(&n, "num").value, Value::Str("12".into()));
    assert_eq!(tag("person"), Some("!person"));
    assert_eq!(get(&n, "person").as_map().unwrap().get_str("name"), Some(&s("x")));
    assert_eq!(tag("list"), Some("!list"));
    assert_eq!(tag("binary"), Some("tag:yaml.org,2002:binary"));
    assert_eq!(tag("expanded"), Some("tag:example.com,2000:app/thing"));
    assert_eq!(tag("verbatim"), Some("tag:other.org,2001:v"));
    assert_eq!(tag("local_verbatim"), Some("!local"));
}

#[test]
fn anchors_and_aliases() {
    let n = y("
base: &b {x: 1, y: [1, 2]}
copy: *b
scalar: &s hello
again: *s
seq: &l [*s, *b]
");
    assert_eq!(get(&n, "copy"), get(&n, "base"));
    assert_eq!(get(&n, "again"), &s("hello"));
    assert_eq!(get(&n, "seq"), &seq(vec![s("hello"), get(&n, "base").clone()]));
    // Re-defining an anchor: later aliases see the newest definition.
    let n = y("- &a 1\n- *a\n- &a 2\n- *a\n");
    assert_eq!(n, seq(vec![i(1), i(1), i(2), i(2)]));

    let e = err("a: *missing\n");
    assert_eq!(e.span().unwrap().start.line, 1);
    let e = err("&a [1, *a]\n");
    assert!(e.to_string().contains("recursive"), "{e}");
    let e = err("&a {k: *a}\n");
    assert!(e.to_string().contains("recursive"), "{e}");
}

#[test]
fn alias_bomb_is_stopped() {
    let mut text = String::from("a: &a [x, x, x, x, x, x, x, x, x, x]\n");
    let mut prev = 'a';
    for name in 'b'..='j' {
        let refs = vec![format!("*{prev}"); 10].join(", ");
        text.push_str(&format!("{name}: &{name} [{refs}]\n"));
        prev = name;
    }
    let e = err(&text);
    assert!(e.to_string().contains("alias"), "{e}");
    // A moderate amount of aliasing is fine.
    let ok = "a: &a [1, 2, 3]\nb: &b [*a, *a, *a]\nc: [*b, *b, *b]\n";
    assert_eq!(get(&y(ok), "c").as_seq().unwrap().len(), 3);
}

#[test]
fn merge_keys() {
    let n = y("
base: &base {a: 1, b: 2}
other: &other {b: 3, c: 4}
one:
  <<: *base
  b: 20
list:
  x: 0
  <<: [*base, *other]
  a: 10
inline:
  <<: {z: 26}
quoted:
  '<<': *base
tagged:
  !!str <<: 1
");
    assert_eq!(get(&n, "one"), &smap(vec![("a", i(1)), ("b", i(20))]));
    // Merged keys first, earlier sources win, explicit keys win over all.
    assert_eq!(get(&n, "list"), &smap(vec![("a", i(10)), ("b", i(2)), ("c", i(4)), ("x", i(0))]));
    assert_eq!(get(&n, "inline"), &smap(vec![("z", i(26))]));
    assert_eq!(get(&n, "quoted"), &smap(vec![("<<", get(&n, "base").clone())]));
    assert_eq!(get(&n, "tagged"), &smap(vec![("<<", i(1))]));

    for bad in ["<<: 1\n", "<<: [{a: 1}, 2]\n", "<<: [[1]]\n"] {
        let e = err(bad);
        assert!(e.to_string().contains("merge"), "{bad}: {e}");
    }
}

#[test]
fn duplicate_keys_keep_first_position_last_value() {
    let n = y("a: 1\nb: 2\na: 3\n");
    let m = n.as_map().unwrap();
    assert_eq!(m.keys().cloned().collect::<Vec<_>>(), vec![s("a"), s("b")]);
    assert_eq!(m.get_str("a"), Some(&i(3)));
}

#[test]
fn complex_keys() {
    let n = y("
1: int
true: bool
~: tilde
1.5: float
? [1, 2]
: seq
? {a: 1}
: map
[x]: flow seq
");
    let m = n.as_map().unwrap();
    assert_eq!(m.get(&i(1)), Some(&s("int")));
    assert_eq!(m.get(&b(true)), Some(&s("bool")));
    assert_eq!(m.get(&null()), Some(&s("tilde")));
    assert_eq!(m.get(&f(1.5)), Some(&s("float")));
    assert_eq!(m.get(&seq(vec![i(1), i(2)])), Some(&s("seq")));
    assert_eq!(m.get(&smap(vec![("a", i(1))])), Some(&s("map")));
    assert_eq!(m.get(&seq(vec![s("x")])), Some(&s("flow seq")));
}

#[test]
fn scalar_styles() {
    let n = y(r#"
single: 'it''s'
double: "tab\there \u00e9 \x41"
literal: |
  line 1
   indented

  last
folded: >
  folded
  text

  para
keep: |+
  kept

strip: |-
  stripped
plain_multi: a
  b
"#);
    assert_eq!(get(&n, "single"), &s("it's"));
    assert_eq!(get(&n, "double"), &s("tab\there é A"));
    assert_eq!(get(&n, "literal"), &s("line 1\n indented\n\nlast\n"));
    assert_eq!(get(&n, "folded"), &s("folded text\npara\n"));
    assert_eq!(get(&n, "keep"), &s("kept\n\n"));
    assert_eq!(get(&n, "strip"), &s("stripped"));
    assert_eq!(get(&n, "plain_multi"), &s("a b"));
}

#[test]
fn syntax_errors_have_snippets() {
    let text = "a: 1\nb: [x\nc: 3\n";
    let e = err(text);
    let Error::Syntax { message, span, snippet } = &e else { panic!("{e:?}") };
    assert!(!message.is_empty());
    let span = span.as_ref().unwrap();
    assert_eq!(span.start.line, 3);
    let snippet = snippet.as_ref().unwrap();
    assert!(snippet.contains("3 | c: 3\n"), "{snippet}");
    assert!(snippet.contains('^'), "{snippet}");

    let loc = Arc::new(Location::new("conf.yaml"));
    let e = yaml::parse("a: b: c\n", Some(loc)).unwrap_err();
    assert!(e.to_string().contains("(at conf.yaml:1:"), "{e}");
    for bad in ["key: 'unclosed\n", "- a\nb: c\n", "a:\n\t- b\n", "{a: 1\n"] {
        assert!(matches!(err(bad), Error::Syntax { snippet: Some(_), .. }), "{bad}");
    }
}

// ---------------------------------------------------------------- dumping

#[test]
fn dump_block_style() {
    let n = smap(vec![
        ("name", s("app")),
        ("port", i(8080)),
        ("ratio", f(0.5)),
        ("debug", b(false)),
        ("nothing", null()),
        ("list", seq(vec![s("a"), smap(vec![("k", i(1)), ("l", i(2))]), seq(vec![i(1), i(2)])])),
        ("nested", smap(vec![("deep", smap(vec![("x", s("z"))]))])),
        ("empty_map", map(vec![])),
        ("empty_list", seq(vec![])),
    ]);
    let expected = "\
name: app
port: 8080
ratio: 0.5
debug: false
nothing: null
list:
  - a
  - k: 1
    l: 2
  - - 1
    - 2
nested:
  deep:
    x: z
empty_map: {}
empty_list: []
";
    assert_eq!(dump(&n), expected);
    assert_eq!(y(expected), n);
}

#[test]
fn dump_indent() {
    let n = smap(vec![("a", smap(vec![("b", seq(vec![smap(vec![("c", i(1)), ("d", i(2))])]))]))]);
    let o = DumpOptions { indent: Some(4), ..Default::default() };
    let out = dump_with(&n, o);
    assert_eq!(out, "a:\n    b:\n        -   c: 1\n            d: 2\n");
    assert_eq!(y(&out), n);
    let o = DumpOptions { indent: Some(1), ..Default::default() };
    let out = dump_with(&n, o);
    assert_eq!(out, "a:\n b:\n  - c: 1\n    d: 2\n");
    assert_eq!(y(&out), n);
}

#[test]
fn dump_sort_keys() {
    let n = map(vec![
        (s("b"), smap(vec![("z", i(1)), ("a", i(2))])),
        (s("a"), i(1)),
        (i(3), i(0)),
        (null(), i(0)),
    ]);
    let o = DumpOptions { sort_keys: true, ..Default::default() };
    assert_eq!(dump_with(&n, o), "null: 0\n3: 0\na: 1\nb:\n  a: 2\n  z: 1\n");
}

#[test]
fn dump_flow_style() {
    let n = smap(vec![
        ("a", seq(vec![i(1), s("x, y"), smap(vec![("k", s("a:b"))])])),
        ("b", map(vec![])),
        ("c", s("multi\nline")),
        ("t", Node::new(Value::Seq(vec![i(1)])).with_tag("!tagged")),
    ]);
    let o = DumpOptions { flow_style: true, ..Default::default() };
    let out = dump_with(&n, o);
    assert_eq!(out, "{a: [1, 'x, y', {k: 'a:b'}], b: {}, c: \"multi\\nline\", t: !tagged [1]}\n");
    assert_eq!(y(&out), n);
    let complex = map(vec![(seq(vec![i(1)]), s("v")), (smap(vec![("a", i(1))]), s("w"))]);
    let out = dump_with(&complex, DumpOptions { flow_style: true, ..Default::default() });
    assert_eq!(out, "{? [1] : v, ? {a: 1} : w}\n");
    assert_eq!(y(&out), complex);
}

#[test]
fn dump_unicode() {
    let n = smap(vec![("name", s("café ☕ 🦀")), ("ü", s("x"))]);
    assert_eq!(dump(&n), "name: café ☕ 🦀\nü: x\n");
    let o = DumpOptions { allow_unicode: false, ..Default::default() };
    let out = dump_with(&n, o);
    assert_eq!(out, "name: \"caf\\xE9 \\u2615 \\U0001F980\"\n\"\\xFC\": x\n");
    assert!(out.is_ascii());
    assert_eq!(y(&out), n);
}

#[test]
fn dump_quotes_ambiguous_strings() {
    let cases = [
        // YAML 1.2 types
        ("true", "'true'"),
        ("null", "'null'"),
        ("~", "'~'"),
        ("", "''"),
        ("12", "'12'"),
        ("0x1F", "'0x1F'"),
        ("1.5", "'1.5'"),
        (".inf", "'.inf'"),
        // YAML 1.1 types
        ("yes", "'yes'"),
        ("No", "'No'"),
        ("on", "'on'"),
        ("OFF", "'OFF'"),
        ("y", "'y'"),
        ("n", "'n'"),
        ("0777", "'0777'"),
        ("1_000", "'1_000'"),
        ("0b101", "'0b101'"),
        ("12:30", "'12:30'"),
        ("2024-01-02", "'2024-01-02'"),
        ("<<", "'<<'"),
        ("=", "'='"),
        // syntax
        (" lead", "' lead'"),
        ("trail ", "'trail '"),
        ("a: b", "'a: b'"),
        ("a #b", "'a #b'"),
        ("ends:", "'ends:'"),
        ("- item", "'- item'"),
        ("-", "'-'"),
        ("---", "'---'"),
        ("...", "'...'"),
        ("#c", "'#c'"),
        ("&a", "'&a'"),
        ("*a", "'*a'"),
        ("!t", "'!t'"),
        ("%x", "'%x'"),
        ("@x", "'@x'"),
        ("`x", "'`x'"),
        ("[x", "'[x'"),
        ("{x", "'{x'"),
        ("|x", "'|x'"),
        (">x", "'>x'"),
        ("?x", "'?x'"),
        (":x", "':x'"),
        ("'q'", "'''q'''"),
        ("\"q\"", "'\"q\"'"),
        ("tab\there", "\"tab\\there\""),
        ("bell\x07", "\"bell\\a\""),
        ("nul\0", "\"nul\\0\""),
        ("bom\u{feff}", "\"bom\\uFEFF\""),
        ("ls\u{2028}", "\"ls\\L\""),
        ("cr\r\n", "\"cr\\r\\n\""),
        // plain is fine
        ("hello world", "hello world"),
        ("a:b", "a:b"),
        ("a#b", "a#b"),
        ("-x", "-x"),
        ("1.2.3", "1.2.3"),
        ("v1", "v1"),
        ("it's", "it's"),
        ("x, y", "x, y"),
        ("http://x.org/a?b=c", "http://x.org/a?b=c"),
    ];
    for (value, expected) in cases {
        let out = dump(&smap(vec![("k", s(value))]));
        assert_eq!(out, format!("k: {expected}\n"), "{value:?}");
        assert_eq!(get(&y(&out), "k"), &s(value), "{value:?} via {out:?}");
        // The same string as a key.
        let out = dump(&map(vec![(s(value), i(1))]));
        assert_eq!(y(&out), map(vec![(s(value), i(1))]), "{value:?} via {out:?}");
    }
}

#[test]
fn dump_literal_blocks() {
    let n = smap(vec![
        ("clip", s("a\nb\n")),
        ("strip", s("a\nb")),
        ("keep", s("a\n\n")),
        ("indented", s("  code\nmore\n")),
        ("blank", s("a\n\nb\n")),
        ("lead", s("\nx")),
        ("items", seq(vec![s("one\ntwo\n"), s(" sp\n")])),
    ]);
    let out = dump(&n);
    let expected = "\
clip: |
  a
  b
strip: |-
  a
  b
keep: |+
  a

indented: |2
    code
  more
blank: |
  a

  b
lead: |-

  x
items:
  - |
    one
    two
  - |2
     sp
";
    assert_eq!(out, expected);
    assert_eq!(y(&out), n);
    // Not literal: trailing spaces, control characters, only whitespace.
    for v in ["a \nb", "a\n\x01", "\n\n", " \n"] {
        let out = dump(&smap(vec![("k", s(v))]));
        assert!(out.starts_with("k: \""), "{v:?}: {out}");
        assert_eq!(get(&y(&out), "k"), &s(v));
    }
}

#[test]
fn dump_tags() {
    let n = smap(vec![
        ("p", smap(vec![("name", s("x"))]).with_tag("!person")),
        ("fn", s("").with_tag("tag:yaml.org,2002:python/name:os.getcwd")),
        ("env", s("HOME").with_tag("!ENV")),
        ("num", s("12").with_tag("!t")),
        ("l", seq(vec![s("a")]).with_tag("!l")),
        ("e", map(vec![]).with_tag("!e")),
        ("uri", s("v").with_tag("tag:example.com,2000:x")),
        ("odd", s("v").with_tag("!a!b c")),
        ("items", seq(vec![smap(vec![("a", i(1))]).with_tag("!m"), s("x").with_tag("!s")])),
    ]);
    let out = dump(&n);
    let expected = "\
p: !person
  name: x
fn: !!python/name:os.getcwd ''
env: !ENV HOME
num: !t '12'
l: !l
  - a
e: !e {}
uri: !<tag:example.com,2000:x> v
odd: !<!a!b%20c> v
items:
  - !m
    a: 1
  - !s x
";
    assert_eq!(out, expected);
    assert_eq!(y(&out), n);
    let root = smap(vec![("a", i(1))]).with_tag("!root");
    assert_eq!(dump(&root), "--- !root\na: 1\n");
    assert_eq!(y(&dump(&root)), root);
}

#[test]
fn dump_special_floats() {
    let n =
        seq(vec![f(f64::INFINITY), f(f64::NEG_INFINITY), f(1e100), f(-2.5e-8), f(1.0), f(-0.0)]);
    let out = dump(&n);
    assert_eq!(out, "- .inf\n- -.inf\n- 1.0e+100\n- -2.5e-8\n- 1.0\n- -0.0\n");
    assert_eq!(y(&out), n);
    let nan = dump(&f(f64::NAN));
    assert_eq!(nan, ".nan\n");
    assert!(matches!(y(&nan).value, Value::Float(x) if x.is_nan()));
}

#[test]
fn dump_complex_keys() {
    let n = map(vec![
        (seq(vec![i(1), i(2)]), s("seq")),
        (smap(vec![("a", i(1)), ("b", i(2))]), seq(vec![s("x"), s("z")])),
        (seq(vec![]), s("empty")),
        (i(1), s("int")),
        (null(), s("null")),
        (b(false), s("bool")),
        (s("multi\nline"), s("str")),
        (s(&"k".repeat(1100)), s("long")),
    ]);
    let out = dump(&n);
    assert!(out.starts_with(
        "? - 1\n  - 2\n: seq\n? a: 1\n  b: 2\n: - x\n  - z\n? []\n: empty\n1: int\nnull: 'null'\nfalse: bool\n\"multi\\nline\": str\n? kkk"
    ), "{out}");
    assert_eq!(y(&out), n);
}

#[test]
fn dump_root_scalars() {
    for n in [
        null(),
        i(1),
        s("text"),
        s("multi\nline\n"),
        s("yes"),
        seq(vec![]),
        map(vec![]),
        s("x").with_tag("!t"),
    ] {
        let out = dump(&n);
        assert_eq!(y(&out), n, "{out:?}");
    }
    assert_eq!(dump(&s("multi\nline\n")), "|\n  multi\n  line\n");
}

// ---------------------------------------------------------------- round trip

fn tricky() -> Node {
    let strings = [
        "",
        " ",
        "  x  ",
        "yes",
        "No",
        "ON",
        "off",
        "y",
        "N",
        "~",
        "null",
        "true",
        "False",
        "0",
        "-1",
        "+1",
        "0777",
        "0o17",
        "0x1F",
        "1_000",
        "1e3",
        ".5",
        "1.",
        ".inf",
        "-.inf",
        ".nan",
        "12:30:00",
        "2001-12-14",
        "<<",
        "=",
        "-",
        "--",
        "---",
        "...",
        "- a",
        "? a",
        ": a",
        "a:",
        "a: b",
        "a #b",
        "#",
        "&",
        "*",
        "!",
        "|",
        ">",
        "%",
        "@",
        "`",
        "'",
        "\"",
        "\\",
        "[]",
        "{}",
        ",",
        "a,b",
        "[a]",
        "{a: b}",
        "tab\t",
        "\t",
        "\n",
        "\n\n",
        "a\n",
        "a\nb",
        "a\nb\n",
        "a\nb\n\n",
        "\na",
        " a\nb",
        "a \nb",
        "é",
        "🦀",
        "\u{85}",
        "\u{a0}",
        "\u{2028}",
        "\u{feff}",
        "\u{7f}",
        "\x1b[0m",
        "\0",
        "\r",
        "\r\n",
        "C:\\path",
        "it's",
        "say \"hi\"",
        "https://example.org/a?b=c#d",
        "\tx\ny\n",
        "x\n\ty",
        "# not a comment\n--- not a marker\n",
        "key=value",
        "x".repeat(2000).leak(),
    ];
    let mut entries: Vec<(Node, Node)> =
        strings.iter().enumerate().map(|(ix, v)| (s(&format!("s{ix}")), s(v))).collect();
    // The same strings as keys.
    entries.push((s("as_keys"), map(strings.iter().map(|v| (s(v), i(1))).collect())));
    entries.push((s("in_flow_like_seq"), seq(strings.iter().map(|v| s(v)).collect())));
    entries.push((
        s("scalars"),
        seq(vec![
            null(),
            b(true),
            b(false),
            i(0),
            i(i64::MIN),
            i(i64::MAX),
            f(0.1),
            f(-0.0),
            f(1e-300),
            f(1.7976931348623157e308),
            f(f64::INFINITY),
            f(f64::NEG_INFINITY),
            f(123_456_789.123),
        ]),
    ));
    entries.push((
        s("nesting"),
        seq(vec![
            seq(vec![seq(vec![]), seq(vec![seq(vec![i(1)])])]),
            map(vec![]),
            smap(vec![("a", seq(vec![smap(vec![("b", smap(vec![]))])]))]),
            smap(vec![("lit", s("x\ny\n")), ("after", i(1))]),
            seq(vec![s("x\ny"), s("z")]),
            seq(vec![map(vec![(seq(vec![i(1)]), s("v")), (s("k"), s("w"))])]),
            seq(vec![seq(vec![s("a\nb\n"), smap(vec![("deep", s(" x\ny\n"))])])]),
        ]),
    ));
    entries.push((
        s("complex_keys"),
        map(vec![
            (seq(vec![i(1), seq(vec![s("a\nb")])]), s("v")),
            (smap(vec![("k", smap(vec![("n", null())]))]), smap(vec![("x", i(1))])),
            (map(vec![]), seq(vec![])),
            (i(-5), null()),
            (f(2.5), b(true)),
            (b(true), f(-1.0)),
            (null(), s("")),
            (s("x\ny\n"), s("multi-line key")),
            (s("1").with_tag("!t"), i(1)),
            (seq(vec![]).with_tag("!t"), i(2)),
            (seq(vec![s("a"), s("b")]).with_tag("!t"), i(3)),
            (smap(vec![("lit", s("l\nm\n"))]), i(4)),
        ]),
    ));
    entries.push((
        s("tags"),
        seq(vec![
            s("x").with_tag("!local"),
            s("").with_tag("!empty"),
            s("a\nb\n").with_tag("!lit"),
            s("12").with_tag("tag:yaml.org,2002:python/name:x.y"),
            s("v").with_tag("tag:example.com,2000:app/x"),
            s("v").with_tag("tag:ex ample.com:é"),
            s("v").with_tag("!a!b"),
            s("v").with_tag("!"),
            smap(vec![("a", i(1))]).with_tag("!m"),
            seq(vec![smap(vec![("a", i(1))]).with_tag("!m")]).with_tag("!s"),
            map(vec![]).with_tag("tag:yaml.org,2002:set"),
            seq(vec![]).with_tag("!e"),
        ]),
    ));
    map(entries)
}

#[test]
fn round_trip() {
    let n = tricky();
    let options = [
        DumpOptions::default(),
        DumpOptions { indent: Some(4), ..Default::default() },
        DumpOptions { indent: Some(1), ..Default::default() },
        DumpOptions { indent: Some(9), ..Default::default() },
        DumpOptions { flow_style: true, ..Default::default() },
        DumpOptions { allow_unicode: false, ..Default::default() },
        DumpOptions { allow_unicode: false, flow_style: true, indent: Some(3), sort_keys: false },
    ];
    for o in options {
        let out = yaml::dump(&n, &o).unwrap();
        let back = yaml::parse(&out, None).unwrap_or_else(|e| panic!("{o:?}: {e}\n{out}"));
        if back != n {
            let (Value::Map(a), Value::Map(b)) = (&n.value, &back.value) else { panic!() };
            for ((ka, va), (kb, vb)) in a.iter().zip(b.iter()) {
                assert_eq!((ka, va), (kb, vb), "{o:?}\n{out}");
            }
            panic!("{o:?}: lengths differ\n{out}");
        }
        if !o.allow_unicode {
            assert!(out.is_ascii(), "{o:?}");
        }
    }
}

#[test]
fn round_trip_parsed_documents() {
    let docs = [
        "a: 1\nb: [1, 2, {c: d}]\n",
        "base: &b {x: 1}\nderived:\n  <<: *b\n  y: 2\n",
        "? [1, 2]\n: x\n? {a: 1}\n: y\n",
        "s: |\n  text\n   more\nf: >-\n  folded\n  text\n",
        "t: !custom {a: 1}\nu: !!binary aGk=\nv: !ENV [A, B]\n",
        "%TAG !e! tag:example.com,2000:\n---\nx: !e!y z\n",
        "- 'yes'\n- \"0777\"\n- \"\\t\\u00e9\"\n- ~\n- .inf\n",
    ];
    for text in docs {
        let n = y(text);
        let out = dump(&n);
        assert_eq!(y(&out), n, "{text}\n=> {out}");
        let out = dump_with(&n, DumpOptions { flow_style: true, ..Default::default() });
        let back = y(&out);
        // NaN != NaN: compare the dumps instead.
        assert_eq!(dump(&back), dump(&n), "{text}\n=> {out}");
    }
}

#[test]
fn sort_keys_is_deterministic_and_reparses() {
    let n = tricky();
    let o = DumpOptions { sort_keys: true, ..Default::default() };
    let out = yaml::dump(&n, &o).unwrap();
    let back = y(&out);
    assert_eq!(yaml::dump(&back, &o).unwrap(), out);
    assert_eq!(back.as_map().unwrap().len(), n.as_map().unwrap().len());
}

/// A block scalar that ends the text without a final line break has no
/// trailing `\n` (YAML 1.2 `b-chomped-last`, libyaml); granit adds one.
#[test]
fn block_scalar_at_end_of_input_without_line_break() {
    let s = |t: &str| {
        let n = configz::formats::yaml::parse(t, None).unwrap();
        n.as_map().unwrap().get_str("a").unwrap().as_str().unwrap().to_owned()
    };
    assert_eq!(s("a: |\n  x\n  y"), "x\ny");
    assert_eq!(s("a: |+\n  x"), "x");
    assert_eq!(s("a: >\n  x\n  y"), "x y");
    assert_eq!(s("a: |\n  # not a comment"), "# not a comment");
    assert_eq!(s("a: |\n    indented"), "indented");
    // Line breaks that are really there are kept.
    assert_eq!(s("a: |\n  x\n  y\n"), "x\ny\n");
    assert_eq!(s("a: |\n  x\n# c"), "x\n");
    assert_eq!(s("a: |\n  x\n  "), "x\n");
    assert_eq!(s("a: |+\n  x\n\n"), "x\n\n");
    assert_eq!(s("a: |-\n  x"), "x");
}
