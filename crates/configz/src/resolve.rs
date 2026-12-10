//! The work behind [`Loader`]: tag resolution, rendering, `INHERIT`, merging.

use std::sync::Arc;

use crate::error::{Error, Result};
use crate::formats::{Format, yaml};
use crate::loader::Loader;
use crate::location::Location;
use crate::node::{Mapping, Node, Value};

pub(crate) const TAG_ENV: &str = "!ENV";
pub(crate) const TAG_INCLUDE: &str = "!include";
pub(crate) const TAG_VAR: &str = "!var";
pub(crate) const TAG_JINJA: &str = "!JINJA";
pub(crate) const INHERIT_KEY: &str = "INHERIT";

/// Per-load state: the chain of documents being loaded, for cycle detection.
#[derive(Default)]
pub(crate) struct Context {
    stack: Vec<Location>,
}

impl Loader {
    /// Read `location` and process it. `inherit`: apply `INHERIT`; `extra`:
    /// `inherit_from` entries (top-level document only).
    pub(crate) fn load_location(
        &self,
        location: &Location,
        format: Format,
        cx: &mut Context,
        inherit: bool,
        extra: &[String],
    ) -> Result<Node> {
        if cx.stack.contains(location) {
            let mut chain = cx.stack.clone();
            chain.push(location.clone());
            return Err(Error::Cycle { chain });
        }
        let text = self
            .source
            .read(location)
            .map_err(|source| Error::Read { location: location.clone(), source })?;
        cx.stack.push(location.clone());
        let result = self.process(&text, format, Some(location.clone()), cx, inherit, extra);
        cx.stack.pop();
        result
    }

    /// Parse and process a document that has already been read.
    pub(crate) fn process(
        &self,
        text: &str,
        format: Format,
        location: Option<Location>,
        cx: &mut Context,
        inherit: bool,
        extra: &[String],
    ) -> Result<Node> {
        let arc = location.clone().map(Arc::new);
        let node = format.parse(text, arc)?;
        let mut node = self.resolve(node, location.as_ref(), cx, Mode::Normal)?;
        if self.expand_env && format != Format::Yaml {
            expand_env_patterns(&mut node);
        }
        if inherit && let Some(loc) = &location {
            node = self.apply_inherit(node, loc, format, cx, extra)?;
        }
        Ok(node)
    }

    /// Resolve built-in tags and render strings, depth first.
    fn resolve(
        &self,
        mut node: Node,
        doc: Option<&Location>,
        cx: &mut Context,
        mode: Mode,
    ) -> Result<Node> {
        match node.tag.as_deref() {
            Some(TAG_ENV) if self.env => {
                let resolved = self.resolve_env(node)?;
                return self.render_leaf(resolved, mode);
            }
            Some(TAG_INCLUDE) if self.include => return self.resolve_include(node, doc, cx),
            Some(TAG_VAR) if self.variables.is_some() => return self.resolve_var(node),
            Some(TAG_JINJA) => {
                node.tag = None;
                let mode = if self.renderer.is_some() { Mode::Jinja } else { Mode::Raw };
                return self.resolve(node, doc, cx, mode);
            }
            _ => {}
        }
        node.value = match node.value {
            Value::Seq(items) => Value::Seq(
                items
                    .into_iter()
                    .map(|item| self.resolve(item, doc, cx, mode))
                    .collect::<Result<_>>()?,
            ),
            Value::Map(map) => {
                let mut out = Mapping::new();
                for (k, v) in map {
                    let k = if self.render_keys && mode != Mode::Raw {
                        self.render_leaf(k, Mode::Jinja)?
                    } else {
                        k
                    };
                    out.insert(k, self.resolve(v, doc, cx, mode)?);
                }
                Value::Map(out)
            }
            other => other,
        };
        // A custom tag keeps its scalar untouched: its handler gets the text.
        if node.tag.is_some() && !matches!(node.value, Value::Seq(_) | Value::Map(_)) {
            return Ok(node);
        }
        self.render_leaf(node, mode)
    }

    /// Render a string node when rendering applies to it.
    fn render_leaf(&self, mut node: Node, mode: Mode) -> Result<Node> {
        let active = match mode {
            Mode::Raw => false,
            Mode::Jinja => true,
            Mode::Normal => self.render_strings,
        };
        let (Some(renderer), true, Value::Str(s)) = (&self.renderer, active, &node.value) else {
            return Ok(node);
        };
        let rendered = renderer
            .render(s)
            .map_err(|source| Error::Render { span: node.span.clone(), source })?;
        node.value = Value::Str(rendered);
        Ok(node)
    }

