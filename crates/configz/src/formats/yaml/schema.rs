//! YAML 1.2 core schema: implicit typing of plain scalars and the explicit
//! core tags (`!!str`, `!!int`, ...). Also the YAML 1.1 check the emitter uses
//! to quote strings that older readers would type differently.

use crate::node::Value;

/// The `tag:yaml.org,2002:` prefix `!!` expands to.
pub(crate) const CORE_PREFIX: &str = "tag:yaml.org,2002:";

/// Type a plain (unquoted, untagged) scalar with the YAML 1.2 core schema.
///
/// - null: empty, `~`, `null`, `Null`, `NULL`
/// - bool: `true`, `True`, `TRUE`, `false`, `False`, `FALSE`
/// - int: `[-+]?[0-9]+`, `0o[0-7]+`, `0x[0-9a-fA-F]+` (out of `i64` range: the string)
/// - float: `[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?`, `[-+]?.inf`, `.nan`
///   (each in the spellings `.inf`, `.Inf`, `.INF`)
/// - everything else: a string.
///
/// `yes`, `no`, `on`, `off` are strings, `0777` is the int 777 (YAML 1.1 differs).
pub fn resolve_plain(s: &str) -> Value {
    if is_null(s) {
        return Value::Null;
    }
    if let Some(b) = parse_bool(s) {
        return Value::Bool(b);
    }
    if let Some(i) = parse_int(s) {
        return match i {
            Some(i) => Value::Int(i),
            None => Value::Str(s.to_owned()),
        };
    }
    if let Some(f) = parse_float(s) {
        return Value::Float(f);
    }
    Value::Str(s.to_owned())
}

pub(crate) fn is_null(s: &str) -> bool {
    matches!(s, "" | "~" | "null" | "Null" | "NULL")
}

pub(crate) fn parse_bool(s: &str) -> Option<bool> {
    match s {
        "true" | "True" | "TRUE" => Some(true),
        "false" | "False" | "FALSE" => Some(false),
        _ => None,
    }
}

fn all_digits(s: &str, radix: u32) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_digit(radix))
}

/// `Some(Some(i))`: an int; `Some(None)`: int syntax out of `i64` range;
/// `None`: not int syntax.
pub(crate) fn parse_int(s: &str) -> Option<Option<i64>> {
    if let Some(oct) = s.strip_prefix("0o") {
        return all_digits(oct, 8).then(|| i64::from_str_radix(oct, 8).ok());
    }
    if let Some(hex) = s.strip_prefix("0x") {
        return all_digits(hex, 16).then(|| i64::from_str_radix(hex, 16).ok());
    }
    let digits = s.strip_prefix(['-', '+']).unwrap_or(s);
    // `i64::from_str` accepts a leading `+` and leading zeros, like the schema.
    all_digits(digits, 10).then(|| s.parse::<i64>().ok())
}

pub(crate) fn parse_float(s: &str) -> Option<f64> {
    let unsigned = s.strip_prefix(['-', '+']).unwrap_or(s);
    if matches!(unsigned, ".inf" | ".Inf" | ".INF") {
        return Some(if s.starts_with('-') { f64::NEG_INFINITY } else { f64::INFINITY });
    }
    if matches!(s, ".nan" | ".NaN" | ".NAN") {
        return Some(f64::NAN);
    }
    is_float_syntax(unsigned).then(|| s.parse::<f64>().ok()).flatten()
}

/// `(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?` (no sign).
fn is_float_syntax(s: &str) -> bool {
    let (mantissa, exponent) = match s.find(['e', 'E']) {
        Some(ix) => (&s[..ix], Some(&s[ix + 1..])),
        None => (s, None),
    };
    let mantissa_ok = match mantissa.split_once('.') {
        Some(("", frac)) => all_digits(frac, 10),
        Some((int, frac)) => all_digits(int, 10) && (frac.is_empty() || all_digits(frac, 10)),
        None => all_digits(mantissa, 10),
    };
    let exponent_ok =
        exponent.is_none_or(|e| all_digits(e.strip_prefix(['-', '+']).unwrap_or(e), 10));
    mantissa_ok && exponent_ok
}

