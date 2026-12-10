//! YAML 1.2 (core schema) parser and dumper.
//!
//! Parsing builds a [`Node`](crate::Node) tree from `granit_parser` events:
//! every node gets a [`Span`](crate::Span); plain scalars are typed with the
//! core schema ([`resolve_plain`]); the explicit core tags (`!!str`, `!!int`,
//! `!!float`, `!!bool`, `!!null`, `!!seq`, `!!map`) are applied and cleared,
//! the non-specific `!` gives a string; every other tag stays on the node in
//! full form (`!person`, `tag:yaml.org,2002:python/name:os.getcwd`), and a
//! scalar carrying one is a string. Aliases are copies of their anchored node
//! (with a budget against alias bombs), `<<` merge keys are applied, a
//! duplicate key keeps its first position and its last value.
//!
//! Dumping is our own emitter: block style (or flow with
//! [`DumpOptions::flow_style`](crate::DumpOptions::flow_style)), strings
//! quoted whenever their plain form would read back as something else under
//! YAML 1.2 *or* 1.1, multi-line strings as literal blocks.

mod emit;
mod parse;
mod schema;

pub use emit::dump;
pub use parse::{parse, parse_all};
pub use schema::resolve_plain;
