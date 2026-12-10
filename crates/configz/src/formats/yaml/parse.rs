//! Build [`Node`] trees from `granit_parser` events.

use std::collections::HashMap;
use std::sync::Arc;

use granit_parser::{Event, Parser, ScalarStyle, ScanError, Tag};

use super::schema::{self, CORE_PREFIX};
use crate::error::{Error, Result};
use crate::location::Location;
use crate::node::{Mapping, Mark, Node, Span, Value};

/// Nodes that alias expansion may produce in one parse, summed over every
/// alias. Guards against "billion laughs" documents; real configs stay far
/// below it.
pub(crate) const ALIAS_NODE_BUDGET: usize = 100_000;

/// Parse a single-document YAML text. No document gives `Null`; more than
/// one is an [`Error::Syntax`].
pub fn parse(text: &str, location: Option<Arc<Location>>) -> Result<Node> {
    let mut b = Builder::new(text, location)?;
    let Some(first) = b.document()? else {
        return Ok(Node::null());
    };
    if b.at_document_start() {
        let span = b.span_here();
        return Err(Error::syntax(
            "expected a single document in the stream, but found another document",
            Some(span),
            Some(text),
        ));
    }
    Ok(first)
}

/// Parse every document of a YAML stream.
pub fn parse_all(text: &str, location: Option<Arc<Location>>) -> Result<Vec<Node>> {
    let mut b = Builder::new(text, location)?;
    let mut docs = Vec::new();
    while let Some(doc) = b.document()? {
        docs.push(doc);
    }
    Ok(docs)
}

type Item<'a> = (Event<'a>, granit_parser::Span);

/// What an anchor id currently refers to.
enum Anchored {
    /// The anchored collection is still being built (an alias to it would be
    /// recursive).
    Pending,
    Done {
        node: Node,
        size: usize,
    },
}

struct Builder<'a> {
    text: &'a str,
    location: Option<Arc<Location>>,
    events: std::iter::Peekable<std::vec::IntoIter<Item<'a>>>,
    anchors: HashMap<usize, Anchored>,
    alias_nodes: usize,
}

impl<'a> Builder<'a> {
    fn new(text: &'a str, location: Option<Arc<Location>>) -> Result<Self> {
        let options = granit_parser::options! { emit_comments: false };
        let mut events = Vec::new();
        for item in Parser::new_from_str_with_options(text, options) {
            match item {
                Ok(item) => events.push(item),
                Err(e) => return Err(scan_error(text, location.as_ref(), &e)),
            }
        }
        Ok(Self {
            text,
            location,
            events: events.into_iter().peekable(),
            anchors: HashMap::new(),
            alias_nodes: 0,
        })
    }

    fn mark(&self, m: granit_parser::Marker) -> Mark {
        mark(m)
    }

    fn span(&self, start: granit_parser::Marker, end: granit_parser::Marker) -> Span {
        Span { location: self.location.clone(), start: self.mark(start), end: self.mark(end) }
    }

    /// The span of the next event (or of the end of the text).
    fn span_here(&mut self) -> Span {
        match self.events.peek() {
            Some((_, s)) => {
                let s = *s;
                self.span(s.start, s.end)
            }
            None => {
                let end = end_mark(self.text);
                Span { location: self.location.clone(), start: end, end }
            }
        }
    }

    fn error(&self, message: impl Into<String>, span: Span) -> Error {
        Error::syntax(message, Some(span), Some(self.text))
    }