/// Apply an explicit core-schema tag (`suffix` after `tag:yaml.org,2002:`)
/// to a scalar. `None` for a suffix that is not one of the scalar core tags;
/// `Some(Err(message))` for a value the tag does not accept.
pub(crate) fn apply_scalar_core_tag(suffix: &str, value: &str) -> Option<Result<Value, String>> {
    let bad = |kind: &str| Err(format!("invalid value for !!{kind}: {value:?}"));
    Some(match suffix {
        "str" => Ok(Value::Str(value.to_owned())),
        "null" => {
            if is_null(value) {
                Ok(Value::Null)
            } else {
                bad("null")
            }
        }
        "bool" => parse_bool(value).map(Value::Bool).map_or_else(|| bad("bool"), Ok),
        "int" => match parse_int(value) {
            Some(Some(i)) => Ok(Value::Int(i)),
            Some(None) => Err(format!("!!int out of range: {value:?}")),
            None => bad("int"),
        },
        "float" => match parse_float(value) {
            Some(f) => Ok(Value::Float(f)),
            // An int literal is a valid float (`!!float 1` is 1.0).
            None => match parse_int(value) {
                Some(_) => value
                    .parse::<f64>()
                    .ok()
                    .or_else(|| int_literal_as_f64(value))
                    .map_or_else(|| bad("float"), |f| Ok(Value::Float(f))),
                None => bad("float"),
            },
        },
        _ => return None,
    })
}

fn int_literal_as_f64(s: &str) -> Option<f64> {
    let (radix, digits) =
        if let Some(oct) = s.strip_prefix("0o") { (8, oct) } else { (16, s.strip_prefix("0x")?) };
    digits
        .chars()
        .try_fold(0f64, |acc, c| Some(acc * f64::from(radix) + f64::from(c.to_digit(radix)?)))
}

/// Whether a YAML 1.1 reader (PyYAML, many others) would give this plain
/// scalar a type other than string: bools (`yes`, `on`, `y`, ...), ints with
/// `_`, octal/binary/sexagesimal ints and floats, timestamps, `<<`, `=`.
/// Errs on the side of `true`: a false positive only adds quotes.
pub(crate) fn is_typed_in_yaml_1_1(s: &str) -> bool {
    const WORDS: &[&str] = &[
        "y", "Y", "yes", "Yes", "YES", "n", "N", "no", "No", "NO", "true", "True", "TRUE", "false",
        "False", "FALSE", "on", "On", "ON", "off", "Off", "OFF", "~", "null", "Null", "NULL", "<<",
        "=",
    ];
    if s.is_empty() || WORDS.contains(&s) {
        return true;
    }
    let unsigned = s.strip_prefix(['-', '+']).unwrap_or(s);
    if matches!(unsigned, ".inf" | ".Inf" | ".INF" | ".nan" | ".NaN" | ".NAN") {
        return true;
    }
    looks_like_1_1_number(unsigned) || looks_like_timestamp(s)
}

/// Ints and floats of YAML 1.1 (signs already stripped), generously:
/// `0b[01_]+`, `0x[0-9a-fA-F_]+`, `[0-9][0-9_]*(:[0-9_]+)*(\.[0-9_]*)?([eE][-+]?[0-9]+)?`,
/// `\.[0-9][0-9_]*([eE][-+]?[0-9]+)?`.
fn looks_like_1_1_number(s: &str) -> bool {
    let underscore_digits =
        |t: &str, radix: u32| !t.is_empty() && t.chars().all(|c| c == '_' || c.is_digit(radix));
    if let Some(bin) = s.strip_prefix("0b") {
        return underscore_digits(bin, 2);
    }
    if let Some(hex) = s.strip_prefix("0x") {
        return underscore_digits(hex, 16);
    }
    let (mantissa, exponent) = match s.find(['e', 'E']) {
        Some(ix) => (&s[..ix], Some(&s[ix + 1..])),
        None => (s, None),
    };
    if let Some(e) = exponent
        && !all_digits(e.strip_prefix(['-', '+']).unwrap_or(e), 10)
    {
        return false;
    }
    let (int_part, frac) = match mantissa.split_once('.') {
        Some((i, f)) => (i, Some(f)),
        None => (mantissa, None),
    };
    if let Some(f) = frac
        && !f.is_empty()
        && !underscore_digits(f, 10)
    {
        return false;
    }
    if int_part.is_empty() {
        // `.5`, `.5e3`: needs a digit after the dot.
        return frac.is_some_and(|f| f.starts_with(|c: char| c.is_ascii_digit()));
    }
    if !int_part.starts_with(|c: char| c.is_ascii_digit()) {
        return false;
    }
    int_part.split(':').all(|part| underscore_digits(part, 10))
}

