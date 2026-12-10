"""Exceptions raised by configz."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    import os

    from rich.console import Console

    from configz._configz import ConfigzError


class ParsingError(Exception):
    """Common base for all errors while loading a document.

    Attributes:
        message: The bare message, without the position.
        doc_path: Path or URL of the document the error is about, if known.
        line: 1-based line of the error, if known.
        column: 1-based column of the error, if known.
        snippet: The offending lines with a caret under the column, ready to print.
        original_error: The underlying exception, if there is one.
    """

    format_name: ClassVar[str] = "Parse"

    def __init__(
        self,
        message: str,
        original_error: BaseException | None = None,
        *,
        doc_path: str | os.PathLike[str] | None = None,
        line: int | None = None,
        column: int | None = None,
        snippet: str | None = None,
        source_content: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.original_error = original_error
        self.doc_path = doc_path
        self.line = line
        self.column = column
        self.snippet = snippet
        self.source_content = source_content

    @property
    def source_path(self) -> str | os.PathLike[str] | None:
        """Alias of `doc_path` (the name configz 3's JSON/TOML errors used)."""
        return self.doc_path

    @property
    def position(self) -> str:
        """`path:line:column` (parts that are unknown are left out)."""
        out = str(self.doc_path) if self.doc_path else "<string>"
        if self.line is not None:
            out += f":{self.line}"
            if self.column is not None:
                out += f":{self.column}"
        return out

    def __str__(self) -> str:
        if self.line is None:
            return self.message
        return f"{self.message} (at {self.position})"

    def _snippet(self, context_lines: int) -> str | None:
        if self.snippet:
            return self.snippet.rstrip("\n")
        if not self.source_content or self.line is None:
            return None
        lines = self.source_content.splitlines()
        first = max(1, self.line - context_lines)
        last = min(len(lines), self.line + context_lines)
        width = len(str(last))
        out = []
        for n in range(first, last + 1):
            out.append(f"{n:>{width}} | {lines[n - 1]}")
            if n == self.line and self.column is not None:
                out.append(f"{'':>{width}} | {' ' * (self.column - 1)}^")
        return "\n".join(out)

    def format(self, context_lines: int = 2, use_color: bool = True) -> str:
        """The error with its position and the offending lines.

        With `use_color` and `rich` installed the text carries ANSI colors;
        otherwise it is plain.
        """
        if use_color:
            try:
                from rich.console import Console
            except ImportError:
                pass
            else:
                from io import StringIO

                buffer = StringIO()
                self._render_rich(
                    Console(file=buffer, force_terminal=True, width=120), context_lines
                )
                return buffer.getvalue()
        parts = [f"{self.format_name} Error at {self.position}", f"  {self.message}"]
        if snippet := self._snippet(context_lines):
            parts.extend(["", snippet])
        return "\n".join(parts)

    def render(self, context_lines: int = 2) -> None:
        """Print the error to stderr (with `rich` if it is installed)."""
        try:
            from rich.console import Console
        except ImportError:
            print(self.format(context_lines, use_color=False), file=sys.stderr)
        else:
            self._render_rich(Console(stderr=True), context_lines)

    def _render_rich(self, console: Console, context_lines: int) -> None:
        from rich.text import Text

        console.print(Text(f"{self.format_name} Error", style="bold bright_red"))
        console.print(Text("  --> ", style="bright_blue") + Text(self.position))
        if snippet := self._snippet(context_lines):
            for line in snippet.splitlines():
                number, sep, rest = line.partition(" | ")
                if sep and rest.strip() == "^":
                    console.print(
                        Text(number + sep, style="bright_blue") + Text(rest, style="bright_red")
                    )
                elif sep:
                    console.print(Text(number + sep, style="bright_blue") + Text(rest))
                else:
                    console.print(Text(line))
        console.print(Text("  " + self.message, style="bright_red"))


class YAMLError(ParsingError):
    """A YAML document is invalid, or a tag in it could not be constructed."""

    format_name = "YAML"


class JsonLoadError(ParsingError):
    """A JSON document is invalid."""

    format_name = "JSON Parse"


class TomlLoadError(ParsingError):
    """A TOML document is invalid."""

    format_name = "TOML Parse"


class CycleError(ParsingError, RecursionError):
    """`!include` or `INHERIT` reached a document that is already being loaded.

    Also a `RecursionError`, which is what configz 3 raised in that case.

    Attributes:
        chain: The locations that form the cycle, the repeated one last.
    """

    def __init__(self, message: str, chain: list[str] | None = None) -> None:
        super().__init__(message)
        self.chain = chain or []


class DumpingError(Exception):
    """Common exception for all dumping errors in configz."""

    def __init__(self, message: str, original_error: BaseException | None = None) -> None:
        super().__init__(message)
        self.original_error = original_error


class JsonDumpError(DumpingError):
    """Data cannot be written as JSON."""


class TomlDumpError(DumpingError):
    """Data cannot be written as TOML."""


_LOAD_ERRORS: dict[str | None, type[ParsingError]] = {
    "yaml": YAMLError,
    "json": JsonLoadError,
    "toml": TomlLoadError,
}
_DUMP_ERRORS: dict[str | None, type[DumpingError]] = {
    "json": JsonDumpError,
    "toml": TomlDumpError,
}


def translate(
    error: ConfigzError,
    doc_path: str | os.PathLike[str] | None = None,
    source_content: str | None = None,
) -> Exception:
    """Turn the native error into the public exception to raise.

    `doc_path` / `source_content` describe the top-level document; they are used
    when the error does not name a document of its own.
    """
    kind = error.kind
    if kind == "dump":
        return _DUMP_ERRORS.get(error.format, DumpingError)(error.message)
    if kind == "cycle":
        return CycleError(error.message, list(error.chain))
    if kind == "tag" and error.tag == "INHERIT":
        return TypeError(str(error))
    if kind in {"syntax", "tag"}:
        cls = _LOAD_ERRORS.get(error.format, ParsingError)
    else:
        cls = ParsingError
    own_document = error.location is not None
    return cls(
        error.message,
        doc_path=error.location if own_document else doc_path,
        line=error.line,
        column=error.column,
        snippet=error.snippet,
        source_content=None if own_document else source_content,
    )
