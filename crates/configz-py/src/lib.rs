//! Python bindings: `configz._configz`.
//!
//! A deliberately small native surface (`load`, `load_file`, `dump` and one
//! exception type); the public API with configz 3's names lives in
//! `python/configz/`.
//!
//! Errors: a Python exception raised inside a callback (`reader`, `render`,
//! `tag_handler`) travels through the core as a [`BoxError`] and is re-raised
//! unchanged. A local file that cannot be read raises the matching `OSError`
//! subclass. Everything else raises [`ConfigzError`] with attributes the
//! Python layer turns into its public exceptions.

use std::str::FromStr;
use std::sync::Arc;

use configz::{
    BoxError, DumpOptions, Error, Format, LocalSource, Location, Mapping, Node, Renderer, Source,
    Span, Value,
};
use pyo3::create_exception;
use pyo3::exceptions::{PyException, PyOSError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};

create_exception!(
    _configz,
    ConfigzError,
    PyException,
    "An error from the native core. Attributes: kind, message, format, location, line, \
     column, snippet, tag, chain."
);

/// Deepest nesting `dump` and `variables` accept (guards against cycles).
const MAX_DEPTH: usize = 512;

// ---------------------------------------------------------------------------
// Callbacks
// ---------------------------------------------------------------------------

/// Local paths and `file://` URLs come from the disk; every other URL goes to
/// the Python `reader` (when there is one).
struct PySource {
    reader: Option<Py<PyAny>>,
}

impl Source for PySource {
    fn read(&self, location: &Location) -> Result<String, BoxError> {
        match &self.reader {
            Some(reader) if location.to_local_path().is_none() => {
                Python::attach(|py| reader.call1(py, (location.as_str(),))?.extract::<String>(py))
                    .map_err(|e| Box::new(e) as BoxError)
            }
            _ => LocalSource.read(location),
        }
    }
}

struct PyRenderer(Py<PyAny>);

impl Renderer for PyRenderer {
    fn render(&self, template: &str) -> Result<String, BoxError> {
        Python::attach(|py| self.0.call1(py, (template,))?.extract::<String>(py))
            .map_err(|e| Box::new(e) as BoxError)
    }
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

/// Attributes of a [`ConfigzError`] besides `kind` and `message`.
#[derive(Default)]
struct ErrorInfo {
    format: Option<Format>,
    span: Option<Span>,
    snippet: Option<String>,
    tag: Option<String>,
    chain: Vec<String>,
}

fn configz_error(py: Python<'_>, kind: &str, message: String, info: ErrorInfo) -> PyErr {
    let err = ConfigzError::new_err(message.clone());
    let value = err.value(py);
    let span = info.span.as_ref();
    let set = || -> PyResult<()> {
        value.setattr("kind", kind)?;
        value.setattr("message", message)?;
        value.setattr("format", info.format.map(Format::name))?;
        value.setattr("location", span.and_then(|s| s.location.as_ref()).map(|l| l.as_str()))?;
        value.setattr("line", span.map(|s| s.start.line))?;
        value.setattr("column", span.map(|s| s.start.column))?;
        value.setattr("snippet", info.snippet.as_deref())?;
        value.setattr("tag", info.tag.as_deref())?;
        value.setattr("chain", info.chain.clone())?;
        Ok(())
    };
    match set() {
        Ok(()) => err,
        Err(e) => e,
    }
}

/// A Python exception carried through the core comes back as it was raised;
/// an I/O error becomes the matching `OSError` subclass. Anything else is
/// handed back.
fn unwrap_host(source: BoxError, location: Option<&Location>) -> Result<PyErr, BoxError> {
    let source = match source.downcast::<PyErr>() {
        Ok(err) => return Ok(*err),
        Err(other) => other,
    };
    let io = source.downcast::<std::io::Error>()?;
    let code = io.raw_os_error().unwrap_or(match io.kind() {
        std::io::ErrorKind::NotFound => 2,
        std::io::ErrorKind::PermissionDenied => 13,
        _ => 0,
    });
    let filename = location.map(|l| l.as_str().to_owned());
    // `OSError(errno, ...)` picks the subclass (FileNotFoundError, ...).
    Ok(PyOSError::new_err((code, io.to_string(), filename)))
}

/// The format of the document an error points at: from its location, else
/// the format the caller asked for.
fn error_format(span: Option<&Span>, fallback: Format) -> Format {
    span.and_then(|s| s.location.as_deref()).and_then(Format::from_location).unwrap_or(fallback)
}

fn located(span: Option<Span>, format: Format) -> ErrorInfo {
    ErrorInfo { format: Some(error_format(span.as_ref(), format)), span, ..Default::default() }
}

fn to_py_err(py: Python<'_>, err: Error, format: Format) -> PyErr {
    match err {
        Error::Syntax { message, span, snippet } => {
            let info = ErrorInfo { snippet, ..located(span, format) };
            configz_error(py, "syntax", message, info)
        }
        Error::Read { location, source } => match unwrap_host(source, Some(&location)) {
            Ok(err) => err,
            Err(source) => {
                let message = format!("cannot read {location}: {source}");
                PyOSError::new_err((0, message, location.as_str().to_owned()))
            }
        },
        Error::Tag { tag, message, span } => {
            let info = ErrorInfo { tag: Some(tag), ..located(span, format) };
            configz_error(py, "tag", message, info)
        }
        Error::Render { span, source } => match unwrap_host(source, None) {
            Ok(err) => err,
            Err(source) => {
                let message = format!("template error: {source}");
                configz_error(py, "render", message, located(span, format))
            }
        },
        Error::Cycle { chain } => {
            let chain: Vec<String> = chain.iter().map(|l| l.as_str().to_owned()).collect();
            let message = format!("cycle: {}", chain.join(" -> "));
            let info = ErrorInfo { format: Some(format), chain, ..Default::default() };
            configz_error(py, "cycle", message, info)
        }
        Error::Dump(message) => {
            let info = ErrorInfo { format: Some(format), ..Default::default() };
            configz_error(py, "dump", message, info)
        }
        Error::Host(source) => match unwrap_host(source, None) {
            Ok(err) => err,
            Err(source) => configz_error(py, "host", source.to_string(), ErrorInfo::default()),
        },
    }
}

fn parse_format(name: &str) -> PyResult<Format> {
    Format::from_str(name).map_err(|_| PyValueError::new_err(format!("Unsupported format: {name}")))
}

// ---------------------------------------------------------------------------
// Node -> Python
// ---------------------------------------------------------------------------

struct ToPython<'py> {
    py: Python<'py>,
    tag_handler: Option<Bound<'py, PyAny>>,
    not_implemented: Bound<'py, PyAny>,
    format: Format,
}

