//! INI parser and dumper, following Python's `configparser.ConfigParser`
//! with its default settings (what configz 3 used):
//!
//! - The result is a mapping of sections to mappings of strings. Values are
//!   never typed.
//! - `key = value` or `key: value`; keys are lowercased, keys and values
//!   stripped. Lines starting with `#` or `;` are comments (no inline
//!   comments).
//! - A line indented deeper than its key line continues the value (joined
//!   with `\n`); empty lines inside a value are kept, trailing ones dropped.
//! - `[DEFAULT]` is not a section of its own: its keys are inherited by
//!   every section (first, in their own order, unless the section overrides
//!   them).
//! - Errors: text before the first section header, a line that is neither
//!   a header nor `key = value`, a section defined twice and a key given
//!   twice in a section (configparser's `strict` mode).
//! - No `%(name)s` interpolation: values are returned as written.
//!
//! Every key and value carries its span.

use std::sync::Arc;

use crate::error::{Error, Result};
use crate::formats::DumpOptions;
use crate::formats::common::{LineIndex, python_float_repr};
use crate::location::Location;
use crate::node::{Mapping, Node, Span, Value};
use crate::serde_impl::key_string;

const DEFAULT_SECTION: &str = "DEFAULT";

pub fn parse(text: &str, location: Option<Arc<Location>>) -> Result<Node> {
    Parser {
        text,
        index: LineIndex::new(text),
        location,
        defaults: Vec::new(),
        sections: Vec::new(),
        current: None,
        current_opt: None,
        indent_level: 0,
    }
    .parse()
}

struct Parser<'a> {
    text: &'a str,
    index: LineIndex<'a>,
    location: Option<Arc<Location>>,
    defaults: Vec<Opt>,
    sections: Vec<Section>,
    /// Where new options go; `None` before the first header.
    current: Option<Target>,
    /// The option that continuation lines extend.
    current_opt: Option<usize>,
    /// Indentation (in characters) of the last header or option line.
    indent_level: usize,
}

#[derive(Clone, Copy)]
enum Target {
    Defaults,
    Section(usize),
}

struct Section {
    name: String,
    /// The name inside the brackets.
    name_span: Span,
    /// The header line from `[` to `]`.
    header_span: Span,
    options: Vec<Opt>,
}

struct Opt {
    key: String,
    key_span: Span,
    lines: Vec<String>,
    /// Byte range of the value: first value character to the end of the
    /// last non-empty continuation line.
    value_start: usize,
    value_end: usize,
}

/// One line without its line break, with its byte offset and trimmed form.
struct Line<'a> {
    start: usize,
    content: &'a str,
    /// Offset of `clean` inside `content`.
    clean_at: usize,
    clean: &'a str,
}

