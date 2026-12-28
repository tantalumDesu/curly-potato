"""Command-line entry point: ``python -m pdf2md input.pdf [-o output.md]``."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

from . import __version__
from .convert import Options, convert_pdf


def _same_path(first: Path, second: Path) -> bool:
    """True when two paths name the same file, resolving links where possible."""
    if first.exists() and second.exists():
        try:
            if os.path.samefile(first, second):
                return True
        except OSError:
            pass
    try:
        return first.resolve() == second.resolve()
    except (OSError, RuntimeError):
        return str(first) == str(second)


def _write_output(path: Path, markdown: str) -> None:
    """Write ``markdown`` to ``path`` atomically.

    The text goes to a temporary file in the same directory and is renamed
    over the destination, so a failed or interrupted write can never leave a
    truncated Markdown file behind or destroy the previous version.
    """
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(markdown)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp_name)
        raise


def _configure_stdout() -> None:
    """Write UTF-8 to stdout whatever the locale says.

    Book output regularly carries characters outside the Windows ANSI code
    pages (the sample booklet prints one), and with output redirected to a
    file, Python encodes stdout with the locale encoding — so writing would
    raise UnicodeEncodeError midway through the document, leaving a truncated
    file. The Markdown itself is UTF-8 text, so say so explicitly.
    """
    out = sys.stdout
    encoding = (getattr(out, "encoding", "") or "").lower().replace("-", "")
    if encoding not in ("utf8", "") and hasattr(out, "reconfigure"):
        out.reconfigure(encoding="utf-8", errors="replace")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pdf2md", description="Convert a PDF to Markdown.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("input", type=Path, help="PDF file to convert")
    parser.add_argument("-o", "--output", type=Path, help="output .md file (default: stdout)")
    parser.add_argument(
        "--tables",
        choices=["auto", "lines", "text", "none"],
        default="auto",
        help="table detection: 'lines' for ruled tables, 'text' for borderless tables, "
        "'auto' tries both (default), 'none' keeps tables as plain text",
    )
    parser.add_argument(
        "--footnote-zone",
        type=float,
        default=0.5,
        help="fraction of page height below which small-font lines may be footnotes (default 0.5)",
    )
    parser.add_argument(
        "--keep-margins", action="store_true", help="keep running headers and footers"
    )
    parser.add_argument(
        "--keep-contents", action="store_true", help="keep table-of-contents and index blocks"
    )
    parser.add_argument(
        "--keep-front-matter",
        action="store_true",
        help="keep cover, designer-credit and legal/address pages",
    )
    parser.add_argument(
        "--page-markers", action="store_true", help="insert <!-- page N --> comments"
    )
    parser.add_argument(
        "--no-sectioned-tables",
        action="store_true",
        help="do not read section-headed reference tables (stat-style matrices are unaffected)",
    )
    parser.add_argument(
        "--no-matrix-tables",
        action="store_true",
        help="do not read stat-style matrix tables (section-headed tables are unaffected)",
    )
    parser.add_argument(
        "--no-strip-tables",
        action="store_true",
        help="do not read roll tables whose entries snake across page strips",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        metavar="N",
        help="worker processes for page extraction (default: auto — CPU count for "
        "documents of 8+ pages, otherwise serial; 1 forces serial)",
    )
    args = parser.parse_args(argv)
    _configure_stdout()

    try:
        opts = Options(
            table_strategy=args.tables,
            footnote_zone=args.footnote_zone,
            strip_margins=not args.keep_margins,
            page_markers=args.page_markers,
            strip_contents=not args.keep_contents,
            strip_front_matter=not args.keep_front_matter,
            sectioned_tables=not args.no_sectioned_tables,
            matrix_tables=not args.no_matrix_tables,
            strip_tables=not args.no_strip_tables,
            workers=args.workers,
        )
        if args.output and _same_path(args.input, args.output):
            raise ValueError("output path must be different from the input PDF")
        markdown = convert_pdf(args.input, opts)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            _write_output(args.output, markdown)
        else:
            sys.stdout.write(markdown)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
