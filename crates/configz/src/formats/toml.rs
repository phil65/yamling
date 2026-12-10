//! TOML parser and dumper on the `toml` crate.
//!
//! Every value, key and table gets a span. Datetimes become strings, exactly
//! as written in the source (`1979-05-27T07:32:00Z`, `07:32:00`, ...).

use std::sync::Arc;

use toml::Spanned;
use toml::de::{DeTable, DeValue};

use crate::error::{Error, Result};
use crate::formats::DumpOptions;
use crate::formats::common::LineIndex;
use crate::location::Location;
use crate::node::{Mapping, Node, Value};
use crate::serde_impl::key_string;

pub fn parse(text: &str, location: Option<Arc<Location>>) -> Result<Node> {
    let index = LineIndex::new(text);
    let table = DeTable::parse(text).map_err(|err| {
        let span = err.span().map(|range| index.span(range, &location));
        Error::syntax(format!("invalid TOML: {}", err.message().trim_end()), span, Some(text))
    })?;
    let ctx = Ctx { text, index: &index, location: &location };
    let map = ctx.table(table.into_inner())?;
    // The root table spans the whole document.
    Ok(Node::new(Value::Map(map)).with_span(Some(index.span(0..text.len(), &location))))
}

struct Ctx<'a> {
    text: &'a str,
    index: &'a LineIndex<'a>,
    location: &'a Option<Arc<Location>>,
}

impl Ctx<'_> {
    fn table(&self, table: DeTable<'_>) -> Result<Mapping> {
        let mut map = Mapping::new();
        for (key, value) in table {
            let key_span = self.index.span(key.span(), self.location);
            let key = Node::str(key.into_inner().into_owned()).with_span(Some(key_span));
            map.insert(key, self.value(value)?);
        }
        Ok(map)
    }

    fn value(&self, value: Spanned<DeValue<'_>>) -> Result<Node> {
        let range = value.span();
        let span = self.index.span(range.clone(), self.location);
        let value = match value.into_inner() {
            DeValue::String(s) => Value::Str(s.into_owned()),
            DeValue::Integer(int) => match i64::from_str_radix(int.as_str(), int.radix()) {
                Ok(i) => Value::Int(i),
                Err(_) => {
                    return Err(Error::syntax(
                        "invalid TOML: integer out of range (TOML integers are 64-bit)",
                        Some(span),
                        Some(self.text),
                    ));
                }
            },
            DeValue::Float(float) => match parse_float(float.as_str()) {
                Some(f) => Value::Float(f),
                None => {
                    return Err(Error::syntax(
                        "invalid TOML: float out of range",
                        Some(span),
                        Some(self.text),
                    ));
                }
            },
            DeValue::Boolean(b) => Value::Bool(b),
            DeValue::Datetime(dt) => Value::Str(match self.text.get(range) {
                Some(written) if !written.is_empty() => written.to_owned(),
                _ => dt.to_string(),
            }),
            DeValue::Array(items) => {
                Value::Seq(items.into_iter().map(|item| self.value(item)).collect::<Result<_>>()?)
            }
            DeValue::Table(table) => Value::Map(self.table(table)?),
        };
        Ok(Node::new(value).with_span(Some(span)))
    }
}

/// A TOML float literal (underscores already removed): decimals, exponents,
/// `inf`, `nan` with an optional sign. Overflow to infinity is an error.
fn parse_float(s: &str) -> Option<f64> {
    let unsigned = s.trim_start_matches(['+', '-']);
    let negative = s.starts_with('-');
    match unsigned {
        "nan" => Some(if negative { -f64::NAN } else { f64::NAN }),
        "inf" => Some(if negative { f64::NEG_INFINITY } else { f64::INFINITY }),
        _ => s.parse::<f64>().ok().filter(|f| f.is_finite()),
    }
}

/// Write a mapping as a TOML document: sub-tables as `[a.b]`, lists of
/// tables as `[[a]]`, other arrays one item per line (like `tomli_w`).
///
/// - The root must be a mapping, and TOML has no null: both are
///   [`Error::Dump`] (like `tomli_w`).
/// - Non-string keys are written as strings ([`key_string`]).
/// - `sort_keys` sorts every table. `indent`, `flow_style` and
///   `allow_unicode` are ignored. Tags are dropped.
pub fn dump(node: &Node, options: &DumpOptions) -> Result<String> {
    let Value::Map(map) = &node.value else {
        return Err(Error::Dump(format!(
            "TOML needs a mapping at the top level, not a {}",
            node.kind()
        )));
    };
    let table = to_table(map, options, "")?;
    toml::to_string_pretty(&table).map_err(|err| Error::Dump(format!("TOML: {err}")))
}

