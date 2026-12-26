"""Utility functions."""

import os
from pathlib import Path
import stat
import tempfile
from typing import TYPE_CHECKING, cast


if TYPE_CHECKING:
    from upath import UPath


def create_subclass[T: type](base_cls: T) -> T:
    """Create a subclass of the given base class to avoid modifying original classes.

    Args:
        base_cls: Base class to inherit from

    Returns:
        New subclass of the base class
    """
    return cast("T", type("SubClass", (base_cls,), {}))


def write_config(path: UPath, text: str) -> None:
    """Replace an existing local file only after writing its complete contents."""
    data = text.encode("utf-8")
    if path.protocol not in ("", "file", "local") or not path.is_file():
        path.write_bytes(data)
        return

    target = Path(path.path).resolve()
    if not os.access(target, os.W_OK):
        raise PermissionError(target)
    mode = stat.S_IMODE(target.stat().st_mode)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.chmod(mode)
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