impl Parser<'_> {
    fn parse(mut self) -> Result<Node> {
        let mut start = 0;
        for raw in self.text.split_inclusive('\n') {
            let content = raw.strip_suffix('\n').unwrap_or(raw);
            let clean = content.trim();
            let clean_at = content.len() - content.trim_start().len();
            self.line(&Line { start, content, clean_at, clean })?;
            start += raw.len();
        }
        Ok(self.finish())
    }

    fn line(&mut self, line: &Line<'_>) -> Result<()> {
        let is_comment = line.clean.starts_with('#') || line.clean.starts_with(';');
        if line.clean.is_empty() || is_comment {
            // An empty line belongs to the value being read (dropped again
            // if nothing follows); comment lines are skipped.
            if !is_comment && let Some(opt) = self.current_opt_mut() {
                opt.lines.push(String::new());
            }
            return Ok(());
        }
        let indent = line.content.chars().take_while(|c| c.is_whitespace()).count();
        if indent > self.indent_level
            && let Some(opt) = self.current_opt_mut()
        {
            opt.lines.push(line.clean.to_owned());
            opt.value_end = line.start + line.clean_at + line.clean.len();
            return Ok(());
        }
        self.indent_level = indent;
        let at = line.start + line.clean_at;
        if let Some(name) = section_header(line.clean) {
            return self.header(name, at, at + line.clean.len());
        }
        if self.current.is_none() {
            return Err(self.error(
                "file contains no section headers (a `[section]` must come first)",
                at,
                at + line.clean.len(),
            ));
        }
        self.option(line.clean, at)
    }

    fn header(&mut self, name: &str, start: usize, end: usize) -> Result<()> {
        self.current_opt = None;
        if name == DEFAULT_SECTION {
            self.current = Some(Target::Defaults);
            return Ok(());
        }
        let name_span = self.span(start + 1, start + 1 + name.len());
        if self.sections.iter().any(|s| s.name == name) {
            return Err(Error::syntax(
                format!("invalid INI: section {name:?} already exists"),
                Some(name_span),
                Some(self.text),
            ));
        }
        self.sections.push(Section {
            name: name.to_owned(),
            name_span,
            header_span: self.span(start, end),
            options: Vec::new(),
        });
        self.current = Some(Target::Section(self.sections.len() - 1));
        Ok(())
    }

    /// `clean` is a stripped `key = value` / `key: value` line at `at`.
    fn option(&mut self, clean: &str, at: usize) -> Result<()> {
        let Some(delim) = clean.find(['=', ':']) else {
            return Err(self.error(
                "expected `key = value`, `key: value` or a `[section]` header",
                at,
                at + clean.len(),
            ));
        };
        let raw_key = clean[..delim].trim_end();
        if raw_key.is_empty() {
            return Err(self.error("empty key", at, at + clean.len()));
        }
        let key = raw_key.to_lowercase();
        let after = &clean[delim + 1..];
        let value = after.trim();
        let value_start = at + delim + 1 + (after.len() - after.trim_start().len());
        let opt = Opt {
            key_span: self.span(at, at + raw_key.len()),
            lines: vec![value.to_owned()],
            value_start,
            value_end: value_start + value.len(),
            key,
        };
        let (section_name, options) = match self.current.expect("checked by the caller") {
            Target::Defaults => (DEFAULT_SECTION, &mut self.defaults),
            Target::Section(ix) => {
                let section = &mut self.sections[ix];
                (section.name.as_str(), &mut section.options)
            }
        };
        if options.iter().any(|o| o.key == opt.key) {
            let message = format!(
                "invalid INI: key {:?} in section {section_name:?} already exists",
                opt.key
            );
            return Err(Error::syntax(message, Some(opt.key_span), Some(self.text)));
        }
        options.push(opt);
        self.current_opt = Some(options.len() - 1);
        Ok(())
    }

    fn current_opt_mut(&mut self) -> Option<&mut Opt> {
        let ix = self.current_opt?;
        match self.current? {
            Target::Defaults => self.defaults.get_mut(ix),
            Target::Section(s) => self.sections[s].options.get_mut(ix),
        }
    }

    fn finish(self) -> Node {
        let defaults: Vec<(Node, Node)> = self.defaults.iter().map(|o| self.entry(o)).collect();
        let mut root = Mapping::new();
        for section in &self.sections {
            let mut map: Mapping = defaults.iter().cloned().collect();
            for opt in &section.options {
                let (key, value) = self.entry(opt);
                map.insert(key, value);
            }
            root.insert(
                Node::str(&section.name).with_span(Some(section.name_span.clone())),
                Node::new(Value::Map(map)).with_span(Some(section.header_span.clone())),
            );
        }
        Node::new(Value::Map(root)).with_span(Some(self.span(0, self.text.len())))
    }

    fn entry(&self, opt: &Opt) -> (Node, Node) {
        let value = opt.lines.join("\n").trim_end().to_owned();
        let span = self.span(opt.value_start, opt.value_end);
        (
            Node::str(&opt.key).with_span(Some(opt.key_span.clone())),
            Node::str(value).with_span(Some(span)),
        )
    }

    fn span(&self, start: usize, end: usize) -> Span {
        self.index.span(start..end, &self.location)
    }

    fn error(&self, message: &str, start: usize, end: usize) -> Error {
        Error::syntax(
            format!("invalid INI: {message}"),
            Some(self.span(start, end)),
            Some(self.text),
        )
    }
}

/// configparser's `\[(?P<header>.+)\]` matched at the start of a stripped
/// line: the name runs to the last `]` (anything after it is ignored).
fn section_header(clean: &str) -> Option<&str> {
    let rest = clean.strip_prefix('[')?;
    let end = rest.rfind(']')?;
    (end > 0).then(|| &rest[..end])
}

