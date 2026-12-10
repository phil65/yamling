//! One error type for parsing, resolving and dumping.

use crate::location::Location;
use crate::node::Span;

pub type BoxError = Box<dyn std::error::Error + Send + Sync + 'static>;
pub type Result<T, E = Error> = std::result::Result<T, E>;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    /// The text is not valid in its format.
    #[error("{message}{}", at(span))]
    Syntax {
        message: String,
        span: Option<Span>,
        /// The offending source lines with a caret, ready to print.
        snippet: Option<String>,
    },

    /// A [`crate::Source`] could not read a location.
    #[error("cannot read {location}: {source}")]
    Read {
        location: Location,
        #[source]
        source: BoxError,
    },

    /// A built-in tag or directive was used wrongly (`!ENV {a: 1}`, an
    /// `INHERIT` that is not a string or list, a missing `!var`, ...).
    #[error("{message}{}", at(span))]
    Tag { tag: String, message: String, span: Option<Span> },

    /// A string template failed to render.
    #[error("template error{}: {source}", at(span))]
    Render {
        span: Option<Span>,
        #[source]
        source: BoxError,
    },

    /// `!include` or `INHERIT` reached a location that is already being loaded.
    #[error("cycle: {}", chain.iter().map(Location::as_str).collect::<Vec<_>>().join(" -> "))]
    Cycle { chain: Vec<Location> },

    /// A value cannot be written in the requested format.
    #[error("cannot dump: {0}")]
    Dump(String),

    /// The host (e.g. a Python tag handler) failed.
    #[error(transparent)]
    Host(BoxError),
}

fn at(span: &Option<Span>) -> String {
    span.as_ref().map(|s| format!(" (at {s})")).unwrap_or_default()
}

impl Error {
    pub fn span(&self) -> Option<&Span> {
        match self {
            Error::Syntax { span, .. } | Error::Tag { span, .. } | Error::Render { span, .. } => {
                span.as_ref()
            }
            _ => None,
        }
    }

    pub fn tag(tag: impl Into<String>, message: impl Into<String>, span: Option<Span>) -> Self {
        Error::Tag { tag: tag.into(), message: message.into(), span }
    }

    pub fn syntax(
        message: impl Into<String>,
        span: Option<Span>,
        source_text: Option<&str>,
    ) -> Self {
        let snippet = match (&span, source_text) {
            (Some(span), Some(text)) => Some(snippet(text, span, 2)),
            _ => None,
        };
        Error::Syntax { message: message.into(), span, snippet }
    }
}

/// Render the lines around `span` with line numbers and a caret under the
/// start column:
///
/// ```text
///   2 | key: value
///   3 | other: [unclosed
///     |        ^
///   4 | next: 1
/// ```
pub fn snippet(text: &str, span: &Span, context: u32) -> String {
    let line = span.start.line.max(1);
    let first = line.saturating_sub(context).max(1);
    let last = line + context;
    let width = last.to_string().len();
    let mut out = String::new();
    for (ix, content) in text.lines().enumerate() {
        let n = ix as u32 + 1;
        if n < first {
            continue;
        }
        if n > last {
            break;
        }
        out.push_str(&format!("{n:>width$} | {content}\n"));
        if n == line {
            let pad = " ".repeat(span.start.column.saturating_sub(1) as usize);
            out.push_str(&format!("{:>width$} | {pad}^\n", ""));
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::node::Mark;

    #[test]
    fn snippet_points_at_column() {
        let text = "a: 1\nb: [x\nc: 3\n";
        let span = Span {
            location: None,
            start: Mark { line: 2, column: 4, offset: 8 },
            end: Mark { line: 2, column: 5, offset: 9 },
        };
        let s = snippet(text, &span, 1);
        assert_eq!(s, "1 | a: 1\n2 | b: [x\n  |    ^\n3 | c: 3\n");
    }
}
