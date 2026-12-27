"""Helpers for the names and the content of files."""

import codecs
from typing import TYPE_CHECKING

from configz import consts


if TYPE_CHECKING:
    from upath import UPath


ENV_SUFFIX = ".env"


def get_format_suffix(path: UPath) -> str:
    """Return the lower-case suffix which tells the format of a file.

    `.env` files are often called just that, or `.env.local`.
    """
    name, suffix = path.name.lower(), path.suffix.lower()
    is_env = name == ENV_SUFFIX or name.startswith(f"{ENV_SUFFIX}.")
    return ENV_SUFFIX if is_env and suffix not in consts.FORMAT_MAPPING else suffix


def remove_byte_order_mark(text: str | bytes) -> str | bytes:
    """Remove the mark that some Windows programs put at the start of a file."""
    if isinstance(text, bytes):
        return text.removeprefix(codecs.BOM_UTF8)
    return text.removeprefix("\ufeff")