    fn next(&mut self) -> Result<Item<'a>> {
        match self.events.next() {
            Some(item) => Ok(item),
            None => {
                let end = end_mark(self.text);
                let span = Span { location: self.location.clone(), start: end, end };
                Err(self.error("unexpected end of the event stream", span))
            }
        }
    }

    fn at_document_start(&mut self) -> bool {
        matches!(self.events.peek(), Some((Event::DocumentStart { .. }, _)))
    }

    /// The next document, or `None` at the end of the stream.
    fn document(&mut self) -> Result<Option<Node>> {
        loop {
            match self.events.peek() {
                None | Some((Event::StreamEnd { .. }, _)) => return Ok(None),
                Some((Event::DocumentStart { .. }, _)) => break,
                Some(_) => {
                    self.events.next();
                }
            }
        }
        self.events.next();
        // Anchors are scoped to their document.
        self.anchors.clear();
        let node = self.node()?;
        match self.next()? {
            (Event::DocumentEnd { .. }, _) => Ok(Some(node)),
            (_, s) => {
                Err(self.error("expected the end of the document", self.span(s.start, s.end)))
            }
        }
    }

    fn node(&mut self) -> Result<Node> {
        let (event, gspan) = self.next()?;
        match event {
            Event::Scalar { mut value, style, anchor_id, tag, .. } => {
                if matches!(style, ScalarStyle::Literal { .. } | ScalarStyle::Folded { .. }) {
                    strip_eof_line_break(value.to_mut(), self.text);
                }
                let start = gspan.tag_start().unwrap_or(gspan.start);
                let span = self.span(start, gspan.end);
                let node = self.scalar(&value, &style, tag.as_deref(), &gspan, span)?;
                self.register(anchor_id, &node);
                Ok(node)
            }
            Event::SequenceStart { anchor_id, tag, .. } => {
                let start = gspan.tag_start().unwrap_or(gspan.start);
                if anchor_id != 0 {
                    self.anchors.insert(anchor_id, Anchored::Pending);
                }
                let mut items = Vec::new();
                let end = loop {
                    if let Some((Event::SequenceEnd { .. }, s)) = self.events.peek() {
                        let end = s.end;
                        self.events.next();
                        break end;
                    }
                    items.push(self.node()?);
                };
                let span = self.span(start, end);
                let node = self.collection(Value::Seq(items), tag.as_deref(), &gspan, span)?;
                self.register(anchor_id, &node);
                Ok(node)
            }
            Event::MappingStart { anchor_id, tag, .. } => {
                let start = gspan.tag_start().unwrap_or(gspan.start);
                if anchor_id != 0 {
                    self.anchors.insert(anchor_id, Anchored::Pending);
                }
                let (mapping, end) = self.mapping_entries()?;
                let span = self.span(start, end);
                let node = self.collection(Value::Map(mapping), tag.as_deref(), &gspan, span)?;
                self.register(anchor_id, &node);
                Ok(node)
            }
            Event::Alias { anchor_id, .. } => self.alias(anchor_id, &gspan),
            _ => Err(self.error("expected a node", self.span(gspan.start, gspan.end))),
        }
    }

    fn alias(&mut self, anchor_id: usize, gspan: &granit_parser::Span) -> Result<Node> {
        let span = self.span(gspan.start, gspan.end);
        match self.anchors.get(&anchor_id) {
            Some(Anchored::Done { node, size }) => {
                let size = *size;
                if self.alias_nodes + size > ALIAS_NODE_BUDGET {
                    return Err(self.error(
                        format!(
                            "aliases expand to more than {ALIAS_NODE_BUDGET} nodes \
                             (an alias bomb?)"
                        ),
                        span,
                    ));
                }
                self.alias_nodes += size;
                Ok(node.clone())
            }
            Some(Anchored::Pending) => {
                Err(self.error("recursive alias: the anchored node contains itself", span))
            }
            None => Err(self.error("unknown anchor", span)),
        }
    }

    fn register(&mut self, anchor_id: usize, node: &Node) {
        if anchor_id != 0 {
            let size = count_nodes(node);
            self.anchors.insert(anchor_id, Anchored::Done { node: node.clone(), size });
        }
    }

    /// Read mapping entries up to `MappingEnd`, applying merge keys and
    /// duplicate-key rules. Returns the mapping and the end marker.
    fn mapping_entries(&mut self) -> Result<(Mapping, granit_parser::Marker)> {
        let mut explicit: Vec<(Node, Node)> = Vec::new();
        let mut merged: Vec<Mapping> = Vec::new();
        let end = loop {
            if let Some((Event::MappingEnd { .. }, s)) = self.events.peek() {
                let end = s.end;
                self.events.next();
                break end;
            }
            let is_merge = matches!(
                self.events.peek(),
                Some((Event::Scalar { value, style: ScalarStyle::Plain { .. }, tag: None, .. }, _))
                    if value == "<<"
            );
            let key = self.node()?;
            let value = self.node()?;
            if is_merge {
                self.merge_sources(value, &mut merged)?;
            } else {
                explicit.push((key, value));
            }
        };
        if merged.is_empty() {
            return Ok((explicit.into_iter().collect(), end));
        }
        // Earlier merge sources win over later ones, explicit keys over all;
        // merged keys come first (like PyYAML).
        let mut out = Mapping::new();
        for source in merged {
            for (k, v) in source {
                if out.get(&k).is_none() {
                    out.insert(k, v);
                }
            }
        }
        for (k, v) in explicit {
            out.insert(k, v);
        }
        Ok((out, end))
    }

    fn merge_sources(&self, value: Node, merged: &mut Vec<Mapping>) -> Result<()> {
        let span = value.span.clone();
        let bad = |b: &Self, span: Option<Span>| -> Error {
            let message = "a merge key (<<) needs a mapping or a sequence of mappings";
            match span {
                Some(span) => b.error(message, span),
                None => Error::syntax(message, None, None),
            }
        };
        match value.value {
            Value::Map(m) => merged.push(m),
            Value::Seq(items) => {
                for item in items {
                    match item.value {
                        Value::Map(m) => merged.push(m),
                        _ => return Err(bad(self, item.span)),
                    }
                }
            }
            _ => return Err(bad(self, span)),
        }
        Ok(())
    }

    fn scalar(
        &self,
        value: &str,
        style: &ScalarStyle,
        tag: Option<&Tag>,
        gspan: &granit_parser::Span,
        span: Span,
    ) -> Result<Node> {
        let node = |v: Value, span: Span| Node::new(v).with_span(Some(span));
        let Some(tag) = tag else {
            let v = if matches!(style, ScalarStyle::Plain { .. }) {
                schema::resolve_plain(value)
            } else {
                Value::Str(value.to_owned())
            };
            return Ok(node(v, span));
        };
        if self.is_non_specific(tag, gspan) {
            return Ok(node(Value::Str(value.to_owned()), span));
        }
        let full = full_tag(tag);
        if let Some(suffix) = full.strip_prefix(CORE_PREFIX) {
            match schema::apply_scalar_core_tag(suffix, value) {
                Some(Ok(v)) => return Ok(node(v, span)),
                Some(Err(message)) => return Err(self.error(message, span)),
                None if matches!(suffix, "seq" | "map") => {
                    return Err(self.error(format!("!!{suffix} on a scalar"), span));
                }
                None => {}
            }
        }
        Ok(node(Value::Str(value.to_owned()), span).with_tag(full))
    }

    fn collection(
        &self,
        value: Value,
        tag: Option<&Tag>,
        gspan: &granit_parser::Span,
        span: Span,
    ) -> Result<Node> {
        let node = Node::new(value).with_span(Some(span.clone()));
        let Some(tag) = tag else {
            return Ok(node);
        };
        if self.is_non_specific(tag, gspan) {
            return Ok(node);
        }
        let full = full_tag(tag);
        if let Some(suffix) = full.strip_prefix(CORE_PREFIX) {
            match (suffix, &node.value) {
                ("seq", Value::Seq(_)) | ("map", Value::Map(_)) => return Ok(node),
                ("seq" | "map" | "str" | "int" | "float" | "bool" | "null", _) => {
                    return Err(self.error(format!("!!{suffix} on a {}", node.kind()), span));
                }
                _ => {}
            }
        }
        Ok(node.with_tag(full))
    }

    /// The non-specific tag `!` (granit reports it like the verbatim `!<!>`;
    /// the raw token tells them apart).
    fn is_non_specific(&self, tag: &Tag, gspan: &granit_parser::Span) -> bool {
        tag.handle().is_empty()
            && tag.suffix() == "!"
            && gspan.tag_span().and_then(|s| s.slice(self.text)).is_none_or(|raw| raw == "!")
    }
}

