//! The loading pipeline: parse, resolve built-in tags, merge `INHERIT`.

use std::sync::Arc;

use crate::error::{Error, Result};
use crate::formats::Format;
use crate::location::Location;
use crate::node::Node;
use crate::source::{LocalSource, Renderer, Source};

/// Loads documents and applies configz's features. Cheap to clone; build one
/// per configuration and reuse it.
///
/// Steps for every document (the main one, each `!include`d one and each
/// `INHERIT` parent), in this order:
/// 1. parse with the format's own rules ([`Format::parse`]),
/// 2. resolve the built-in tags `!ENV`, `!include`, `!var` (YAML only),
/// 3. render strings with the [`Renderer`] (if one is set),
/// 4. merge the `INHERIT` parents (if enabled and the location is known).
///
/// Tags the core does not know stay on their nodes ([`Node::tag`]).
#[derive(Clone)]
pub struct Loader {
    pub(crate) source: Arc<dyn Source>,
    pub(crate) env: bool,
    pub(crate) include: bool,
    /// Directory `!include` paths are relative to; `None`: the including
    /// document's directory, or the working directory for text without one.
    pub(crate) include_base: Option<Location>,
    pub(crate) variables: Option<Node>,
    pub(crate) renderer: Option<Arc<dyn Renderer>>,
    pub(crate) render_strings: bool,
    pub(crate) render_keys: bool,
    pub(crate) inherit: bool,
    pub(crate) inherit_from: Vec<String>,
}

impl Default for Loader {
    fn default() -> Self {
        Self::new()
    }
}

impl Loader {
    /// Defaults: local files, `!ENV` and `!include` on, no variables, no
    /// rendering, no `INHERIT`.
    pub fn new() -> Self {
        Self {
            source: Arc::new(LocalSource),
            env: true,
            include: true,
            include_base: None,
            variables: None,
            renderer: None,
            render_strings: false,
            render_keys: false,
            inherit: false,
            inherit_from: Vec::new(),
        }
    }

    pub fn source(mut self, source: impl Source + 'static) -> Self {
        self.source = Arc::new(source);
        self
    }

    pub fn source_arc(mut self, source: Arc<dyn Source>) -> Self {
        self.source = source;
        self
    }

    pub fn env(mut self, on: bool) -> Self {
        self.env = on;
        self
    }

    pub fn include(mut self, on: bool) -> Self {
        self.include = on;
        self
    }

    pub fn include_base(mut self, base: Option<Location>) -> Self {
        self.include_base = base;
        self
    }

    /// Values for `!var name`. Must be a mapping.
    pub fn variables(mut self, variables: Option<Node>) -> Self {
        self.variables = variables;
        self
    }

    /// Render string values (and, with `keys`, mapping keys) through `renderer`.
    pub fn renderer(mut self, renderer: Arc<dyn Renderer>, strings: bool, keys: bool) -> Self {
        self.renderer = Some(renderer);
        self.render_strings = strings;
        self.render_keys = keys;
        self
    }

    pub fn inherit(mut self, on: bool) -> Self {
        self.inherit = on;
        self
    }

    /// Extra parents below the document's own `INHERIT` (lowest priority
    /// first is *not* implied: later entries override earlier ones, and the
    /// document's own `INHERIT` entries override all of them).
    pub fn inherit_from(mut self, paths: Vec<String>) -> Self {
        self.inherit_from = paths;
        self
    }

    /// Load `text`. `location` is where it came from: it anchors relative
    /// `!include` and `INHERIT` paths and appears in spans and errors.
    pub fn load_str(&self, text: &str, format: Format, location: Option<Location>) -> Result<Node> {
        let _ = (text, format, location);
        Err(Error::Dump("Loader::load_str is not implemented yet".into()))
    }

    /// Read `location` through the source and load it. `format`: `None`
    /// picks it from the extension (YAML if unknown).
    pub fn load_file(&self, location: impl Into<Location>, format: Option<Format>) -> Result<Node> {
        let _ = (location.into(), format);
        Err(Error::Dump("Loader::load_file is not implemented yet".into()))
    }
}
