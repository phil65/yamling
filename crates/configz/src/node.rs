//! The document tree every format parses into and every dumper writes from.
//!
//! A [`Node`] is a value plus the YAML tag it still carries and where it came
//! from. Built-in tags (`!ENV`, `!include`, `!var`, the YAML core schema) are
//! resolved by the core and leave `tag == None`; a tag the core does not know
//! survives on the node so the host (Rust caller, Python binding) can decide
//! what it means.

use std::fmt;
use std::sync::Arc;

use crate::location::Location;

/// A position in a source text. `line` and `column` count from 1, `offset`
/// is the byte offset from the start of the text.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct Mark {
    pub line: u32,
    pub column: u32,
    pub offset: usize,
}

/// Where a node was written: the source it was read from (if known) and the
/// range it covers. `end` is exclusive.
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct Span {
    pub location: Option<Arc<Location>>,
    pub start: Mark,
    pub end: Mark,
}

impl fmt::Display for Span {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match &self.location {
            Some(loc) => write!(f, "{loc}:{}:{}", self.start.line, self.start.column),
            None => write!(f, "line {}, column {}", self.start.line, self.start.column),
        }
    }
}

/// One value of the document with its unresolved tag and its origin.
///
/// Equality and hashing look at `value` and `tag` only, never at `span`, so
/// the same key written in two files compares equal.
#[derive(Clone, Debug)]
pub struct Node {
    pub value: Value,
    /// A tag the core did not resolve, in full form (`!person`,
    /// `tag:yaml.org,2002:python/name:os.getcwd`). `None` for plain data.
    pub tag: Option<String>,
    pub span: Option<Span>,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
    Seq(Vec<Node>),
    Map(Mapping),
}

impl Node {
    pub fn new(value: Value) -> Self {
        Self { value, tag: None, span: None }
    }

    pub fn with_span(mut self, span: Option<Span>) -> Self {
        self.span = span;
        self
    }

    pub fn with_tag(mut self, tag: impl Into<String>) -> Self {
        self.tag = Some(tag.into());
        self
    }

    pub fn null() -> Self {
        Self::new(Value::Null)
    }

    pub fn str(s: impl Into<String>) -> Self {
        Self::new(Value::Str(s.into()))
    }

    pub fn as_str(&self) -> Option<&str> {
        match &self.value {
            Value::Str(s) => Some(s),
            _ => None,
        }
    }

    pub fn as_map(&self) -> Option<&Mapping> {
        match &self.value {
            Value::Map(m) => Some(m),
            _ => None,
        }
    }

    pub fn as_map_mut(&mut self) -> Option<&mut Mapping> {
        match &mut self.value {
            Value::Map(m) => Some(m),
            _ => None,
        }
    }

    pub fn as_seq(&self) -> Option<&[Node]> {
        match &self.value {
            Value::Seq(s) => Some(s),
            _ => None,
        }
    }

    pub fn is_null(&self) -> bool {
        matches!(self.value, Value::Null)
    }

    /// Short name of the value's kind, for error messages.
    pub fn kind(&self) -> &'static str {
        match self.value {
            Value::Null => "null",
            Value::Bool(_) => "bool",
            Value::Int(_) => "int",
            Value::Float(_) => "float",
            Value::Str(_) => "str",
            Value::Seq(_) => "sequence",
            Value::Map(_) => "mapping",
        }
    }
}

impl PartialEq for Node {
    fn eq(&self, other: &Self) -> bool {
        self.value == other.value && self.tag == other.tag
    }
}

impl From<Value> for Node {
    fn from(value: Value) -> Self {
        Self::new(value)
    }
}

/// An insertion-ordered mapping. Keys can be any node (YAML allows int, bool
/// and even sequence keys). Lookups are linear: config mappings are small.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Mapping {
    entries: Vec<(Node, Node)>,
}

impl Mapping {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    pub fn iter(&self) -> impl Iterator<Item = (&Node, &Node)> {
        self.entries.iter().map(|(k, v)| (k, v))
    }

    pub fn iter_mut(&mut self) -> impl Iterator<Item = (&Node, &mut Node)> {
        self.entries.iter_mut().map(|(k, v)| (&*k, v))
    }

    pub fn keys(&self) -> impl Iterator<Item = &Node> {
        self.entries.iter().map(|(k, _)| k)
    }

    pub fn get(&self, key: &Node) -> Option<&Node> {
        self.entries.iter().find(|(k, _)| k == key).map(|(_, v)| v)
    }

    pub fn get_mut(&mut self, key: &Node) -> Option<&mut Node> {
        self.entries.iter_mut().find(|(k, _)| k == key).map(|(_, v)| v)
    }

    /// Look up an untagged string key.
    pub fn get_str(&self, key: &str) -> Option<&Node> {
        self.entries
            .iter()
            .find(|(k, _)| k.tag.is_none() && k.as_str() == Some(key))
            .map(|(_, v)| v)
    }

    /// Insert or replace. A replaced entry keeps its position; the old value
    /// is returned.
    pub fn insert(&mut self, key: Node, value: Node) -> Option<Node> {
        if let Some(slot) = self.get_mut(&key) {
            return Some(std::mem::replace(slot, value));
        }
        self.entries.push((key, value));
        None
    }

    pub fn remove(&mut self, key: &Node) -> Option<Node> {
        let ix = self.entries.iter().position(|(k, _)| k == key)?;
        Some(self.entries.remove(ix).1)
    }

    pub fn remove_str(&mut self, key: &str) -> Option<Node> {
        self.remove(&Node::str(key))
    }
}

impl IntoIterator for Mapping {
    type Item = (Node, Node);
    type IntoIter = std::vec::IntoIter<(Node, Node)>;

    fn into_iter(self) -> Self::IntoIter {
        self.entries.into_iter()
    }
}

impl FromIterator<(Node, Node)> for Mapping {
    fn from_iter<I: IntoIterator<Item = (Node, Node)>>(iter: I) -> Self {
        let mut m = Mapping::new();
        for (k, v) in iter {
            m.insert(k, v);
        }
        m
    }
}
