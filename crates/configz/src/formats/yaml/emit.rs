//! Our own YAML emitter: full control over quoting and tags.

use std::cmp::Ordering;
use std::fmt::Write as _;

use super::schema::{self, CORE_PREFIX};
use crate::error::Result;
use crate::formats::DumpOptions;
use crate::node::{Mapping, Node, Value};

/// Longest key (in characters) written as an implicit `key: value` key;
/// longer ones use `? ` (YAML limits implicit keys to 1024 characters).
const MAX_SIMPLE_KEY: usize = 1000;

/// Write `node` as a YAML document (block style unless `flow_style`).
///
/// Strings are quoted whenever their plain form would read back as something
/// else under YAML 1.2 or 1.1; multi-line strings become literal blocks;
/// tags are written in short form where possible (`!!binary`, `!person`),
/// verbatim otherwise (`!<tag:example.com,2000:x>`).
pub fn dump(node: &Node, options: &DumpOptions) -> Result<String> {
    let indent = options.indent.unwrap_or(2).clamp(1, 9);
    let mut e = Emitter {
        out: String::new(),
        indent,
        seq_width: indent.max(2),
        unicode: options.allow_unicode,
        sort: options.sort_keys,
    };
    if options.flow_style {
        e.flow(node);
        e.out.push('\n');
    } else {
        e.root(node);
    }
    Ok(e.out)
}

/// Where a block node is written: right after `key:` (the key starts at the
/// column), or after a `-`, `?` or `:` indicator at the column.
#[derive(Clone, Copy)]
enum After {
    Key(usize),
    Indicator(usize),
}

struct Emitter {
    out: String,
    indent: usize,
    /// Width of `- ` / `? ` / `: ` including padding (at least 2).
    seq_width: usize,
    unicode: bool,
    sort: bool,
}

impl Emitter {
    fn spaces(&mut self, n: usize) {
        self.out.extend(std::iter::repeat_n(' ', n));
    }

    fn root(&mut self, node: &Node) {
        match &node.value {
            Value::Map(m) if !m.is_empty() => {
                if let Some(tag) = &node.tag {
                    let _ = writeln!(self.out, "--- {}", tag_text(tag));
                }
                self.block_map(m, 0, false);
            }
            Value::Seq(s) if !s.is_empty() => {
                if let Some(tag) = &node.tag {
                    let _ = writeln!(self.out, "--- {}", tag_text(tag));
                }
                self.block_seq(s, 0, false);
            }
            _ => self.scalar_line(node, self.indent, 0),
        }
    }

