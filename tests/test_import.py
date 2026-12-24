"""Smoke test: the package imports and reports its version."""

from importlib.metadata import entry_points

import configz


def test_package_imports() -> None:
    """The package can be imported and exposes a version string."""
    assert isinstance(configz.__version__, str)


def test_entry_points_load() -> None:
    """Every advertised function is exported."""
    group = entry_points(group="toolreg_functions")
    names = {ep.name for ep in group if ep.value.startswith("configz:") and ep.load()}
    assert "dump_yaml_file" in names
