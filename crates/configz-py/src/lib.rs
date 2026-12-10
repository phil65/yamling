//! Python bindings: `configz._configz`. TODO: see PLAN.md (round 2).

use pyo3::prelude::*;

#[pymodule]
fn _configz(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