    fn entries<'n>(&self, m: &'n Mapping) -> Vec<(&'n Node, &'n Node)> {
        let mut entries: Vec<_> = m.iter().collect();
        if self.sort {
            entries.sort_by(|a, b| cmp_nodes(a.0, b.0));
        }
        entries
    }

    /// Entries at column `col`; with `first_inline` the cursor already sits
    /// at that column (compact form after `- `).
    fn block_map(&mut self, m: &Mapping, col: usize, first_inline: bool) {
        for (i, (k, v)) in self.entries(m).into_iter().enumerate() {
            if i > 0 || !first_inline {
                self.spaces(col);
            }
            match self.simple_key(k) {
                Some(key) => {
                    self.out.push_str(&key);
                    self.out.push(':');
                    self.block_value(v, After::Key(col));
                }
                None => {
                    self.out.push('?');
                    self.block_value(k, After::Indicator(col));
                    self.spaces(col);
                    self.out.push(':');
                    self.block_value(v, After::Indicator(col));
                }
            }
        }
    }

    fn block_seq(&mut self, items: &[Node], col: usize, first_inline: bool) {
        for (i, item) in items.iter().enumerate() {
            if i > 0 || !first_inline {
                self.spaces(col);
            }
            self.out.push('-');
            self.block_value(item, After::Indicator(col));
        }
    }

    /// Write a node after `key:` or an indicator, through the end of its last line.
    fn block_value(&mut self, node: &Node, after: After) {
        let (pad, child_col, base) = match after {
            After::Key(col) => (1, col + self.indent, col),
            After::Indicator(col) => (self.seq_width - 1, col + self.seq_width, col),
        };
        let compact = matches!(after, After::Indicator(_)) && node.tag.is_none();
        match &node.value {
            Value::Map(m) if !m.is_empty() => {
                if compact {
                    self.spaces(pad);
                    self.block_map(m, child_col, true);
                } else {
                    self.tag_then_newline(node);
                    self.block_map(m, child_col, false);
                }
            }
            Value::Seq(s) if !s.is_empty() => {
                if compact {
                    self.spaces(pad);
                    self.block_seq(s, child_col, true);
                } else {
                    self.tag_then_newline(node);
                    self.block_seq(s, child_col, false);
                }
            }
            _ => {
                self.spaces(pad);
                self.scalar_line(node, child_col, base);
            }
        }
    }

    fn tag_then_newline(&mut self, node: &Node) {
        if let Some(tag) = &node.tag {
            self.out.push(' ');
            self.out.push_str(&tag_text(tag));
        }
        self.out.push('\n');
    }

    /// A scalar or an empty collection (with its tag) through the end of the
    /// line; a literal block puts its content at `child_col`, its indentation
    /// indicator is relative to `base`.
    fn scalar_line(&mut self, node: &Node, child_col: usize, base: usize) {
        if let Some(tag) = &node.tag {
            self.out.push_str(&tag_text(tag));
            self.out.push(' ');
        }
        match &node.value {
            Value::Str(s) if self.literal_ok(s) => self.literal(s, child_col, base),
            _ => {
                let text = self.inline(node, false);
                self.out.push_str(&text);
            }
        }
        self.out.push('\n');
    }

    /// `|`, `|-` or `|+` (with an indentation indicator when the first line
    /// starts with a space), then the lines; no newline after the last one.
    fn literal(&mut self, s: &str, child_col: usize, base: usize) {
        let trailing = s.len() - s.trim_end_matches('\n').len();
        let (chomp, body) = match trailing {
            0 => ("-", s),
            1 => ("", &s[..s.len() - 1]),
            _ => ("+", &s[..s.len() - 1]),
        };
        self.out.push('|');
        let first_content = body.split('\n').find(|l| !l.is_empty()).unwrap_or("");
        if first_content.starts_with(' ') {
            let _ = write!(self.out, "{}", child_col - base);
        }
        self.out.push_str(chomp);
        for line in body.split('\n') {
            self.out.push('\n');
            if !line.is_empty() {
                self.spaces(child_col);
                self.out.push_str(line);
            }
        }
    }

    fn literal_ok(&self, s: &str) -> bool {
        s.contains('\n')
            && !s.trim().is_empty()
            && s.chars().all(|c| c == '\n' || c == '\t' || self.safe_char(c))
            && s.split('\n').all(|l| !l.ends_with([' ', '\t']))
    }

    /// The key text for `key: value`, or `None` when it needs `? `.
    fn simple_key(&self, key: &Node) -> Option<String> {
        if matches!(key.value, Value::Seq(_) | Value::Map(_)) {
            return None;
        }
        let mut text = key.tag.as_deref().map(|t| tag_text(t) + " ").unwrap_or_default();
        text.push_str(&self.inline(key, false));
        (text.chars().count() <= MAX_SIMPLE_KEY).then_some(text)
    }

    /// A scalar or empty collection on one line, without its tag.
    fn inline(&self, node: &Node, flow: bool) -> String {
        match &node.value {
            Value::Null => "null".into(),
            Value::Bool(b) => b.to_string(),
            Value::Int(i) => i.to_string(),
            Value::Float(f) => fmt_float(*f),
            Value::Str(s) => self.string(s, flow),
            Value::Seq(_) => "[]".into(),
            Value::Map(_) => "{}".into(),
        }
    }

    /// A string as plain, single- or double-quoted scalar (never a block).
    fn string(&self, s: &str, flow: bool) -> String {
        if self.plain_ok(s, flow) {
            s.to_owned()
        } else if self.single_ok(s) {
            format!("'{}'", s.replace('\'', "''"))
        } else {
            self.double_quoted(s)
        }
    }

    /// Characters that can appear unescaped in plain and single-quoted
    /// scalars (no breaks, no tabs, no BOM, ASCII unless `allow_unicode`).
    fn safe_char(&self, c: char) -> bool {
        is_printable(c)
            && !matches!(c, '\t' | '\n' | '\r' | '\u{85}' | '\u{2028}' | '\u{2029}' | '\u{feff}')
            && (self.unicode || c.is_ascii())
    }

    fn single_ok(&self, s: &str) -> bool {
        s.chars().all(|c| self.safe_char(c))
    }

    fn plain_ok(&self, s: &str, flow: bool) -> bool {
        let Some(first) = s.chars().next() else {
            return false;
        };
        if !matches!(schema::resolve_plain(s), Value::Str(_)) || schema::is_typed_in_yaml_1_1(s) {
            return false;
        }
        if !s.chars().all(|c| self.safe_char(c)) || first == ' ' || s.ends_with(' ') {
            return false;
        }
        if "!&*{}[],#|>@`\"'%?:".contains(first) {
            return false;
        }
        if first == '-' && (s.len() == 1 || s.starts_with("- ") || s.starts_with("---")) {
            return false;
        }
        if s.starts_with("...") || s.contains(": ") || s.contains(" #") || s.ends_with(':') {
            return false;
        }
        !(flow && s.contains([',', '[', ']', '{', '}', ':', '#']))
    }

    fn double_quoted(&self, s: &str) -> String {
        let mut out = String::with_capacity(s.len() + 2);
        out.push('"');
        for c in s.chars() {
            match c {
                '"' => out.push_str("\\\""),
                '\\' => out.push_str("\\\\"),
                '\0' => out.push_str("\\0"),
                '\x07' => out.push_str("\\a"),
                '\x08' => out.push_str("\\b"),
                '\t' => out.push_str("\\t"),
                '\n' => out.push_str("\\n"),
                '\x0b' => out.push_str("\\v"),
                '\x0c' => out.push_str("\\f"),
                '\r' => out.push_str("\\r"),
                '\x1b' => out.push_str("\\e"),
                '\u{85}' => out.push_str("\\N"),
                '\u{2028}' => out.push_str("\\L"),
                '\u{2029}' => out.push_str("\\P"),
                c if self.safe_char(c) => out.push(c),
                c if u32::from(c) <= 0xff => {
                    let _ = write!(out, "\\x{:02X}", u32::from(c));
                }
                c if u32::from(c) <= 0xffff => {
                    let _ = write!(out, "\\u{:04X}", u32::from(c));
                }
                c => {
                    let _ = write!(out, "\\U{:08X}", u32::from(c));
                }
            }
        }
        out.push('"');
        out
    }

    fn flow(&mut self, node: &Node) {
        if let Some(tag) = &node.tag {
            self.out.push_str(&tag_text(tag));
            self.out.push(' ');
        }
        match &node.value {
            Value::Map(m) => {
                self.out.push('{');
                for (i, (k, v)) in self.entries(m).into_iter().enumerate() {
                    if i > 0 {
                        self.out.push_str(", ");
                    }
                    let start = self.out.len();
                    self.flow(k);
                    let long = self.out[start..].chars().count() > MAX_SIMPLE_KEY;
                    if long || matches!(k.value, Value::Seq(_) | Value::Map(_)) {
                        self.out.insert_str(start, "? ");
                        self.out.push_str(" : ");
                    } else {
                        self.out.push_str(": ");
                    }
                    self.flow(v);
                }
                self.out.push('}');
            }
            Value::Seq(items) => {
                self.out.push('[');
                for (i, item) in items.iter().enumerate() {
                    if i > 0 {
                        self.out.push_str(", ");
                    }
                    self.flow(item);
                }
                self.out.push(']');
            }
            _ => {
                let text = self.inline(node, true);
                self.out.push_str(&text);
            }
        }
    }
}