/// Write a mapping of sections (each a mapping of scalars) as INI, the way
/// `configparser` writes it: `[section]`, `key = value` lines, a blank line
/// after each section, multi-line values continued with a tab.
///
/// - Scalars become strings: booleans `true`/`false`, null an empty value,
///   floats as Python writes them.
/// - A root that is not a mapping, a section that is not a mapping, or a
///   nested sequence/mapping is an [`Error::Dump`]; so are section names and
///   keys that would not read back (empty, a line break, `=`/`:` in a key,
///   keys that only differ in case, ...).
/// - `sort_keys` sorts sections and keys; other options are ignored. Tags
///   are dropped.
pub fn dump(node: &Node, options: &DumpOptions) -> Result<String> {
    let Value::Map(root) = &node.value else {
        return Err(Error::Dump(format!(
            "INI needs a mapping of sections (mappings), not a {}",
            node.kind()
        )));
    };
    let mut sections: Vec<(String, &Node)> = root.iter().map(|(k, v)| (key_string(k), v)).collect();
    if options.sort_keys {
        sections.sort_by(|a, b| a.0.cmp(&b.0));
    }
    let mut out = String::new();
    for (name, body) in sections {
        let Value::Map(body) = &body.value else {
            return Err(Error::Dump(format!(
                "INI needs a mapping of sections (mappings), but section {name:?} is a {}",
                body.kind()
            )));
        };
        if name.is_empty() || name.contains(['\n', '\r']) {
            return Err(Error::Dump(format!("INI section name {name:?} cannot be written")));
        }
        let mut entries = body
            .iter()
            .map(|(k, v)| Ok((key_string(k), ini_value(v, &name)?)))
            .collect::<Result<Vec<_>>>()?;
        if options.sort_keys {
            entries.sort_by(|a, b| a.0.cmp(&b.0));
        }
        let mut seen: Vec<String> = Vec::with_capacity(entries.len());
        out.push_str(&format!("[{name}]\n"));
        for (key, value) in entries {
            check_key(&key, &name)?;
            let folded = key.to_lowercase();
            if seen.contains(&folded) {
                return Err(Error::Dump(format!(
                    "INI keys are case-insensitive: {key:?} in section {name:?} is a duplicate"
                )));
            }
            seen.push(folded);
            let value = value.replace("\r\n", "\n").replace('\r', "\n").replace('\n', "\n\t");
            out.push_str(&format!("{key} = {value}\n"));
        }
        out.push('\n');
    }
    Ok(out)
}

fn ini_value(node: &Node, section: &str) -> Result<String> {
    Ok(match &node.value {
        Value::Null => String::new(),
        Value::Bool(b) => b.to_string(),
        Value::Int(i) => i.to_string(),
        Value::Float(f) => python_float_repr(*f),
        Value::Str(s) => s.clone(),
        Value::Seq(_) | Value::Map(_) => {
            return Err(Error::Dump(format!(
                "INI values must be scalars, found a {} in section {section:?}",
                node.kind()
            )));
        }
    })
}