    fn resolve_env(&self, node: Node) -> Result<Node> {
        let span = node.span.clone();
        let (names, default): (Vec<Node>, Option<Node>) = match node.value {
            Value::Seq(mut items) => {
                let default = (items.len() > 1).then(|| items.pop()).flatten();
                (items, default)
            }
            Value::Map(_) => {
                return Err(Error::tag(
                    TAG_ENV,
                    "!ENV expects a variable name or a list of names with a default",
                    span,
                ));
            }
            other => (vec![Node::new(other).with_span(span.clone())], None),
        };
        for name in &names {
            let Some(name) = scalar_text(name) else {
                return Err(Error::tag(
                    TAG_ENV,
                    format!("!ENV variable names must be scalars, got a {}", name.kind()),
                    name.span.clone(),
                ));
            };
            if let Ok(value) = std::env::var(&name) {
                return Ok(Node::new(yaml::resolve_plain(&value)).with_span(span));
            }
        }
        Ok(default.unwrap_or_else(|| Node::null().with_span(span)))
    }

    fn resolve_include(
        &self,
        node: Node,
        doc: Option<&Location>,
        cx: &mut Context,
    ) -> Result<Node> {
        let Some(path) = scalar_text(&node) else {
            return Err(Error::tag(
                TAG_INCLUDE,
                format!("!include expects a path, got a {}", node.kind()),
                node.span,
            ));
        };
        let target = match (&self.include_base, doc) {
            (Some(base), _) => base.join(&path),
            (None, Some(doc)) => doc.join_sibling(&path),
            (None, None) => Location::new(path).normalized(),
        };
        let format = Format::from_location(&target).unwrap_or(Format::Yaml);
        self.load_location(&target, format, cx, false, &[])
    }

    fn resolve_var(&self, node: Node) -> Result<Node> {
        let Some(name) = scalar_text(&node) else {
            return Err(Error::tag(
                TAG_VAR,
                format!("!var expects a variable name, got a {}", node.kind()),
                node.span,
            ));
        };
        let found = self.variables.as_ref().and_then(Node::as_map).and_then(|m| m.get_str(&name));
        match found {
            Some(value) => Ok(value.clone()),
            None => Err(Error::tag(TAG_VAR, format!("missing variable: {name}"), node.span)),
        }
    }

