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
    try:
        stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)  # noqa: SIM115
    except PermissionError:  # The file may be changed, but its folder may not
        target.write_bytes(data)
        return
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        temporary.chmod(stat.S_IMODE(target.stat().st_mode))
        try:
            temporary.replace(target)
        except OSError:  # Such as a file that is mounted on its own into a container
            target.write_bytes(data)
    finally:
        temporary.unlink(missing_ok=True)