impl<'py> ToPython<'py> {
    fn value(&self, node: Node) -> PyResult<Bound<'py, PyAny>> {
        let Node { value, tag, span } = node;
        let plain = match value {
            Value::Seq(items) => {
                let list = PyList::empty(self.py);
                for item in items {
                    list.append(self.value(item)?)?;
                }
                list.into_any()
            }
            Value::Map(map) => {
                let dict = PyDict::new(self.py);
                for (k, v) in map {
                    let k = self.key(k)?;
                    dict.set_item(k, self.value(v)?)?;
                }
                dict.into_any()
            }
            scalar => self.scalar(scalar)?,
        };
        self.tagged(plain, tag, span)
    }

    /// Keys must be hashable: a sequence becomes a tuple, a mapping fails.
    fn key(&self, node: Node) -> PyResult<Bound<'py, PyAny>> {
        let Node { value, tag, span } = node;
        let plain = match value {
            Value::Seq(items) => {
                let items = items.into_iter().map(|i| self.key(i)).collect::<PyResult<Vec<_>>>()?;
                PyTuple::new(self.py, items)?.into_any()
            }
            Value::Map(_) => {
                let message = "found an unhashable mapping key (a mapping cannot be a key)";
                return Err(configz_error(
                    self.py,
                    "syntax",
                    message.into(),
                    located(span, self.format),
                ));
            }
            scalar => self.scalar(scalar)?,
        };
        self.tagged(plain, tag, span)
    }

    fn scalar(&self, value: Value) -> PyResult<Bound<'py, PyAny>> {
        let py = self.py;
        Ok(match value {
            Value::Null => py.None().into_bound(py),
            Value::Bool(b) => PyBool::new(py, b).to_owned().into_any(),
            Value::Int(i) => i.into_pyobject(py)?.into_any(),
            Value::Float(f) => PyFloat::new(py, f).into_any(),
            Value::Str(s) => PyString::new(py, &s).into_any(),
            Value::Seq(_) | Value::Map(_) => unreachable!("collections are handled by the caller"),
        })
    }

    /// Hand a tagged value to the tag handler. `NotImplemented` (or no
    /// handler) means nobody knows the tag.
    fn tagged(
        &self,
        plain: Bound<'py, PyAny>,
        tag: Option<String>,
        span: Option<Span>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let Some(tag) = tag else { return Ok(plain) };
        if let Some(handler) = &self.tag_handler {
            let out = handler.call1((tag.as_str(), plain))?;
            if !out.is(&self.not_implemented) {
                return Ok(out);
            }
        }
        let message = format!("could not determine a constructor for the tag '{tag}'");
        let info = ErrorInfo { tag: Some(tag), ..located(span, self.format) };
        Err(configz_error(self.py, "tag", message, info))
    }
}

