//! Helpers shared by the JSON, TOML and INI modules: byte offsets to
//! line/column marks, and Python-style float formatting.

use std::ops::Range;
use std::sync::Arc;

use crate::location::Location;
use crate::node::{Mark, Span};

/// The line starts of a text, for turning byte offsets into [`Mark`]s.
/// Lines end at `\n`; columns count characters (not bytes) from 1.
pub(crate) struct LineIndex<'a> {
    text: &'a str,
    starts: Vec<usize>,
}

impl<'a> LineIndex<'a> {
    pub(crate) fn new(text: &'a str) -> Self {
        let starts =
            std::iter::once(0).chain(text.match_indices('\n').map(|(ix, _)| ix + 1)).collect();
        Self { text, starts }
    }

    /// The mark of byte `offset`, clamped to the text and moved back to a
    /// character boundary.
    pub(crate) fn mark(&self, offset: usize) -> Mark {
        let mut offset = offset.min(self.text.len());
        while !self.text.is_char_boundary(offset) {
            offset -= 1;
        }
        let line = self.starts.partition_point(|&start| start <= offset);
        let line_start = self.starts[line - 1];
        let column = self.text[line_start..offset].chars().count() + 1;
        Mark { line: line as u32, column: column as u32, offset }
    }

    /// The byte offset of the first character of `line` (1-based), clamped
    /// to the text.
    pub(crate) fn line_start(&self, line: usize) -> usize {
        match line.checked_sub(1).and_then(|ix| self.starts.get(ix)) {
            Some(&start) => start,
            None => self.text.len(),
        }
    }

    pub(crate) fn span(&self, range: Range<usize>, location: &Option<Arc<Location>>) -> Span {
        Span {
            location: location.clone(),
            start: self.mark(range.start),
            end: self.mark(range.end),
        }
    }
}

/// A float the way Python's `repr` writes it: the shortest digits that read
/// back to the same value, positional for exponents in `-4..16`, otherwise
/// scientific with a signed two-digit exponent (`1e+16`, `1.5e-05`).
/// Non-finite values come out as `nan`, `inf`, `-inf`.
pub(crate) fn python_float_repr(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf" } else { "-inf" }.into();
    }
    if f == 0.0 {
        return if f.is_sign_negative() { "-0.0" } else { "0.0" }.into();
    }
    // `{:e}` gives the shortest round-trip digits: `1.5e-5`, `-1e16`.
    let sci = format!("{f:e}");
    let (mantissa, exp) = sci.split_once('e').expect("`{:e}` always has an exponent");
    let exp: i32 = exp.parse().expect("`{:e}` writes an integer exponent");
    let (sign, mantissa) = match mantissa.strip_prefix('-') {
        Some(rest) => ("-", rest),
        None => ("", mantissa),
    };
    let digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    let body = if (-4..16).contains(&exp) {
        if exp >= 0 {
            let int_len = exp as usize + 1;
            if digits.len() <= int_len {
                format!("{digits}{}.0", "0".repeat(int_len - digits.len()))
            } else {
                format!("{}.{}", &digits[..int_len], &digits[int_len..])
            }
        } else {
            format!("0.{}{digits}", "0".repeat((-exp - 1) as usize))
        }
    } else {
        let (first, rest) = digits.split_at(1);
        let exp_sign = if exp < 0 { '-' } else { '+' };
        let dot_rest = if rest.is_empty() { String::new() } else { format!(".{rest}") };
        format!("{first}{dot_rest}e{exp_sign}{:02}", exp.abs())
    };
    format!("{sign}{body}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn marks_count_lines_and_chars() {
        let text = "ab\nçd\n\nx";
        let ix = LineIndex::new(text);
        assert_eq!(ix.mark(0), Mark { line: 1, column: 1, offset: 0 });
        assert_eq!(ix.mark(2), Mark { line: 1, column: 3, offset: 2 });
        assert_eq!(ix.mark(3), Mark { line: 2, column: 1, offset: 3 });
        // `ç` is two bytes: the `d` after it is column 2.
        assert_eq!(ix.mark(5), Mark { line: 2, column: 2, offset: 5 });
        // inside `ç`: snapped back to its start
        assert_eq!(ix.mark(4), Mark { line: 2, column: 1, offset: 3 });
        assert_eq!(ix.mark(7), Mark { line: 3, column: 1, offset: 7 });
        assert_eq!(ix.mark(99), Mark { line: 4, column: 2, offset: 9 });
        assert_eq!(ix.line_start(2), 3);
        assert_eq!(ix.line_start(9), text.len());
    }

    #[test]
    fn floats_like_python_repr() {
        let cases = [
            (1.0, "1.0"),
            (-1.5, "-1.5"),
            (0.1, "0.1"),
            (100.0, "100.0"),
            (123.456, "123.456"),
            (1e15, "1000000000000000.0"),
            (1e16, "1e+16"),
            (1.5e16, "1.5e+16"),
            (1e-4, "0.0001"),
            (1.5e-5, "1.5e-05"),
            (1e-5, "1e-05"),
            (1e300, "1e+300"),
            (-0.0, "-0.0"),
            (0.0, "0.0"),
            (f64::MAX, "1.7976931348623157e+308"),
            (5e-324, "5e-324"),
            (12345678901234567.0, "1.2345678901234568e+16"),
            (f64::INFINITY, "inf"),
            (f64::NEG_INFINITY, "-inf"),
            (f64::NAN, "nan"),
        ];
        for (f, want) in cases {
            assert_eq!(python_float_repr(f), want, "{f:?}");
        }
    }
}
