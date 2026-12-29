"""Convert a list of PDFs into a directory of .md files (corpus builds).

The list file holds one PDF filename per line, relative to ``--pdf-dir``.
Blank lines are skipped. Output filenames reuse the PDF stem with a ``.md``
extension. This is the batch driver behind the corpus audits: convert the
same list twice (old code and new code, each with ``--page-markers``) and
compare the corpora with the other tools in this directory.

Usage:
    python tools/convert_list.py LISTFILE OUTDIR [--page-markers] [--pdf-dir DIR]
"""
import argparse
import sys
from pathlib import Path

# Runnable from a checkout without installing the package first; ruff allows
# the sys.path setup to precede the import (no E402).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pdf2md import Options, convert_pdf


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("listfile", type=Path, help="text file with one PDF filename per line")
    parser.add_argument("outdir", type=Path, help="directory to write the .md files into")
    parser.add_argument(
        "--page-markers", action="store_true", help="insert <!-- page N --> comments"
    )
    parser.add_argument(
        "--pdf-dir",
        type=Path,
        default=Path("."),
        help="directory the list's filenames resolve against (default: the working directory)",
    )
    args = parser.parse_args()

    args.outdir.mkdir(parents=True, exist_ok=True)
    opts = Options(page_markers=args.page_markers)
    failed = 0
    for line in args.listfile.read_text().splitlines():
        name = line.strip()
        if not name:
            continue
        pdf = args.pdf_dir / name
        try:
            md = convert_pdf(pdf, opts)
        except (OSError, ValueError) as exc:
            print(f"FAILED {name}: {exc}", file=sys.stderr, flush=True)
            failed += 1
            continue
        out = args.outdir / (pdf.stem + ".md")
        out.write_text(md)
        print(f"wrote {out.name} ({len(md)} ch)", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
