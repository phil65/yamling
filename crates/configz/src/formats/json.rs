//! JSON parser (serde_json) and dumper (our own writer, output like Python's
//! `json.dumps`).
//!
//! Parsing keeps key order; a duplicate key keeps its first position and
//! takes the last value (like Python's `json.loads`). serde_json gives no
//! position per value, so only the root node carries a span. Integers beyond
//! the `i64` range become floats.

use std::sync::Arc;

use crate::error::{Error, Result};
use crate::formats::DumpOptions;
use crate::formats::common::{LineIndex, python_float_repr};
use crate::location::Location;
use crate::node::{Node, Value};
use crate::serde_impl::key_string;

pub fn parse(text: &str, location: Option<Arc<Location>>) -> Result<Node> {
    let index = LineIndex::new(text);
    match serde_json::from_str::<serde_json::Value>(text) {
        Ok(value) => {
            let start = text.len() - text.trim_start().len();
            let end = text.trim_end().len().max(start);
            Ok(Node::from(value).with_span(Some(index.span(start..end, &location))))
        }
        Err(err) => Err(syntax_error(text, &index, &err, location)),
    }
}

fn syntax_error(
    text: &str,
    index: &LineIndex<'_>,
    err: &serde_json::Error,
    location: Option<Arc<Location>>,
) -> Error {
    // serde_json appends " at line L column C" to its message; the position
    // goes into the span instead.
    let full = err.to_string();
    let message = match full.rfind(" at line ") {
        Some(ix) if err.line() > 0 => &full[..ix],
        _ => full.as_str(),
    };
    let span = (err.line() > 0).then(|| {
        // `column` is the 1-based byte column of the offending character.
        // 0 means the offending character was the newline ending the line
        // before (or the input ended right after one).
        let line_start = index.line_start(err.line());
        let line_end = text[line_start..].find('\n').map_or(text.len(), |ix| line_start + ix);
        let start = match err.column() {
            0 if line_start > 0 && !err.is_eof() => line_start - 1,
            0 => line_start,
            column => index.mark(line_start + column - 1).offset.min(line_end),
        };
        let end = start + text[start..].chars().next().map_or(0, char::len_utf8);
        index.span(start..end, &location)
    });
    Error::syntax(format!("invalid JSON: {message}"), span, Some(text))
}

/// Write `node` as JSON, like Python's `json.dumps`:
/// - `indent: None`: one line with `", "` and `": "` separators; `Some(n)`:
///   one item per line, indented by `n` spaces per level (`Some(0)`: no
///   indentation, but still one item per line).
/// - `sort_keys`: keys sorted (by their string form), recursively.
/// - `allow_unicode: false`: non-ASCII characters as `\uXXXX` escapes
///   (surrogate pairs above U+FFFF).
/// - Non-string keys are written as strings ([`key_string`]; floats as
///   Python writes them).
/// - NaN and infinities as `NaN`, `Infinity`, `-Infinity` (not valid JSON,
///   but what Python writes).
/// - Tags are dropped. No trailing newline.
pub fn dump(node: &Node, options: &DumpOptions) -> Result<String> {
    let mut out = String::new();
    Writer { out: &mut out, options }.value(node, 0);
    Ok(out)
}

struct Writer<'a> {
    out: &'a mut String,
    options: &'a DumpOptions,
}

