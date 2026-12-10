//! configz: load config files (YAML 1.2, JSON, TOML, INI) with
//! `!ENV`, `!include`, `!var`, template strings and `INHERIT`.
//!
//! ```no_run
//! use configz::{Format, Loader};
//!
//! let node = Loader::new().inherit(true).load_file("config.yaml", None)?;
//! let port: u16 = node.as_map().unwrap().get_str("port").unwrap().deserialize()?;
//! # Ok::<(), configz::Error>(())
//! ```
//!
//! Everything a document contains ends up in a [`Node`] tree that keeps where
//! each value was written ([`Span`]). Tags configz does not know stay on the
//! node, for the caller to interpret.

pub mod error;
pub mod formats;
pub mod loader;
pub mod location;
pub mod node;
mod resolve;
mod serde_impl;
pub mod source;

pub use error::{BoxError, Error, Result};
pub use formats::{DumpOptions, Format};
pub use loader::Loader;
pub use location::Location;
pub use node::{Mapping, Mark, Node, Span, Value};
pub use resolve::merge;
pub use serde_impl::key_string;
#[cfg(feature = "minijinja")]
pub use source::MiniJinjaRenderer;
pub use source::{LocalSource, Renderer, Source};

/// Load YAML text with the default [`Loader`].
pub fn load_yaml(text: &str) -> Result<Node> {
    Loader::new().load_str(text, Format::Yaml, None)
}

/// Load a file with the default [`Loader`]; the format follows the extension.
pub fn load_file(path: impl Into<Location>) -> Result<Node> {
    Loader::new().load_file(path, None)
}

/// Write `node` in `format` with default options.
pub fn dump(node: &Node, format: Format) -> Result<String> {
    format.dump(node, &DumpOptions::default())
}
