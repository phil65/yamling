//! Where a document lives: a local path or a URL, kept as a string.
//!
//! The core never touches a filesystem directly; it only joins locations
//! (for `!include` and `INHERIT`) and hands them to a [`crate::Source`].

use std::fmt;
use std::path::Path;

#[derive(Clone, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct Location(String);

impl Location {
    pub fn new(s: impl Into<String>) -> Self {
        Self(s.into())
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }

    /// `scheme://...` (any scheme, including `file://`).
    pub fn is_url(&self) -> bool {
        scheme_len(&self.0).is_some()
    }

    pub fn is_absolute(&self) -> bool {
        self.is_url() || is_absolute_path(&self.0)
    }

    /// The containing directory. For a URL the scheme and authority are kept.
    pub fn parent(&self) -> Location {
        if self.0 == "/" {
            return self.clone();
        }
        let s = self.0.trim_end_matches('/');
        let floor = root_len(s).min(s.len());
        // `/a` -> `/`, `s3://bucket/a` -> `s3://bucket`, `a.yaml` -> ``
        match s[floor..].rfind('/') {
            Some(ix) => Location(s[..floor + ix].to_string()),
            None => Location(s[..floor].to_string()),
        }
    }

    /// Resolve `rel` against this location treated as a **directory**.
    /// Absolute paths and URLs in `rel` are returned unchanged; `.` and `..`
    /// segments are normalised.
    pub fn join(&self, rel: &str) -> Location {
        let rel_loc = Location::new(rel);
        if rel_loc.is_absolute() {
            return rel_loc.normalized();
        }
        if self.0.is_empty() || self.0 == "." {
            return rel_loc.normalized();
        }
        let base = self.0.trim_end_matches('/');
        Location(format!("{base}/{rel}")).normalized()
    }

    /// Resolve `rel` against the directory that contains this file.
    pub fn join_sibling(&self, rel: &str) -> Location {
        self.parent().join(rel)
    }

    /// Collapse `.` and `..` segments below the root (scheme/authority or `/`).
    pub fn normalized(&self) -> Location {
        let s = &self.0;
        let floor = root_len(s);
        let (root, rest) = s.split_at(floor);
        let mut out: Vec<&str> = Vec::new();
        for seg in rest.split('/') {
            match seg {
                "" | "." => {}
                ".." => {
                    if out.last().is_some_and(|l| *l != "..") {
                        out.pop();
                    } else if root.is_empty() {
                        out.push("..");
                    }
                }
                other => out.push(other),
            }
        }
        let joined = out.join("/");
        if root.is_empty() {
            Location(if joined.is_empty() { ".".into() } else { joined })
        } else if root.ends_with('/') || joined.is_empty() {
            Location(format!("{root}{joined}"))
        } else {
            Location(format!("{root}/{joined}"))
        }
    }

    /// The local path for plain paths and `file://` URLs.
    pub fn to_local_path(&self) -> Option<&Path> {
        if let Some(rest) = self.0.strip_prefix("file://") {
            return Some(Path::new(rest));
        }
        (!self.is_url()).then(|| Path::new(&self.0))
    }

    pub fn extension(&self) -> Option<&str> {
        let name = self.0.rsplit('/').next()?;
        let (stem, ext) = name.rsplit_once('.')?;
        (!stem.is_empty()).then_some(ext)
    }
}

impl fmt::Display for Location {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl From<&str> for Location {
    fn from(s: &str) -> Self {
        Self::new(s)
    }
}

impl From<String> for Location {
    fn from(s: String) -> Self {
        Self(s)
    }
}

impl From<&Path> for Location {
    fn from(p: &Path) -> Self {
        Self(p.to_string_lossy().replace('\\', "/"))
    }
}

/// Length of `scheme://`, if the string starts with one.
fn scheme_len(s: &str) -> Option<usize> {
    let ix = s.find("://")?;
    let scheme = &s[..ix];
    let valid = !scheme.is_empty()
        && scheme.len() > 1 // `C://` is not a scheme
        && scheme.chars().next().is_some_and(|c| c.is_ascii_alphabetic())
        && scheme.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
    valid.then_some(ix + 3)
}

fn is_absolute_path(s: &str) -> bool {
    s.starts_with('/') || {
        let b = s.as_bytes();
        b.len() >= 3
            && b[0].is_ascii_alphabetic()
            && b[1] == b':'
            && (b[2] == b'/' || b[2] == b'\\')
    }
}

/// Bytes that belong to the root and are never removed by `..`:
/// `scheme://authority`, `file://` + `/`, a leading `/`, or `C:/`.
fn root_len(s: &str) -> usize {
    if let Some(n) = scheme_len(s) {
        if s[..n].eq_ignore_ascii_case("file://") {
            return n + usize::from(s[n..].starts_with('/'));
        }
        return n + s[n..].find('/').unwrap_or(s.len() - n);
    }
    if s.starts_with('/') {
        return 1;
    }
    if is_absolute_path(s) {
        return 3;
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn join_and_parent() {
        let f = Location::new("/etc/app/config.yaml");
        assert_eq!(f.parent().as_str(), "/etc/app");
        assert_eq!(f.join_sibling("base.yaml").as_str(), "/etc/app/base.yaml");
        assert_eq!(f.join_sibling("../x.yaml").as_str(), "/etc/x.yaml");
        assert_eq!(f.join_sibling("/abs.yaml").as_str(), "/abs.yaml");
        assert_eq!(Location::new("/a").parent().as_str(), "/");
        assert_eq!(Location::new("config.yaml").parent().as_str(), "");
        assert_eq!(Location::new("config.yaml").join_sibling("b.yaml").as_str(), "b.yaml");
        assert_eq!(Location::new("sub/c.yaml").join_sibling("../b.yaml").as_str(), "b.yaml");
        assert_eq!(Location::new("c.yaml").join_sibling("../b.yaml").as_str(), "../b.yaml");
    }

    #[test]
    fn urls() {
        let u = Location::new("s3://bucket/dir/a.yaml");
        assert!(u.is_url());
        assert_eq!(u.parent().as_str(), "s3://bucket/dir");
        assert_eq!(u.join_sibling("../../b.yaml").as_str(), "s3://bucket/b.yaml");
        assert_eq!(u.join_sibling("https://x.org/c.yaml").as_str(), "https://x.org/c.yaml");
        let f = Location::new("file:///tmp/a.yaml");
        assert_eq!(f.join_sibling("b.yaml").as_str(), "file:///tmp/b.yaml");
        assert_eq!(f.to_local_path(), Some(Path::new("/tmp/a.yaml")));
        assert_eq!(Location::new("memory://root/a.yml").extension(), Some("yml"));
        assert_eq!(Location::new("C:/x/a.yaml").parent().as_str(), "C:/x");
    }
}
