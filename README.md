# curly-potato

`pdf2md` converts PDF files to Markdown. It is built for documents with
irregular tables and many footnotes, such as financial reports, statistical
bulletins and academic papers.

## What it handles

- **Ruled tables** (drawn grid lines), including merged cells. Merged cells
  are kept as HTML `rowspan`/`colspan`.
- **Borderless tables** whose columns line up by position. Headers that sit
  slightly off their numbers are still assigned to the right column. Prose is
  not mistaken for a table, and neither is a bulleted list.
- **Footnotes**: small-font lines in the lower half of a page that start with a
  marker (`1`, `2.`, `(3)`, `*`, `†`) become footnote definitions, and their
  wrapped continuation lines are joined back on. Superscript markers in the
  body and in table cells become `[^label]` references, so they link properly
  in GitHub and most Markdown renderers.
- Headings (by font size and weight), bullet lists, hyphenated line breaks.
- **Clean-up for digital output:** running headers and footers are removed,
  including alternating left/right page headers. Bare page numbers are removed.
  Table-of-contents and index blocks are removed, since their page references
  mean nothing in a digital document.

## Install

Requires Python 3.9 or later.

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

## Usage

```bash
pdf2md report.pdf -o report.md
python -m pdf2md report.pdf > report.md
```

Options:

| Option | Default | Meaning |
| --- | --- | --- |
| `--tables {auto,lines,text,none}` | `auto` | `lines`: ruled tables only. `text`: borderless tables only. `none`: keep tables as text. |
| `--footnote-zone F` | `0.5` | Small text below this fraction of page height can be read as footnotes. |
| `--keep-margins` | off | Keep running headers, footers and page numbers. |
| `--keep-contents` | off | Keep table-of-contents and index blocks. |
| `--page-markers` | off | Insert `<!-- page N -->` comments. |

From Python:

```python
from pdf2md import Options, convert_pdf

markdown = convert_pdf("report.pdf", Options(table_strategy="auto"))
```

## Output conventions

- Simple grids become GFM pipe tables. Tables with merged cells become HTML
  `<table>` elements, because Markdown cannot express spans.
- Line breaks inside a table cell appear as `<br>`.
- Footnotes are listed after a `---` rule as `[^n]: text`. A marker that
  appears more than once in the document is labelled with its page, for
  example `[^p3-1]`.

## Limitations

- **Scanned PDFs** have no text layer. The converter reports an error and does
  not run OCR. Run OCR first (for example `ocrmypdf`), then convert.
- **Multi-column layouts** are read column by column within each band of
  full-width content. Column gutters are found from word positions, so pages
  with a table spanning the gutter, or with an unusual gutter such as a
  table of contents, may be read less accurately.
- **Borderless tables** depend on consistent column alignment. A table with
  very ragged alignment may be read as text. Use `--tables lines` if a table is
  ruled, or check the output of a borderless table against the PDF.
- **Contents and index blocks** are found from their heading ("Contents",
  "Index"). A contents page with no heading is not removed.
- A footnote marker with no matching definition on its page is kept as plain
  text, and a definition with no marker in the text is still listed.
- Images, charts and equations are not extracted.

## Tests

```bash
pytest
```

The test suite generates its own PDFs with reportlab (`tests/make_fixture.py`),
so no sample documents are stored in the repository.