// ---------------------------------------------------------------------------
// Python -> Node
// ---------------------------------------------------------------------------

fn type_name(obj: &Bound<'_, PyAny>) -> String {
    obj.get_type().qualname().map(|n| n.to_string()).unwrap_or_else(|_| "?".into())
}

/// Plain data only: dict, list, tuple, str, int, float, bool, None.
fn to_node(obj: &Bound<'_, PyAny>, depth: usize) -> Result<Node, String> {
    if depth > MAX_DEPTH {
        return Err(format!("nested deeper than {MAX_DEPTH} levels (a recursive structure?)"));
    }
    if obj.is_none() {
        return Ok(Node::null());
    }
    if let Ok(b) = obj.cast::<PyBool>() {
        return Ok(Node::new(Value::Bool(b.is_true())));
    }
    if obj.is_instance_of::<PyInt>() {
        return obj
            .extract::<i64>()
            .map(|i| Node::new(Value::Int(i)))
            .map_err(|_| format!("integer {obj} does not fit into 64 bits"));
    }
    if let Ok(f) = obj.cast::<PyFloat>() {
        return Ok(Node::new(Value::Float(f.value())));
    }
    if let Ok(s) = obj.cast::<PyString>() {
        return s.to_str().map(Node::str).map_err(|e| e.to_string());
    }
    if let Ok(dict) = obj.cast::<PyDict>() {
        let mut map = Mapping::new();
        for (k, v) in dict.iter() {
            map.insert(to_node(&k, depth + 1)?, to_node(&v, depth + 1)?);
        }
        return Ok(Node::new(Value::Map(map)));
    }
    if let Ok(list) = obj.cast::<PyList>() {
        let items = list.iter().map(|i| to_node(&i, depth + 1)).collect::<Result<_, _>>()?;
        return Ok(Node::new(Value::Seq(items)));
    }
    if let Ok(tuple) = obj.cast::<PyTuple>() {
        let items = tuple.iter().map(|i| to_node(&i, depth + 1)).collect::<Result<_, _>>()?;
        return Ok(Node::new(Value::Seq(items)));
    }
    Err(format!("cannot represent an object of type {}", type_name(obj)))
}

// ---------------------------------------------------------------------------
// Functions
// ---------------------------------------------------------------------------

/// The keyword options `load` and `load_file` share.
struct Options<'py> {
    env: bool,
    include: bool,
    include_base: Option<String>,
    variables: Option<Bound<'py, PyAny>>,
    render: Option<Py<PyAny>>,
    render_strings: bool,
    render_keys: bool,
    inherit: bool,
    inherit_from: Vec<String>,
    expand_env: bool,
    reader: Option<Py<PyAny>>,
}

impl Options<'_> {
    fn loader(self) -> PyResult<configz::Loader> {
        let variables = match &self.variables {
            Some(v) if !v.is_none() => {
                if !v.is_instance_of::<PyDict>() {
                    let msg = format!("variables must be a dict, got {}", type_name(v));
                    return Err(PyTypeError::new_err(msg));
                }
                let node =
                    to_node(v, 0).map_err(|e| PyTypeError::new_err(format!("variables: {e}")))?;
                Some(node)
            }
            _ => None,
        };
        let mut loader = configz::Loader::new()
            .source(PySource { reader: self.reader })
            .env(self.env)
            .include(self.include)
            .include_base(self.include_base.map(Location::new))
            .variables(variables)
            .inherit(self.inherit)
            .inherit_from(self.inherit_from)
            .expand_env(self.expand_env);
        if let Some(render) = self.render {
            loader = loader.renderer(
                Arc::new(PyRenderer(render)),
                self.render_strings,
                self.render_keys,
            );
        }
        Ok(loader)
    }
}