/// `YYYY-M-D` at the start (the 1.1 timestamp forms all begin with it).
fn looks_like_timestamp(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() < 8 || !b[..4].iter().all(u8::is_ascii_digit) || b[4] != b'-' {
        return false;
    }
    let rest = &s[5..];
    let mut parts = rest.splitn(3, '-');
    let month = parts.next().unwrap_or("");
    let day: String = parts.next().unwrap_or("").chars().take_while(char::is_ascii_digit).collect();
    (1..=2).contains(&month.len()) && all_digits(month, 10) && (1..=2).contains(&day.len())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn r(s: &str) -> Value {
        resolve_plain(s)
    }

    #[test]
    fn core_schema() {
        for s in ["", "~", "null", "Null", "NULL"] {
            assert_eq!(r(s), Value::Null, "{s:?}");
        }
        assert_eq!(r("nULL"), Value::Str("nULL".into()));
        assert_eq!(r("true"), Value::Bool(true));
        assert_eq!(r("FALSE"), Value::Bool(false));
        for s in ["yes", "no", "on", "off", "y", "n", "tRue"] {
            assert_eq!(r(s), Value::Str(s.into()), "{s:?}");
        }
        assert_eq!(r("0"), Value::Int(0));
        assert_eq!(r("-0"), Value::Int(0));
        assert_eq!(r("+12"), Value::Int(12));
        assert_eq!(r("0777"), Value::Int(777));
        assert_eq!(r("0o17"), Value::Int(15));
        assert_eq!(r("0x1F"), Value::Int(31));
        assert_eq!(r("0xff"), Value::Int(255));
        assert_eq!(r("-0x1F"), Value::Str("-0x1F".into()));
        assert_eq!(r("0o8"), Value::Str("0o8".into()));
        assert_eq!(r("1_000"), Value::Str("1_000".into()));
        assert_eq!(r("9223372036854775807"), Value::Int(i64::MAX));
        assert_eq!(r("-9223372036854775808"), Value::Int(i64::MIN));
        assert_eq!(r("9223372036854775808"), Value::Str("9223372036854775808".into()));
        assert_eq!(r("0x8000000000000000"), Value::Str("0x8000000000000000".into()));
        assert_eq!(r("1.5"), Value::Float(1.5));
        assert_eq!(r("-.5"), Value::Float(-0.5));
        assert_eq!(r("1."), Value::Float(1.0));
        assert_eq!(r("1e3"), Value::Float(1000.0));
        assert_eq!(r("1.5E-3"), Value::Float(0.0015));
        assert_eq!(r("+1.0e+2"), Value::Float(100.0));
        assert_eq!(r(".inf"), Value::Float(f64::INFINITY));
        assert_eq!(r("-.Inf"), Value::Float(f64::NEG_INFINITY));
        assert_eq!(r("+.INF"), Value::Float(f64::INFINITY));
        assert!(matches!(r(".NaN"), Value::Float(f) if f.is_nan()));
        for s in [".", "-", "e3", "1e", "1.2.3", "inf", "nan", "-.nan", "1,5", ".e3", "0x", "1 "] {
            assert_eq!(r(s), Value::Str(s.into()), "{s:?}");
        }
    }

    #[test]
    fn core_tags() {
        let t = |tag, v| apply_scalar_core_tag(tag, v).unwrap();
        assert_eq!(t("str", "12"), Ok(Value::Str("12".into())));
        assert_eq!(t("int", "12"), Ok(Value::Int(12)));
        assert_eq!(t("float", "12"), Ok(Value::Float(12.0)));
        assert_eq!(t("float", "0x10"), Ok(Value::Float(16.0)));
        assert_eq!(t("bool", "true"), Ok(Value::Bool(true)));
        assert_eq!(t("null", ""), Ok(Value::Null));
        assert!(t("int", "1.5").is_err());
        assert!(t("int", "99999999999999999999").is_err());
        assert!(t("bool", "yes").is_err());
        assert!(t("null", "x").is_err());
        assert!(t("float", "x").is_err());
        assert!(apply_scalar_core_tag("binary", "x").is_none());
    }

    #[test]
    fn yaml_1_1_typed() {
        for s in [
            "yes",
            "No",
            "on",
            "OFF",
            "y",
            "N",
            "0777",
            "1_000",
            "0b101",
            "0x_1F",
            "12:30",
            "190:20:30.15",
            "1_000.5",
            ".5",
            "1.",
            "2001-12-14",
            "2001-12-14t21:59:43.10-05:00",
            "2001-1-1 1:2:3",
            "<<",
            "=",
            "",
            ".inf",
            "-.NaN",
            "1e3",
        ] {
            assert!(is_typed_in_yaml_1_1(s), "{s:?}");
        }
        for s in ["hello", "1.2.3", "3d", "v1", "0b", "12:30x", "yesno", "-", ".", "1-2-3"] {
            assert!(!is_typed_in_yaml_1_1(s), "{s:?}");
        }
    }
}
