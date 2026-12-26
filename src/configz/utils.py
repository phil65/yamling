"""Utility functions."""

import errno
import os
from pathlib import Path
import stat
import tempfile
from typing import TYPE_CHECKING, cast


if TYPE_CHECKING:
    from upath import UPath


# Errors of files that can be written, but not replaced. Others, such as a full disk,
# would hit a write in place, too, and leave a truncated file.
_NOT_REPLACEABLE = {
    errno.EACCES,
    errno.EPERM,
    errno.EROFS,
    errno.EBUSY,
    errno.EXDEV,
    errno.ENOSYS,
    errno.EOPNOTSUPP,
}


def create_subclass[T: type](base_cls: T) -> T:
    """Create a subclass of the given base class to avoid modifying original classes.

    Args:
        base_cls: Base class to inherit from

    Returns:
        New subclass of the base class
    """
    return cast("T", type("SubClass", (base_cls,), {}))


def write_config(path: UPath, text: str) -> None:
    """Replace an existing local file only after writing its complete contents.

    A file that can't be replaced without losing its owner or its hard links,
    or not at all, is written in place.
    """
    data = text.replace("\n", os.linesep).encode("utf-8")
    if path.protocol not in ("", "file", "local") or not path.is_file():
        path.write_bytes(data)
        return

    target = Path(path.path).resolve()
    if not os.access(target, os.W_OK, effective_ids=os.access in os.supports_effective_ids):
        raise PermissionError(target)
    if target.stat().st_nlink > 1 or not _replace(target, data):
        target.write_bytes(data)


def _replace(target: Path, data: bytes) -> bool:
    """Replace the file through a temporary one, return whether that was possible."""
    try:
        stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)  # noqa: SIM115
    except OSError as exc:  # The file may be changed, but its folder may not
        if exc.errno in _NOT_REPLACEABLE:
            return False
        raise
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        try:
            old, new = target.stat(), temporary.stat()
            if (old.st_uid, old.st_gid) != (new.st_uid, new.st_gid):
                os.chown(temporary, old.st_uid, old.st_gid)
            temporary.chmod(stat.S_IMODE(old.st_mode))
            temporary.replace(target)
        except OSError as exc:  # Such as a file that is mounted on its own into a container
            if exc.errno in _NOT_REPLACEABLE:
                return False
            raise
        return True
    finally:
        temporary.unlink(missing_ok=True)
