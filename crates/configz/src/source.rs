//! Extension points the host provides: reading locations and rendering
//! template strings.

use crate::error::BoxError;
use crate::location::Location;

/// Reads the text behind a location. The only filesystem access the core
/// needs: `!include`, `INHERIT` and `load_file` all go through it.
pub trait Source: Send + Sync {
    fn read(&self, location: &Location) -> Result<String, BoxError>;
}

/// Plain paths and `file://` URLs from the local disk; other URLs fail.
#[derive(Clone, Copy, Debug, Default)]
pub struct LocalSource;

impl Source for LocalSource {
    fn read(&self, location: &Location) -> Result<String, BoxError> {
        let path = location
            .to_local_path()
            .ok_or_else(|| format!("no source configured for {location}"))?;
        Ok(std::fs::read_to_string(path)?)
    }
}

impl<F> Source for F
where
    F: Fn(&Location) -> Result<String, BoxError> + Send + Sync,
{
    fn read(&self, location: &Location) -> Result<String, BoxError> {
        self(location)
    }
}

/// Renders one template string (used for every string value when string
/// resolution is on, and for mapping keys when key resolution is on).
pub trait Renderer: Send + Sync {
    fn render(&self, template: &str) -> Result<String, BoxError>;
}

impl<F> Renderer for F
where
    F: Fn(&str) -> Result<String, BoxError> + Send + Sync,
{
    fn render(&self, template: &str) -> Result<String, BoxError> {
        self(template)
    }
}

/// A [`Renderer`] backed by a MiniJinja environment and a fixed context.
#[cfg(feature = "minijinja")]
pub struct MiniJinjaRenderer {
    env: minijinja::Environment<'static>,
    context: minijinja::Value,
}

#[cfg(feature = "minijinja")]
impl MiniJinjaRenderer {
    pub fn new(env: minijinja::Environment<'static>, context: minijinja::Value) -> Self {
        Self { env, context }
    }
}

#[cfg(feature = "minijinja")]
impl Renderer for MiniJinjaRenderer {
    fn render(&self, template: &str) -> Result<String, BoxError> {
        Ok(self.env.render_str(template, &self.context)?)
    }
}