fn convert<'py>(
    py: Python<'py>,
    result: Result<Node, Error>,
    format: Format,
    tag_handler: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let node = result.map_err(|e| to_py_err(py, e, format))?;
    let tag_handler = tag_handler.filter(|h| !h.is_none());
    let not_implemented = py.NotImplemented().into_bound(py);
    ToPython { py, tag_handler, not_implemented, format }.value(node)
}

/// Load `text` in `format` and return plain Python data.
#[pyfunction]
#[pyo3(signature = (
    text, format = "yaml", *, location = None, env = true, include = true, include_base = None,
    variables = None, render = None, render_strings = false, render_keys = false,
    inherit = false, inherit_from = Vec::new(), expand_env = false, reader = None,
    tag_handler = None,
))]
#[allow(clippy::too_many_arguments)]
fn load<'py>(
    py: Python<'py>,
    text: String,
    format: &str,
    location: Option<String>,
    env: bool,
    include: bool,
    include_base: Option<String>,
    variables: Option<Bound<'py, PyAny>>,
    render: Option<Py<PyAny>>,
    render_strings: bool,
    render_keys: bool,
    inherit: bool,
    inherit_from: Vec<String>,
    expand_env: bool,
    reader: Option<Py<PyAny>>,
    tag_handler: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let fmt = parse_format(format)?;
    let loader = Options {
        env,
        include,
        include_base,
        variables,
        render,
        render_strings,
        render_keys,
        inherit,
        inherit_from,
        expand_env,
        reader,
    }
    .loader()?;
    let location = location.map(Location::new);
    let result = py.detach(move || loader.load_str(&text, fmt, location));
    convert(py, result, fmt, tag_handler)
}

/// Read `location` (a path or URL) and load it. `format`: `None` picks it
/// from the extension (YAML if unknown).
#[pyfunction]
#[pyo3(signature = (
    location, format = None, *, env = true, include = true, include_base = None,
    variables = None, render = None, render_strings = false, render_keys = false,
    inherit = false, inherit_from = Vec::new(), expand_env = false, reader = None,
    tag_handler = None,
))]
#[allow(clippy::too_many_arguments)]
fn load_file<'py>(
    py: Python<'py>,
    location: String,
    format: Option<&str>,
    env: bool,
    include: bool,
    include_base: Option<String>,
    variables: Option<Bound<'py, PyAny>>,
    render: Option<Py<PyAny>>,
    render_strings: bool,
    render_keys: bool,
    inherit: bool,
    inherit_from: Vec<String>,
    expand_env: bool,
    reader: Option<Py<PyAny>>,
    tag_handler: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let location = Location::new(location);
    let fmt = match format {
        Some(name) => parse_format(name)?,
        None => Format::from_location(&location).unwrap_or(Format::Yaml),
    };
    let loader = Options {
        env,
        include,
        include_base,
        variables,
        render,
        render_strings,
        render_keys,
        inherit,
        inherit_from,
        expand_env,
        reader,
    }
    .loader()?;
    let result = py.detach(move || loader.load_file(location, Some(fmt)));
    convert(py, result, fmt, tag_handler)
}

/// Write plain Python data (dict, list, tuple, str, int, float, bool, None)
/// in `format`.
#[pyfunction]
#[pyo3(signature = (
    obj, format = "yaml", *, indent = None, sort_keys = false, flow_style = false,
    allow_unicode = true,
))]
fn dump(
    py: Python<'_>,
    obj: &Bound<'_, PyAny>,
    format: &str,
    indent: Option<usize>,
    sort_keys: bool,
    flow_style: bool,
    allow_unicode: bool,
) -> PyResult<String> {
    let fmt = parse_format(format)?;
    let node = to_node(obj, 0).map_err(|message| {
        let info = ErrorInfo { format: Some(fmt), ..Default::default() };
        configz_error(py, "dump", message, info)
    })?;
    let options = DumpOptions { indent, sort_keys, flow_style, allow_unicode };
    py.detach(move || fmt.dump(&node, &options)).map_err(|e| to_py_err(py, e, fmt))
}

#[pymodule]
fn _configz(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(load, m)?)?;
    m.add_function(wrap_pyfunction!(load_file, m)?)?;
    m.add_function(wrap_pyfunction!(dump, m)?)?;
    m.add("ConfigzError", m.py().get_type::<ConfigzError>())?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