impl Writer<'_> {
    fn value(&mut self, node: &Node, depth: usize) {
        match &node.value {
            Value::Null => self.out.push_str("null"),
            Value::Bool(b) => self.out.push_str(if *b { "true" } else { "false" }),
            Value::Int(i) => self.out.push_str(&i.to_string()),
            Value::Float(f) => self.out.push_str(&json_float(*f)),
            Value::Str(s) => self.string(s),
            Value::Seq(items) => {
                if items.is_empty() {
                    self.out.push_str("[]");
                    return;
                }
                self.out.push('[');
                for (ix, item) in items.iter().enumerate() {
                    self.separator(ix, depth + 1);
                    self.value(item, depth + 1);
                }
                self.close(depth);
                self.out.push(']');
            }
            Value::Map(map) => {
                if map.is_empty() {
                    self.out.push_str("{}");
                    return;
                }
                let mut entries: Vec<(String, &Node)> =
                    map.iter().map(|(k, v)| (json_key(k), v)).collect();
                if self.options.sort_keys {
                    entries.sort_by(|a, b| a.0.cmp(&b.0));
                }
                self.out.push('{');
                for (ix, (key, value)) in entries.iter().enumerate() {
                    self.separator(ix, depth + 1);
                    self.string(key);
                    self.out.push_str(": ");
                    self.value(value, depth + 1);
                }
                self.close(depth);
                self.out.push('}');
            }
        }
    }

    /// Before item `ix` of a collection whose items sit at `depth`.
    fn separator(&mut self, ix: usize, depth: usize) {
        match self.options.indent {
            None => {
                if ix > 0 {
                    self.out.push_str(", ");
                }
            }
            Some(indent) => {
                if ix > 0 {
                    self.out.push(',');
                }
                self.newline(indent * depth);
            }
        }
    }

    /// Before the closing bracket of a collection at `depth`.
    fn close(&mut self, depth: usize) {
        if let Some(indent) = self.options.indent {
            self.newline(indent * depth);
        }
    }

    fn newline(&mut self, spaces: usize) {
        self.out.push('\n');
        self.out.extend(std::iter::repeat_n(' ', spaces));
    }

    fn string(&mut self, s: &str) {
        self.out.push('"');
        for c in s.chars() {
            match c {
                '"' => self.out.push_str("\\\""),
                '\\' => self.out.push_str("\\\\"),
                '\n' => self.out.push_str("\\n"),
                '\r' => self.out.push_str("\\r"),
                '\t' => self.out.push_str("\\t"),
                '\u{08}' => self.out.push_str("\\b"),
                '\u{0c}' => self.out.push_str("\\f"),
                c if (c as u32) < 0x20 => self.unicode_escape(c as u16),
                c if !self.options.allow_unicode && !(' '..='~').contains(&c) => {
                    let mut units = [0u16; 2];
                    for unit in c.encode_utf16(&mut units) {
                        self.unicode_escape(*unit);
                    }
                }
                c => self.out.push(c),
            }
        }
        self.out.push('"');
    }

    fn unicode_escape(&mut self, unit: u16) {
        self.out.push_str(&format!("\\u{unit:04x}"));
    }
}

fn json_float(f: f64) -> String {
    if f.is_nan() {
        "NaN".into()
    } else if f.is_infinite() {
        if f > 0.0 { "Infinity" } else { "-Infinity" }.into()
    } else {
        python_float_repr(f)
    }
}