    fn apply_inherit(
        &self,
        mut node: Node,
        location: &Location,
        format: Format,
        cx: &mut Context,
        extra: &[String],
    ) -> Result<Node> {
        let Some(map) = node.as_map_mut() else { return Ok(node) };
        let own = map.remove_str(INHERIT_KEY);
        let mut parents: Vec<String> = extra.to_vec();
        if let Some(own) = own {
            match own.value {
                Value::Null => {}
                Value::Str(s) => parents.push(s),
                Value::Seq(items) => {
                    for item in items {
                        match item.value {
                            Value::Str(s) => parents.push(s),
                            _ => {
                                return Err(Error::tag(
                                    INHERIT_KEY,
                                    format!(
                                        "INHERIT entries must be strings, got a {}",
                                        item.kind()
                                    ),
                                    item.span,
                                ));
                            }
                        }
                    }
                }
                _ => {
                    return Err(Error::tag(
                        INHERIT_KEY,
                        format!("INHERIT must be a string or a list, got a {}", own.kind()),
                        own.span,
                    ));
                }
            }
        }
        // Later entries override earlier ones: merge from the last to the first.
        for parent in parents.iter().rev() {
            let target = location.join_sibling(parent);
            let parent_format = Format::from_location(&target).unwrap_or(format);
            let parent_node = self.load_location(&target, parent_format, cx, true, &[])?;
            node = merge(node, parent_node);
        }
        Ok(node)
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mode {
    /// Render when `render_strings` is on.
    Normal,
    /// Inside `!JINJA` with a renderer: always render.
    Jinja,
    /// Inside `!JINJA` without a renderer: never render.
    Raw,
}

/// The text of a scalar node (strings as-is, other scalars in plain form).
fn scalar_text(node: &Node) -> Option<String> {
    match &node.value {
        Value::Str(s) => Some(s.clone()),
        Value::Int(i) => Some(i.to_string()),
        Value::Float(f) => Some(f.to_string()),
        Value::Bool(b) => Some(b.to_string()),
        Value::Null | Value::Seq(_) | Value::Map(_) => None,
    }
}

/// Deep merge with configz's rules: mappings merge recursively (keys keep the
/// parent's order, new keys are appended), sequences concatenate (parent items
/// first), anything else (including tagged nodes and type mismatches) is the
/// child's value.
pub fn merge(child: Node, parent: Node) -> Node {
    if child.tag.is_some() || parent.tag.is_some() {
        return child;
    }
    match (child.value, parent.value) {
        (Value::Map(c), Value::Map(mut out)) => {
            for (k, v) in c {
                match out.get_mut(&k) {
                    Some(slot) => {
                        let parent_value = std::mem::replace(slot, Node::null());
                        *slot = merge(v, parent_value);
                    }
                    None => {
                        out.insert(k, v);
                    }
                }
            }
            Node { value: Value::Map(out), tag: None, span: child.span }
        }
        (Value::Seq(c), Value::Seq(mut out)) => {
            out.extend(c);
            Node { value: Value::Seq(out), tag: None, span: child.span }
        }
        (value, _) => Node { value, tag: None, span: child.span },
    }
}

/// Replace `{env:NAME}` and `{env:NAME:default}` in every string. An unset
/// variable without a default leaves the pattern as written.
fn expand_env_patterns(node: &mut Node) {
    match &mut node.value {
        Value::Str(s) if s.contains("{env:") => *s = expand_env_str(s),
        Value::Seq(items) => items.iter_mut().for_each(expand_env_patterns),
        Value::Map(map) => map.iter_mut().for_each(|(_, v)| expand_env_patterns(v)),
        _ => {}
    }
}

fn expand_env_str(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut rest = s;
    while let Some(start) = rest.find("{env:") {
        out.push_str(&rest[..start]);
        let after = &rest[start + 5..];
        let Some(end) = after.find('}') else {
            out.push_str(&rest[start..]);
            return out;
        };
        let body = &after[..end];
        let (name, default) = match body.split_once(':') {
            Some((n, d)) => (n, Some(d)),
            None => (body, None),
        };
        if name.is_empty() {
            out.push_str(&rest[start..start + 5 + end + 1]);
        } else {
            match (std::env::var(name), default) {
                (Ok(v), _) => out.push_str(&v),
                (Err(_), Some(d)) if !d.is_empty() => out.push_str(d),
                _ => out.push_str(&rest[start..start + 5 + end + 1]),
            }
        }
        rest = &after[end + 1..];
    }
    out.push_str(rest);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn map(entries: &[(&str, Node)]) -> Node {
        Node::new(Value::Map(entries.iter().map(|(k, v)| (Node::str(*k), v.clone())).collect()))
    }

    fn int(i: i64) -> Node {
        Node::new(Value::Int(i))
    }

    #[test]
    fn merge_rules() {
        let parent = map(&[
            ("a", int(1)),
            ("n", map(&[("x", int(1)), ("y", int(2))])),
            ("l", Node::new(Value::Seq(vec![int(1)]))),
        ]);
        let child = map(&[
            ("n", map(&[("y", int(3)), ("z", int(4))])),
            ("l", Node::new(Value::Seq(vec![int(2)]))),
            ("b", int(5)),
        ]);
        let merged = merge(child, parent);
        let expected = map(&[
            ("a", int(1)),
            ("n", map(&[("x", int(1)), ("y", int(3)), ("z", int(4))])),
            ("l", Node::new(Value::Seq(vec![int(1), int(2)]))),
            ("b", int(5)),
        ]);
        assert_eq!(merged, expected);
        let keys: Vec<_> =
            merged.as_map().unwrap().keys().map(|k| k.as_str().unwrap().to_owned()).collect();
        assert_eq!(keys, ["a", "n", "l", "b"]);
    }

    #[test]
    fn merge_tagged_and_mismatch_take_child() {
        let child = int(1).with_tag("!x");
        assert_eq!(merge(child.clone(), map(&[])), child);
        assert_eq!(merge(Node::str("s"), map(&[("a", int(1))])), Node::str("s"));
    }

    #[test]
    fn env_patterns() {
        // SAFETY: tests in this module do not read these variables concurrently.
        unsafe { std::env::set_var("CONFIGZ_TEST_EXPAND", "v") };
        assert_eq!(expand_env_str("a {env:CONFIGZ_TEST_EXPAND} b"), "a v b");
        assert_eq!(expand_env_str("{env:CONFIGZ_TEST_UNSET:dflt}"), "dflt");
        assert_eq!(expand_env_str("{env:CONFIGZ_TEST_UNSET}"), "{env:CONFIGZ_TEST_UNSET}");
        assert_eq!(expand_env_str("{env:"), "{env:");
        assert_eq!(expand_env_str("x{env:}y"), "x{env:}y");
    }
}
