//! Parsers and dumpers per format. Each format module offers
//! `parse(text, location) -> Result<Node>` and `dump(node, options) -> Result<String>`.
//!
//! Parsers resolve only what the format itself defines (YAML core schema,
//! anchors, merge keys); configz features (`!ENV`, `!include`, `INHERIT`, ...)
//! are applied afterwards by [`crate::Loader`].

mod common;
pub mod ini;
pub mod json;
pub mod toml;
pub mod yaml;

use std::fmt;
use std::str::FromStr;
use std::sync::Arc;

use crate::error::Result;
use crate::location::Location;
use crate::node::Node;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Format {
    Yaml,
    Json,
    Toml,
    Ini,
}

impl Format {
    pub const ALL: [Format; 4] = [Format::Yaml, Format::Json, Format::Toml, Format::Ini];

    pub fn name(self) -> &'static str {
        match self {
            Format::Yaml => "yaml",
            Format::Json => "json",
            Format::Toml => "toml",
            Format::Ini => "ini",
        }
    }

    /// `yaml`/`yml`, `json`/`jsonc`, `toml`, `ini`/`cfg`/`conf`, case-insensitive.
    pub fn from_extension(ext: &str) -> Option<Format> {
        match ext.to_ascii_lowercase().as_str() {
            "yaml" | "yml" => Some(Format::Yaml),
            "json" | "jsonc" => Some(Format::Json),
            "toml" => Some(Format::Toml),
            "ini" | "cfg" | "conf" => Some(Format::Ini),
            _ => None,
        }
    }

    pub fn from_location(location: &Location) -> Option<Format> {
        location.extension().and_then(Format::from_extension)
    }

    pub fn parse(self, text: &str, location: Option<Arc<Location>>) -> Result<Node> {
        match self {
            Format::Yaml => yaml::parse(text, location),
            Format::Json => json::parse(text, location),
            Format::Toml => toml::parse(text, location),
            Format::Ini => ini::parse(text, location),
        }
    }

    pub fn dump(self, node: &Node, options: &DumpOptions) -> Result<String> {
        match self {
            Format::Yaml => yaml::dump(node, options),
            Format::Json => json::dump(node, options),
            Format::Toml => toml::dump(node, options),
            Format::Ini => ini::dump(node, options),
        }
    }
}

impl fmt::Display for Format {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.name())
    }
}

impl FromStr for Format {
    type Err = String;

    fn from_str(s: &str) -> std::result::Result<Self, Self::Err> {
        Format::from_extension(s).ok_or_else(|| format!("unknown format: {s:?}"))
    }
}

/// Options shared by all dumpers; a dumper ignores what its format cannot
/// express.
#[derive(Clone, Debug)]
pub struct DumpOptions {
    /// Spaces per level. `None`: the format's default (YAML 2, JSON compact).
    pub indent: Option<usize>,
    /// Sort mapping keys (recursively).
    pub sort_keys: bool,
    /// YAML: write collections in flow style (`{a: 1}`, `[1, 2]`).
    pub flow_style: bool,
    /// Write non-ASCII characters as-is instead of escaping them.
    pub allow_unicode: bool,
}

impl Default for DumpOptions {
    fn default() -> Self {
        Self { indent: None, sort_keys: false, flow_style: false, allow_unicode: true }
    }
}