fn to_table(map: &Mapping, options: &DumpOptions, path: &str) -> Result<toml::Table> {
    let mut entries: Vec<(String, &Node)> = map.iter().map(|(k, v)| (key_string(k), v)).collect();
    if options.sort_keys {
        entries.sort_by(|a, b| a.0.cmp(&b.0));
    }
    let mut table = toml::Table::new();
    for (key, value) in entries {
        let path = if path.is_empty() { key.clone() } else { format!("{path}.{key}") };
        let value = to_value(value, options, &path)?;
        table.insert(key, value);
    }
    Ok(table)
}

fn to_value(node: &Node, options: &DumpOptions, path: &str) -> Result<toml::Value> {
    Ok(match &node.value {
        Value::Null => {
            let at = if path.is_empty() { String::new() } else { format!(" at {path}") };
            return Err(Error::Dump(format!("TOML has no null value{at}")));
        }
        Value::Bool(b) => toml::Value::Boolean(*b),
        Value::Int(i) => toml::Value::Integer(*i),
        Value::Float(f) => toml::Value::Float(*f),
        Value::Str(s) => toml::Value::String(s.clone()),
        Value::Seq(items) => toml::Value::Array(
            items
                .iter()
                .enumerate()
                .map(|(ix, item)| to_value(item, options, &format!("{path}[{ix}]")))
                .collect::<Result<_>>()?,
        ),
        Value::Map(map) => toml::Value::Table(to_table(map, options, path)?),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn int(i: i64) -> Node {
        Node::new(Value::Int(i))
    }

    fn map(entries: Vec<(&str, Node)>) -> Node {
        Node::new(Value::Map(entries.into_iter().map(|(k, v)| (Node::str(k), v)).collect()))
    }

    fn get<'a>(node: &'a Node, path: &[&str]) -> &'a Node {
        path.iter().fold(node, |n, key| n.as_map().unwrap().get_str(key).unwrap())
    }

    #[test]
    fn parses_like_configz3() {
        let text =
            "key = \"value\"\nnested = { inner = \"data\" }\nlist = [\"item1\", \"item2\"]\n";
        let node = parse(text, None).unwrap();
        let expected = map(vec![
            ("key", Node::str("value")),
            ("nested", map(vec![("inner", Node::str("data"))])),
            ("list", Node::new(Value::Seq(vec![Node::str("item1"), Node::str("item2")]))),
        ]);
        assert_eq!(node, expected);
    }

    #[test]
    fn empty_documents_are_empty_tables() {
        for text in ["", "   \n   ", "# only a comment\n"] {
            assert_eq!(parse(text, None).unwrap(), map(vec![]), "{text:?}");
        }
    }

    #[test]
    fn keeps_document_order() {
        let text = "z = 1\na = 2\n[m]\ny = 3\nb = 4\n[c]\n";
        let node = parse(text, None).unwrap();
        let keys: Vec<_> = node.as_map().unwrap().keys().map(|k| k.as_str().unwrap()).collect();
        assert_eq!(keys, ["z", "a", "m", "c"]);
        let inner: Vec<_> =
            get(&node, &["m"]).as_map().unwrap().keys().map(|k| k.as_str().unwrap()).collect();
        assert_eq!(inner, ["y", "b"]);
    }

    #[test]
    fn scalars_numbers_and_unicode() {
        let text = r#"
int = 1_000
hex = 0xff
oct = 0o17
bin = 0b101
neg = -42
max = 9223372036854775807
min = -9223372036854775808
float = 6.626e-34
pinf = +inf
ninf = -inf
nan = nan
t = true
basic = "tab\tunicode \u00e9 \U0001F600"
literal = 'C:\path'
multi = """
two
lines"""
"ké" = "こんにちは"
"#;
        let node = parse(text, None).unwrap();
        let v = |k: &str| get(&node, &[k]).value.clone();
        assert_eq!(v("int"), Value::Int(1000));
        assert_eq!(v("hex"), Value::Int(255));
        assert_eq!(v("oct"), Value::Int(15));
        assert_eq!(v("bin"), Value::Int(5));
        assert_eq!(v("neg"), Value::Int(-42));
        assert_eq!(v("max"), Value::Int(i64::MAX));
        assert_eq!(v("min"), Value::Int(i64::MIN));
        assert_eq!(v("float"), Value::Float(6.626e-34));
        assert_eq!(v("pinf"), Value::Float(f64::INFINITY));
        assert_eq!(v("ninf"), Value::Float(f64::NEG_INFINITY));
        assert!(matches!(v("nan"), Value::Float(f) if f.is_nan()));
        assert_eq!(v("t"), Value::Bool(true));
        assert_eq!(v("basic"), Value::Str("tab\tunicode é 😀".into()));
        assert_eq!(v("literal"), Value::Str("C:\\path".into()));
        assert_eq!(v("multi"), Value::Str("two\nlines".into()));
        assert_eq!(v("ké"), Value::Str("こんにちは".into()));
    }

    #[test]
    fn datetimes_are_strings_as_written() {
        let text = "odt = 1979-05-27T07:32:00Z\nodt2 = 1979-05-27 00:32:00.999999-07:00\n\
                    ldt = 1979-05-27T07:32:00\nld = 1979-05-27\nlt = 07:32:00.5\n\
                    arr = [1979-05-27, 07:32:00]\n";
        let node = parse(text, None).unwrap();
        let s = |k: &str| get(&node, &[k]).as_str().unwrap().to_owned();
        assert_eq!(s("odt"), "1979-05-27T07:32:00Z");
        assert_eq!(s("odt2"), "1979-05-27 00:32:00.999999-07:00");
        assert_eq!(s("ldt"), "1979-05-27T07:32:00");
        assert_eq!(s("ld"), "1979-05-27");
        assert_eq!(s("lt"), "07:32:00.5");
        let arr = get(&node, &["arr"]).as_seq().unwrap();
        assert_eq!(arr[0].as_str(), Some("1979-05-27"));
        assert_eq!(arr[1].as_str(), Some("07:32:00"));
    }

    #[test]
    fn nested_tables_and_arrays_of_tables() {
        let text = "[a.b.c]\nx = 1\n\n[[products]]\nname = \"Hammer\"\n\n[[products]]\n\n\
                    [[products]]\nname = \"Nail\"\n[products.dims]\nw = 2\n\nempty = {}\n";
        let node = parse(text, None).unwrap();
        assert_eq!(get(&node, &["a", "b", "c", "x"]), &int(1));
        let products = get(&node, &["products"]).as_seq().unwrap();
        assert_eq!(products.len(), 3);
        assert_eq!(get(&products[0], &["name"]).as_str(), Some("Hammer"));
        assert!(products[1].as_map().unwrap().is_empty());
        assert_eq!(get(&products[2], &["dims", "w"]), &int(2));
        assert!(get(&products[2], &["dims", "empty"]).as_map().unwrap().is_empty());
    }

    #[test]
    fn values_and_keys_have_spans() {
        let loc = Arc::new(Location::new("cfg/app.toml"));
        let text = "title = \"x\"\n[server]\nport = 8080\nhosts = [\"a\", \"bé\"]\n";
        let node = parse(text, Some(loc.clone())).unwrap();
        let server = get(&node, &["server"]).as_map().unwrap();
        let (key, port) = server.iter().next().unwrap();
        let key_span = key.span.as_ref().unwrap();
        assert_eq!((key_span.start.line, key_span.start.column), (3, 1));
        let span = port.span.as_ref().unwrap();
        assert_eq!(span.location, Some(loc));
        assert_eq!((span.start.line, span.start.column, span.end.column), (3, 8, 12));
        assert_eq!(&text[span.start.offset..span.end.offset], "8080");
        let hosts = server.get_str("hosts").unwrap().as_seq().unwrap();
        let span = hosts[1].span.as_ref().unwrap();
        assert_eq!((span.start.line, span.start.column), (4, 15));
        assert_eq!(&text[span.start.offset..span.end.offset], "\"bé\"");
    }

    fn syntax(text: &str) -> (String, u32, u32, String) {
        match parse(text, None).unwrap_err() {
            Error::Syntax { message, span, snippet } => {
                let span = span.expect("span");
                (message, span.start.line, span.start.column, snippet.expect("snippet"))
            }
            other => panic!("not a syntax error: {other:?}"),
        }
    }

    #[test]
    fn error_spans() {
        let (msg, line, col, snippet) = syntax("key = invalid[");
        assert!(msg.starts_with("invalid TOML: "), "{msg}");
        assert_eq!((line, col), (1, 14));
        assert_eq!(snippet, "1 | key = invalid[\n  |              ^\n");

        let (msg, line, col, _) = syntax("a = 1\n[t]\nb = 2\nb = 3\n");
        assert_eq!(msg, "invalid TOML: duplicate key");
        assert_eq!((line, col), (4, 1));

        let (_, line, col, _) = syntax("a = 1\n[t]\nx = \"ä\" y\n");
        assert_eq!((line, col), (3, 9));

        let (msg, line, col, _) = syntax("big = 9223372036854775808\n");
        assert_eq!(msg, "invalid TOML: integer out of range (TOML integers are 64-bit)");
        assert_eq!((line, col), (1, 7));

        // a table defined twice: at the second header's name
        let (msg, line, col, _) = syntax("[a]\nx = 1\n[a]\n");
        assert_eq!(msg, "invalid TOML: duplicate key");
        assert_eq!((line, col), (3, 2));
    }

    #[test]
    fn dump_document() {
        let node = map(vec![
            ("key", Node::str("value")),
            ("n", int(-3)),
            ("f", Node::new(Value::Float(2.5))),
            ("list", Node::new(Value::Seq(vec![Node::str("a"), Node::str("b")]))),
            ("empty", Node::new(Value::Seq(vec![]))),
            (
                "products",
                Node::new(Value::Seq(vec![
                    map(vec![("name", Node::str("Hammer"))]),
                    map(vec![("name", Node::str("Nail"))]),
                ])),
            ),
            ("nested", map(vec![("inner", Node::str("é")), ("deeper", map(vec![]))])),
        ]);
        let out = dump(&node, &DumpOptions::default()).unwrap();
        assert_eq!(
            out,
            "key = \"value\"\nn = -3\nf = 2.5\nlist = [\n    \"a\",\n    \"b\",\n]\nempty = []\n\n\
             [[products]]\nname = \"Hammer\"\n\n[[products]]\nname = \"Nail\"\n\n\
             [nested]\ninner = \"é\"\n\n[nested.deeper]\n"
        );
        assert_eq!(parse(&out, None).unwrap(), node);
    }

    #[test]
    fn dump_empty_and_special_floats() {
        assert_eq!(dump(&map(vec![]), &DumpOptions::default()).unwrap(), "");
        let node = map(vec![
            ("a", Node::new(Value::Float(f64::INFINITY))),
            ("b", Node::new(Value::Float(f64::NEG_INFINITY))),
            ("c", Node::new(Value::Float(f64::NAN))),
            ("d", Node::new(Value::Float(1e300))),
        ]);
        let out = dump(&node, &DumpOptions::default()).unwrap();
        // the toml crate writes floats positionally (`1e300` gets 300 zeros)
        assert!(out.starts_with("a = inf\nb = -inf\nc = nan\nd = 1000"), "{out}");
        let back = parse(&out, None).unwrap();
        assert!(matches!(get(&back, &["c"]).value, Value::Float(f) if f.is_nan()));
        assert_eq!(get(&back, &["d"]).value, Value::Float(1e300));
    }

    #[test]
    fn dump_sorts_and_stringifies_keys() {
        let mut inner = Mapping::new();
        inner.insert(int(2), Node::str("two"));
        inner.insert(Node::new(Value::Bool(true)), Node::str("yes"));
        let node = map(vec![("z", int(1)), ("a", Node::new(Value::Map(inner)))]);
        let sorted = DumpOptions { sort_keys: true, ..DumpOptions::default() };
        assert_eq!(dump(&node, &sorted).unwrap(), "z = 1\n\n[a]\n2 = \"two\"\ntrue = \"yes\"\n");
        let out = dump(&node, &sorted).unwrap();
        let back = parse(&out, None).unwrap();
        assert_eq!(get(&back, &["a", "2"]).as_str(), Some("two"));
    }

    #[test]
    fn dump_rejects_null_and_non_mapping_roots() {
        let err = dump(&Node::new(Value::Seq(vec![])), &DumpOptions::default()).unwrap_err();
        assert!(matches!(&err, Error::Dump(m) if m.contains("not a sequence")), "{err}");
        let err = dump(&int(1), &DumpOptions::default()).unwrap_err();
        assert!(matches!(err, Error::Dump(_)));
        let node =
            map(vec![("a", map(vec![("b", Node::new(Value::Seq(vec![int(1), Node::null()])))]))]);
        let err = dump(&node, &DumpOptions::default()).unwrap_err();
        assert_eq!(err.to_string(), "cannot dump: TOML has no null value at a.b[1]");
    }

    #[test]
    fn round_trip_with_strings_that_need_quoting() {
        let node = map(vec![
            ("quote\"key", Node::str("a\"b'c\\d\n\te")),
            ("", Node::str("")),
            ("dotted.key", Node::str("x")),
            ("ünï", Node::str("😀")),
            (
                "mixed",
                Node::new(Value::Seq(vec![int(1), Node::str("s"), map(vec![("k", int(2))])])),
            ),
        ]);
        let out = dump(&node, &DumpOptions::default()).unwrap();
        assert_eq!(parse(&out, None).unwrap(), node, "{out}");
    }
}