/// granit-parser 3.0.1 ends a block scalar whose last line is the end of the
/// input (no final line break) with a `\n` anyway. YAML 1.2 (`b-chomped-last`)
/// and libyaml/PyYAML produce no line break there, for clip and keep alike.
/// The scalar is the last thing in the text when the text's final line is its
/// last content line.
fn strip_eof_line_break(value: &mut String, text: &str) {
    if text.ends_with(['\n', '\r']) || !value.ends_with('\n') {
        return;
    }
    let tail = text.rsplit(['\n', '\r']).next().unwrap_or(text).trim_start();
    if tail.is_empty() {
        return;
    }
    if value[..value.len() - 1].ends_with(tail) {
        value.pop();
    }
}

/// The tag in full form: `!local`, `tag:yaml.org,2002:int`, `tag:example.com,2000:x`.
fn full_tag(tag: &Tag) -> String {
    format!("{}{}", tag.handle(), tag.suffix())
}

fn count_nodes(node: &Node) -> usize {
    1 + match &node.value {
        Value::Seq(items) => items.iter().map(count_nodes).sum(),
        Value::Map(m) => m.iter().map(|(k, v)| count_nodes(k) + count_nodes(v)).sum(),
        _ => 0,
    }
}

fn mark(m: granit_parser::Marker) -> Mark {
    Mark {
        line: u32::try_from(m.line()).unwrap_or(u32::MAX),
        column: u32::try_from(m.col() + 1).unwrap_or(u32::MAX),
        offset: m.byte_offset().unwrap_or(0),
    }
}

/// The position just after the last character of `text`.
fn end_mark(text: &str) -> Mark {
    let line = text.matches('\n').count() + 1;
    let last = text.rsplit('\n').next().unwrap_or("");
    Mark {
        line: u32::try_from(line).unwrap_or(u32::MAX),
        column: u32::try_from(last.chars().count() + 1).unwrap_or(u32::MAX),
        offset: text.len(),
    }
}

fn scan_error(text: &str, location: Option<&Arc<Location>>, e: &ScanError) -> Error {
    let m = mark(*e.marker());
    let span = Span { location: location.cloned(), start: m, end: m };
    let info = e.info();
    let message = if info.is_empty() { format!("{:?}", e.kind()) } else { info };
    Error::syntax(message, Some(span), Some(text))
}
