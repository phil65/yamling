//! YAML parser and dumper. TODO: implemented in its own task (see PLAN.md).

use std::sync::Arc;

use crate::error::{Error, Result};
use crate::formats::DumpOptions;
use crate::location::Location;
use crate::node::Node;

pub fn parse(text: &str, location: Option<Arc<Location>>) -> Result<Node> {
    let _ = (text, location);
    Err(Error::Dump("yaml parsing is not implemented yet".into()))
}

pub fn dump(node: &Node, options: &DumpOptions) -> Result<String> {
    let _ = (node, options);
    Err(Error::Dump("yaml dumping is not implemented yet".into()))
}

/// TEMPORARY stub (task A replaces this file).
pub fn resolve_plain(s: &str) -> crate::node::Value {
    crate::node::Value::Str(s.to_owned())
}