/// YAML's printable set (c-printable).
fn is_printable(c: char) -> bool {
    matches!(c,
        '\t' | '\n' | '\r' | '\x20'..='\x7e' | '\u{85}' | '\u{a0}'..='\u{d7ff}'
        | '\u{e000}'..='\u{fffd}' | '\u{10000}'..)
}

/// Floats that read back as the same float under YAML 1.2 and 1.1: a `.` in
/// the mantissa and a signed exponent (`1.0e+100`), `.inf`, `-.inf`, `.nan`.
fn fmt_float(f: f64) -> String {
    if f.is_nan() {
        return ".nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { ".inf" } else { "-.inf" }.into();
    }
    let s = format!("{f:?}");
    match s.split_once('e') {
        Some((m, e)) => {
            let dot = if m.contains('.') { "" } else { ".0" };
            let sign = if e.starts_with('-') { "" } else { "+" };
            format!("{m}{dot}e{sign}{e}")
        }
        None => s,
    }
}

/// A tag as written: `!!x` for `tag:yaml.org,2002:x`, `!x` for local tags,
/// `!<...>` (percent-encoded) for everything else.
fn tag_text(tag: &str) -> String {
    if let Some(suffix) = tag.strip_prefix(CORE_PREFIX)
        && is_tag_suffix(suffix)
    {
        return format!("!!{suffix}");
    }
    if let Some(rest) = tag.strip_prefix('!')
        && is_tag_suffix(rest)
    {
        return tag.to_owned();
    }
    let mut out = String::from("!<");
    for b in tag.bytes() {
        if b.is_ascii_alphanumeric() || b"-#;/?:@&=+$,_.!~*'()[]".contains(&b) {
            out.push(char::from(b));
        } else {
            let _ = write!(out, "%{b:02X}");
        }
    }
    out.push('>');
    out
}