/// A key must read back as itself (up to case).
fn check_key(key: &str, section: &str) -> Result<()> {
    let problem = if key.is_empty() {
        Some("is empty")
    } else if key.trim() != key {
        Some("has leading or trailing whitespace")
    } else if key.contains(['\n', '\r']) {
        Some("contains a line break")
    } else if key.contains(['=', ':']) {
        Some("contains a delimiter (`=` or `:`)")
    } else if key.starts_with(['#', ';']) {
        Some("starts with a comment character")
    } else if section_header(key).is_some() {
        Some("looks like a section header")
    } else {
        None
    };
    match problem {
        Some(problem) => Err(Error::Dump(format!(
            "INI key {key:?} in section {section:?} cannot be written: it {problem}"
        ))),
        None => Ok(()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn map(entries: Vec<(&str, Node)>) -> Node {
        Node::new(Value::Map(entries.into_iter().map(|(k, v)| (Node::str(k), v)).collect()))
    }

    fn strs(entries: &[(&str, &str)]) -> Node {
        map(entries.iter().map(|(k, v)| (*k, Node::str(*v))).collect())
    }

    fn get<'a>(node: &'a Node, path: &[&str]) -> &'a Node {
        path.iter().fold(node, |n, key| n.as_map().unwrap().get_str(key).unwrap())
    }

    #[test]
    fn parses_like_configz3() {
        let text = "\n[section1]\nkey = value\nkey2 = value2\n\n[section2]\nother = data\n";
        let node = parse(text, None).unwrap();
        let expected = map(vec![
            ("section1", strs(&[("key", "value"), ("key2", "value2")])),
            ("section2", strs(&[("other", "data")])),
        ]);
        assert_eq!(node, expected);
    }

    #[test]
    fn values_stay_strings_and_keys_are_lowercased() {
        let text = "[Server]\nPort = 8080\nDEBUG: true\nRatio=0.5\nname with spaces = x = y\n\
                    empty =\nunicode = こんにちは 😀\n";
        let node = parse(text, None).unwrap();
        let expected = map(vec![(
            "Server",
            strs(&[
                ("port", "8080"),
                ("debug", "true"),
                ("ratio", "0.5"),
                ("name with spaces", "x = y"),
                ("empty", ""),
                ("unicode", "こんにちは 😀"),
            ]),
        )]);
        assert_eq!(node, expected);
    }

    #[test]
    fn comments_and_inline_text() {
        let text = "# leading comment\n; another\n[s]  \n  # indented comment\n\
                    a = 1 ; not a comment\nb = #2\n";
        let node = parse(text, None).unwrap();
        assert_eq!(node, map(vec![("s", strs(&[("a", "1 ; not a comment"), ("b", "#2")]))]));
    }

    #[test]
    fn multiline_values() {
        let text = "[s]\nlong = first\n  second\n\n\tthird\n# comment inside\n    fourth\n\n\n\
                    next = 1\n[t]\nx =\n  only continuation\n";
        let node = parse(text, None).unwrap();
        assert_eq!(get(&node, &["s", "long"]).as_str(), Some("first\nsecond\n\nthird\nfourth"));
        assert_eq!(get(&node, &["s", "next"]).as_str(), Some("1"));
        assert_eq!(get(&node, &["t", "x"]).as_str(), Some("\nonly continuation"));
        // indented deeper than `other`: a continuation, not a duplicate key
        let node = parse("[s]\nKey = 1\nother = 2\n  kEY = 3\n", None).unwrap();
        assert_eq!(node, map(vec![("s", strs(&[("key", "1"), ("other", "2\nkEY = 3")]))]));
    }

    #[test]
    fn default_section_is_inherited() {
        let text = "[DEFAULT]\nuser = root\nport = 22\n\n[a]\nport = 2222\nhost = a.example\n\n\
                    [b]\n\n[DEFAULT]\nextra = 1\n";
        let node = parse(text, None).unwrap();
        let expected = map(vec![
            (
                "a",
                strs(&[("user", "root"), ("port", "2222"), ("extra", "1"), ("host", "a.example")]),
            ),
            ("b", strs(&[("user", "root"), ("port", "22"), ("extra", "1")])),
        ]);
        assert_eq!(node, expected);
        // DEFAULT alone gives no sections
        assert_eq!(parse("[DEFAULT]\na = 1\n", None).unwrap(), map(vec![]));
    }

    #[test]
    fn section_names_as_written() {
        let text = "[ spaced ]\n[a]b] trailing\nx = 1\n[ünï]\n";
        let node = parse(text, None).unwrap();
        let names: Vec<_> = node.as_map().unwrap().keys().map(|k| k.as_str().unwrap()).collect();
        assert_eq!(names, [" spaced ", "a]b", "ünï"]);
    }

    #[test]
    fn empty_input() {
        for text in ["", "\n\n", "# just a comment\n"] {
            assert_eq!(parse(text, None).unwrap(), map(vec![]));
        }
    }

    #[test]
    fn spans_on_keys_and_values() {
        let loc = Arc::new(Location::new("setup.cfg"));
        let text = "[DEFAULT]\nbase = /srv\n[sec]\n  Ké = vä lue\nmulti = a\n  b\n";
        let node = parse(text, Some(loc.clone())).unwrap();
        let sec_map = node.as_map().unwrap();
        let (sec_key, sec) = sec_map.iter().next().unwrap();
        let s = sec_key.span.as_ref().unwrap();
        assert_eq!((s.start.line, s.start.column, s.end.column), (3, 2, 5));
        let entries: Vec<_> = sec.as_map().unwrap().iter().collect();
        // inherited from DEFAULT: the span points into the DEFAULT section
        let base = entries[0].1.span.as_ref().unwrap();
        assert_eq!((base.start.line, base.start.column), (2, 8));
        let (key, value) = entries[1];
        assert_eq!(key.as_str(), Some("ké"));
        let k = key.span.as_ref().unwrap();
        assert_eq!((k.start.line, k.start.column, k.end.column), (4, 3, 5));
        let v = value.span.as_ref().unwrap();
        assert_eq!(v.location, Some(loc));
        assert_eq!((v.start.line, v.start.column, v.end.column), (4, 8, 14));
        assert_eq!(&text[v.start.offset..v.end.offset], "vä lue");
        let m = entries[2].1.span.as_ref().unwrap();
        assert_eq!((m.start.line, m.start.column, m.end.line, m.end.column), (5, 9, 6, 4));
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
        let (msg, line, col, snippet) = syntax("invalid ini");
        assert!(msg.starts_with("invalid INI: file contains no section headers"), "{msg}");
        assert_eq!((line, col), (1, 1));
        assert_eq!(snippet, "1 | invalid ini\n  | ^\n");

        let (msg, line, col, _) = syntax("# comment\n  top = 1\n[s]\n");
        assert!(msg.contains("no section headers"), "{msg}");
        assert_eq!((line, col), (2, 3));

        let (msg, line, col, _) = syntax("[s]\na = 1\njust words\n");
        assert_eq!(
            msg,
            "invalid INI: expected `key = value`, `key: value` or a `[section]` header"
        );
        assert_eq!((line, col), (3, 1));

        let (msg, line, col, _) = syntax("[s]\n = 1\n");
        assert_eq!(msg, "invalid INI: empty key");
        assert_eq!((line, col), (2, 2));
    }

    #[test]
    fn duplicates_are_errors() {
        let (msg, line, col, _) = syntax("[s]\nKey = 1\nother = 2\nkEY = 3\n");
        assert_eq!(msg, "invalid INI: key \"key\" in section \"s\" already exists");
        assert_eq!((line, col), (4, 1));

        let (msg, line, col, _) = syntax("[s]\na = 1\n[t]\n[s]\nb = 2\n");
        assert_eq!(msg, "invalid INI: section \"s\" already exists");
        assert_eq!((line, col), (4, 2));

        let (msg, line, _, _) = syntax("[DEFAULT]\na = 1\n[DEFAULT]\nA = 2\n");
        assert!(msg.contains("\"a\" in section \"DEFAULT\""), "{msg}");
        assert_eq!(line, 4);
    }

    #[test]
    fn dump_like_configparser() {
        let node = map(vec![
            ("section1", strs(&[("key1", "value1")])),
            ("section2", strs(&[("key2", "value2"), ("multi", "a\nb\n\nc")])),
            ("empty", map(vec![])),
        ]);
        let out = dump(&node, &DumpOptions::default()).unwrap();
        assert_eq!(
            out,
            "[section1]\nkey1 = value1\n\n[section2]\nkey2 = value2\nmulti = a\n\tb\n\t\n\tc\n\n\
             [empty]\n\n"
        );
        assert_eq!(parse(&out, None).unwrap(), node);
    }

    #[test]
    fn dump_scalars_as_strings() {
        let node = map(vec![(
            "s",
            map(vec![
                ("i", Node::new(Value::Int(-3))),
                ("f", Node::new(Value::Float(1e16))),
                ("b", Node::new(Value::Bool(true))),
                ("n", Node::null()),
                ("u", Node::str("こんにちは")),
            ]),
        )]);
        let out = dump(&node, &DumpOptions::default()).unwrap();
        assert_eq!(out, "[s]\ni = -3\nf = 1e+16\nb = true\nn = \nu = こんにちは\n\n");
        let back = parse(&out, None).unwrap();
        assert_eq!(get(&back, &["s", "n"]).as_str(), Some(""));
    }

    #[test]
    fn dump_sorted() {
        let node = map(vec![("b", strs(&[("z", "1"), ("y", "2")])), ("a", strs(&[]))]);
        let sorted = DumpOptions { sort_keys: true, ..DumpOptions::default() };
        assert_eq!(dump(&node, &sorted).unwrap(), "[a]\n\n[b]\ny = 2\nz = 1\n\n");
    }

    #[test]
    fn dump_rejects_what_ini_cannot_hold() {
        let dump_err = |node: Node| match dump(&node, &DumpOptions::default()) {
            Err(Error::Dump(message)) => message,
            other => panic!("expected a dump error, got {other:?}"),
        };
        assert!(dump_err(Node::str("x")).contains("mapping of sections"));
        assert!(dump_err(map(vec![("not_nested", Node::str("invalid"))])).contains("not_nested"));
        let nested = map(vec![("s", map(vec![("l", Node::new(Value::Seq(vec![])))]))]);
        assert!(dump_err(nested).contains("must be scalars"));
        for key in ["", " pad", "a=b", "a:b", "line\nbreak", "#c", "[x]"] {
            let msg = dump_err(map(vec![("s", strs(&[(key, "v")]))]));
            assert!(msg.contains("cannot be written"), "{key:?}: {msg}");
        }
        assert!(
            dump_err(map(vec![("s", strs(&[("Key", "1"), ("key", "2")]))]))
                .contains("case-insensitive")
        );
        assert!(dump_err(map(vec![("", strs(&[]))])).contains("section name"));
        assert!(dump_err(map(vec![("a\nb", strs(&[]))])).contains("section name"));
    }
}
