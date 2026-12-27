"""Command-line entry point: ``python -m pdf2md input.pdf [-o output.md]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .convert import Options, convert_pdf


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pdf2md", description="Convert a PDF to Markdown.")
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
        "--page-markers", action="store_true", help="insert <!-- page N --> comments"
    )
    args = parser.parse_args(argv)

    opts = Options(
        table_strategy=args.tables,
        footnote_zone=args.footnote_zone,
        strip_margins=not args.keep_margins,
        page_markers=args.page_markers,
        strip_contents=not args.keep_contents,
    )
    try:
        markdown = convert_pdf(args.input, opts)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(markdown, encoding="utf-8")
    else:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