/// Characters of a tag shorthand suffix (`ns-tag-char`, without `%` escapes).
fn is_tag_suffix(s: &str) -> bool {
    !s.is_empty()
        && s.bytes().all(|b| b.is_ascii_alphanumeric() || b"-#;/?:@&=+$_.~*'()".contains(&b))
}

/// A total order for `sort_keys`: null < bool < numbers < strings <
/// sequences < mappings, then by value, then by tag.
fn cmp_nodes(a: &Node, b: &Node) -> Ordering {
    fn rank(v: &Value) -> u8 {
        match v {
            Value::Null => 0,
            Value::Bool(_) => 1,
            Value::Int(_) | Value::Float(_) => 2,
            Value::Str(_) => 3,
            Value::Seq(_) => 4,
            Value::Map(_) => 5,
        }
    }
    #[allow(clippy::cast_precision_loss)]
    let by_value = match (&a.value, &b.value) {
        (Value::Bool(x), Value::Bool(y)) => x.cmp(y),
        (Value::Int(x), Value::Int(y)) => x.cmp(y),
        (Value::Int(x), Value::Float(y)) => (*x as f64).total_cmp(y),
        (Value::Float(x), Value::Int(y)) => x.total_cmp(&(*y as f64)),
        (Value::Float(x), Value::Float(y)) => x.total_cmp(y),
        (Value::Str(x), Value::Str(y)) => x.cmp(y),
        (Value::Seq(x), Value::Seq(y)) => x
            .iter()
            .zip(y)
            .map(|(p, q)| cmp_nodes(p, q))
            .find(|o| o.is_ne())
            .unwrap_or_else(|| x.len().cmp(&y.len())),
        (Value::Map(x), Value::Map(y)) => x
            .iter()
            .zip(y.iter())
            .map(|((pk, pv), (qk, qv))| cmp_nodes(pk, qk).then_with(|| cmp_nodes(pv, qv)))
            .find(|o| o.is_ne())
            .unwrap_or_else(|| x.len().cmp(&y.len())),
        (x, y) => rank(x).cmp(&rank(y)),
    };
    by_value.then_with(|| a.tag.cmp(&b.tag))
}