/// A mapping key as JSON writes it: like [`key_string`], but floats as
/// Python writes them (`1.0`, `Infinity`).
fn json_key(key: &Node) -> String {
    match key.value {
        Value::Float(f) => json_float(f),
        _ => key_string(key),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::node::Mapping;

    fn map(entries: Vec<(&str, Node)>) -> Node {
        Node::new(Value::Map(entries.into_iter().map(|(k, v)| (Node::str(k), v)).collect()))
    }

    fn int(i: i64) -> Node {
        Node::new(Value::Int(i))
    }

    fn opts(indent: Option<usize>, sort_keys: bool, allow_unicode: bool) -> DumpOptions {
        DumpOptions { indent, sort_keys, flow_style: false, allow_unicode }
    }

    #[test]
    fn parses_nested_data_in_order() {
        let text = r#"{"b": 1, "a": [true, null, 1.5, "x", {}, []], "c": {"d": -7}}"#;
        let node = parse(text, None).unwrap();
        let m = node.as_map().unwrap();
        let keys: Vec<_> = m.keys().map(|k| k.as_str().unwrap()).collect();
        assert_eq!(keys, ["b", "a", "c"]);
        let a = m.get_str("a").unwrap().as_seq().unwrap();
        assert_eq!(a[0].value, Value::Bool(true));
        assert!(a[1].is_null());
        assert_eq!(a[2].value, Value::Float(1.5));
        assert_eq!(a[3].as_str(), Some("x"));
        assert!(a[4].as_map().unwrap().is_empty());
        assert!(a[5].as_seq().unwrap().is_empty());
        assert_eq!(m.get_str("c").unwrap().as_map().unwrap().get_str("d"), Some(&int(-7)));
    }

    #[test]
    fn root_span_covers_the_value() {
        let loc = Arc::new(Location::new("a.json"));
        let node = parse("\n  [1, 2]  \n", Some(loc.clone())).unwrap();
        let span = node.span.unwrap();
        assert_eq!(span.location, Some(loc));
        assert_eq!((span.start.line, span.start.column, span.start.offset), (2, 3, 3));
        assert_eq!((span.end.line, span.end.column, span.end.offset), (2, 9, 9));
    }

    #[test]
    fn duplicate_keys_last_value_first_position() {
        let node = parse(r#"{"a": 1, "b": 2, "a": 3}"#, None).unwrap();
        let m = node.as_map().unwrap();
        let entries: Vec<_> = m.iter().map(|(k, v)| (k.as_str().unwrap(), v.clone())).collect();
        assert_eq!(entries, [("a", int(3)), ("b", int(2))]);
    }

    #[test]
    fn unicode_and_escapes() {
        let node = parse(r#"{"ké": "😀 こんにちは \n\t\"\\ é 😀"}"#, None).unwrap();
        let m = node.as_map().unwrap();
        assert_eq!(m.get_str("ké").unwrap().as_str(), Some("😀 こんにちは \n\t\"\\ é 😀"));
    }

    #[test]
    fn big_and_special_numbers() {
        // 1e400 does not fit an f64: serde_json reports it.
        let err = parse("[1e400]", None).unwrap_err();
        assert!(err.to_string().contains("number out of range"), "{err}");
        let node = parse(
            "[9223372036854775807, -9223372036854775808, 9223372036854775808, 1E2, -0.0]",
            None,
        )
        .unwrap();
        let items = node.as_seq().unwrap();
        assert_eq!(items[0], int(i64::MAX));
        assert_eq!(items[1], int(i64::MIN));
        // beyond i64: a float (precision may be lost)
        assert_eq!(items[2].value, Value::Float(9223372036854775808.0));
        assert_eq!(items[3].value, Value::Float(100.0));
        assert_eq!(items[4].value, Value::Float(-0.0));
        // Python accepts these, serde_json does not.
        assert!(parse("[NaN]", None).is_err());
    }

    #[test]
    fn scalar_roots() {
        assert_eq!(parse("42", None).unwrap(), int(42));
        assert_eq!(parse(" \"x\" ", None).unwrap(), Node::str("x"));
        assert!(parse("null", None).unwrap().is_null());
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
        let (msg, line, col, snippet) = syntax("{invalid json");
        assert_eq!(msg, "invalid JSON: key must be a string");
        assert_eq!((line, col), (1, 2));
        assert_eq!(snippet, "1 | {invalid json\n  |  ^\n");

        // the bad character is the newline after `tru`
        let (msg, line, col, _) = syntax("{\n  \"a\": 1,\n  \"b\": tru\n}");
        assert_eq!(msg, "invalid JSON: expected ident");
        assert_eq!((line, col), (3, 11));
        let (msg, line, col, _) = syntax("{\n  \"a\": 1,\n  \"b\": trux\n}");
        assert_eq!(msg, "invalid JSON: expected ident");
        assert_eq!((line, col), (3, 11));

        // trailing comma: points at the closing brace
        let (msg, line, col, _) = syntax("{\"a\": 1,\n}");
        assert_eq!(msg, "invalid JSON: trailing comma");
        assert_eq!((line, col), (2, 1));

        // columns count characters, not bytes
        let (_, line, col, _) = syntax("{\"ä\": x}");
        assert_eq!((line, col), (1, 7));

        // EOF: at the end of the last line
        let (msg, line, _, _) = syntax("{\"a\": [1,\n");
        assert!(msg.contains("EOF"), "{msg}");
        assert_eq!(line, 2);

        let (msg, line, col, _) = syntax("");
        assert!(msg.contains("EOF"), "{msg}");
        assert_eq!((line, col), (1, 1));

        let (msg, _, _, _) = syntax("[1] [2]");
        assert_eq!(msg, "invalid JSON: trailing characters");
    }

    #[test]
    fn error_carries_location() {
        let loc = Arc::new(Location::new("conf/a.json"));
        let err = parse("[1,,]", Some(loc)).unwrap_err();
        assert_eq!(err.to_string(), "invalid JSON: expected value (at conf/a.json:1:4)");
    }

    #[test]
    fn dump_compact_like_python() {
        let node = map(vec![
            ("key", Node::str("value")),
            (
                "list",
                Node::new(Value::Seq(vec![int(1), Node::new(Value::Float(2.0)), Node::null()])),
            ),
            ("nested", map(vec![("t", Node::new(Value::Bool(true)))])),
            ("empty", map(vec![])),
            ("empty_list", Node::new(Value::Seq(vec![]))),
        ]);
        assert_eq!(
            dump(&node, &DumpOptions::default()).unwrap(),
            r#"{"key": "value", "list": [1, 2.0, null], "nested": {"t": true}, "empty": {}, "empty_list": []}"#
        );
    }

    #[test]
    fn dump_indented_like_python() {
        let node = map(vec![
            ("a", Node::new(Value::Seq(vec![int(1), map(vec![("b", int(2))])]))),
            ("c", map(vec![])),
        ]);
        assert_eq!(
            dump(&node, &opts(Some(2), false, true)).unwrap(),
            "{\n  \"a\": [\n    1,\n    {\n      \"b\": 2\n    }\n  ],\n  \"c\": {}\n}"
        );
        assert_eq!(
            dump(&node, &opts(Some(0), false, true)).unwrap(),
            "{\n\"a\": [\n1,\n{\n\"b\": 2\n}\n],\n\"c\": {}\n}"
        );
    }

    #[test]
    fn dump_sort_keys_recursively() {
        let node = map(vec![("b", map(vec![("z", int(1)), ("y", int(2))])), ("a", int(0))]);
        assert_eq!(
            dump(&node, &opts(None, true, true)).unwrap(),
            r#"{"a": 0, "b": {"y": 2, "z": 1}}"#
        );
    }

    #[test]
    fn dump_unicode_and_escapes() {
        let node = Node::str("é😀\u{7f}\u{1}\n\"\\/こ");
        assert_eq!(
            dump(&node, &opts(None, false, true)).unwrap(),
            "\"é😀\u{7f}\\u0001\\n\\\"\\\\/こ\""
        );
        assert_eq!(
            dump(&node, &opts(None, false, false)).unwrap(),
            r#""\u00e9\ud83d\ude00\u007f\u0001\n\"\\/\u3053""#
        );
    }

    #[test]
    fn dump_special_floats_and_keys() {
        let floats = [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 1e16, 1.5e-7, 0.1, -0.0];
        let node =
            Node::new(Value::Seq(floats.iter().map(|f| Node::new(Value::Float(*f))).collect()));
        assert_eq!(
            dump(&node, &DumpOptions::default()).unwrap(),
            "[NaN, Infinity, -Infinity, 1e+16, 1.5e-07, 0.1, -0.0]"
        );
        let keys: Mapping = [
            (int(1), Node::str("int")),
            (Node::new(Value::Float(2.0)), Node::str("float")),
            (Node::new(Value::Bool(false)), Node::str("bool")),
            (Node::null(), Node::str("null")),
            (Node::new(Value::Seq(vec![int(1), int(2)])), Node::str("seq")),
        ]
        .into_iter()
        .collect();
        assert_eq!(
            dump(&Node::new(Value::Map(keys)), &DumpOptions::default()).unwrap(),
            r#"{"1": "int", "2.0": "float", "false": "bool", "null": "null", "[1,2]": "seq"}"#
        );
    }

    #[test]
    fn dump_drops_tags_and_round_trips() {
        let text = r#"{"a": [1, -2.5, "xé😀", null, true, {"b": {}}], "c": [], "d": 1e+300}"#;
        let node = parse(text, None).unwrap();
        let tagged = Node::str("v").with_tag("!custom");
        assert_eq!(dump(&tagged, &DumpOptions::default()).unwrap(), "\"v\"");
        for indent in [None, Some(0), Some(4)] {
            for allow_unicode in [true, false] {
                let out = dump(&node, &opts(indent, false, allow_unicode)).unwrap();
                assert_eq!(parse(&out, None).unwrap(), node, "{out}");
            }
        }
    }
}
