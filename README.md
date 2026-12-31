# curly-potato

`pdf2md` converts PDF files to Markdown. It is built for documents with
irregular tables and many footnotes, such as financial reports, statistical
bulletins and academic papers.

## What it handles

- **Ruled tables** (drawn grid lines), including merged cells. Merged cells
  are kept as HTML `rowspan`/`colspan`.
- **Borderless tables** whose columns line up by position. Headers that sit
  slightly off their numbers are still assigned to the right column, and rows
  whose cells print at varying gaps stay in one table: the column pattern most
  rows share is read as the table's shape, so a lone wider row (a single-value
  roll in a list of ranges) does not fold the grid into one column. Prose is
  not mistaken for a table, and neither is a bulleted list. Column names set
  over two or three bold lines fold into a single header row (`Base` over
  `Attack Bonus` prints as `Base<br>Attack Bonus`), and a numbered caption
  above them ("Table 1-1: The Crusader") stays in the prose, where the page
  prints it. A word-free band between a wide table's column groups is not
  taken for a page gutter, so the table keeps its tail columns.
- **Headerless tables** render as HTML, since GFM pipe tables have no
  headerless form: a table with no header line above its grid, a stat block
  whose every row opens with a colon-ended label (`Hit Dice:`, `Speed:`), and
  a table of a single row, which has nothing to head. In each case every row
  stays a data row instead of the first being printed as the column names.
- **Numbered roll and lore tables** (a digit index column beside wrapped prose
  cells — monster lore tables, d20 hook tables, reputation lists), with or
  without a header line; a headerless one renders as HTML, as above.
  Numbered notes below or beside other tables share this shape and are kept
  as footnotes instead.
- **Footnotes**: small-font lines in the lower half of a page that start with a
  marker (`1`, `2.`, `(3)`, `*`, `†`, `¹`) become footnote definitions, and
  their wrapped continuation lines are joined back on. Superscript markers in
  the body and in table cells become `[^label]` references, so they link
  properly in GitHub and most Markdown renderers. Markers printed as
  superscript digit glyphs (`¹²³`) are matched too, even when set at body
  size inside section-headed tables.
- **Irregular layouts:** a table whose rows flow across the page gutter, so
  that each half sits in a different column, is read as two tables. A line
  that overhangs the column gutter is assigned to the column
  holding most of its text, so a column intro is not read after the other
  column. Wrapped labels (a continuation line starting lowercase, or indented
  under an open bracket) join the row above them.
- **Stat-style matrices** (a bold `Label:` at the start of each row, with one
  value column per header such as `Tiny | Small | Medium`) are read as one
  table with one value column per header. Columns are found from the header
  cells, and each value is assigned by its position. Stat blocks that continue
  onto the next page with the same columns are merged into the same table. A
  chunk joins the table only while it is adjacent: beside the previous chunk
  on the same page (more value columns), or directly below it on the next
  page (a continuation whose columns overlap what was read so far), so
  identical label sets further apart are read as separate tables.
  Disable this reader on its own with `Options(matrix_tables=False)`.
- **Snaking strip tables** (roll tables whose entries run down one narrow
  strip and continue at the top of the next, such as `01 Alcove · 32 Dung
  heap · 66 Pit`) are reassembled into a single table in roll order. Wrapped
  entry names are joined, and a right-aligned value column after the name
  (such as a market price) becomes a third column. Disable this reader with
  `Options(strip_tables=False)`.
- **Tables printed across the column gutter**, opt-in with
  `Options(table_seam=True)`: a table wider than one column overprints the gutter,
  so its two halves arrive as two blocks of lines. The far edge of such a block is
  read as the seam and the halves are merged into one grid, a label wrapped over the
  seam no longer welds its two columns together, and a column that the page labels
  once (`Special`, printed only for 1st level in the cleric's Table 3-6) is allowed
  to stand. It recovers *Player's Handbook* page 31 as the 20-row, 16-column table it
  prints. Off by default because the merge is not uniformly better: the *Dungeon
  Master's Guide*'s Table 1-1 (page 317) prints 18 columns, and merging does bring
  back the `District Type` names the half-tables lose, but its header row keeps only
  the eight labels from the left half (`Pal`, `Rgr`, `War` … vanish) and the table's
  three sections - `Low Population`, `Average Population`, `High Population` - weld
  into one grid. The merge needs to keep both halves' header rows and a section
  column before it is a default.
- **Rotated text** (such as vertical sidebars) is dropped before word
  extraction, so it does not mix into tables or prose.
- **Section-headed reference tables** (a bold heading that repeats the value
  columns, such as `Standard Action | AoO | Page`) are read as one Markdown table
  across columns and pages. Each row carries its section in an *Action Type*
  column, and its parent row (for indented sub-items) in a *Group* column. A
  section heading repeated at the top of the next column is not duplicated.
  Wrapped labels are joined. Superscript markers become `[^n]` references.
  Numbered notes that follow the table (`1 …`, `2 …`) become footnote
  definitions, with continuation lines joined. The reader is document-wide, so
  it works on tables that run over pages. Disable it with
  `Options(sectioned_tables=False)`; this does not affect stat-style matrices.
- **Running page numbers** (a bare number in the top or bottom margin) are not
  content: they are skipped, so they never split a table. Oversized decorative
  folios count as page numbers even when they share a baseline with the last
  line of a column, and a body-sized folio printed on the last body line's
  baseline, far right beside a border glyph, drops without taking the body
  text with it.
- **Print front matter** (the cover banner, the designer-credit page and the
  legal/address page) is dropped; sidebar-border ornament runs are dropped
  from the text while still shaping the layout. Disable with
  `Options(strip_front_matter=False)` or `--keep-front-matter`.
- Headings (by font size and weight), bullet lists, hyphenated line breaks.
- **Clean-up for digital output:** running headers and footers are removed,
  including alternating left/right page headers. Bare page numbers are removed,
  even when a folio shares its line with text. Table-of-contents and index
  blocks are removed, including multi-column contents pages whose entries
  share lines, since their page references mean nothing in a digital document.
- **Two-column pages whose gutter is broken:** the column split is usually a
  word-free band between the columns, but overhanging headings, italic
  protrusions and small-caps sidebar titles can chop that band into fragments
  too narrow to trust. The split is then recovered from where the rows stop and
  start instead — where many rows end at one x and many begin at another, which
  a word space never is — so the columns are read as two streams rather than
  interleaved mid-sentence, and their column gap is not mistaken for a table
  column. A page is only cut this way when both sides hold a quarter of the
  page's words, average a column's worth of ink, and are not themselves
  segmented, so a contents page's leader strip or a wide table's aligned cells
  cannot be taken for columns.
- **Tables wider than the page's column:** a table set across the full text width
  of a two-column page is cut in half by the column split, and the two halves are
  emitted wherever each column falls — one after the caption, one in the middle of a
  bullet list. Halves that share row baselines, that overlap vertically, and that
  carry ink inside the band the columns keep clear are stitched back into one table,
  with the merged cells that overran the cut spread back over their rows and their
  stranded header bands printed above the table with them. Two tables genuinely set
  side by side keep their distance from that band and stay two tables.
- **Words at a borderless table's edge:** a table read from its text alignment has
  no borders to say where it ends, so its grid can stop short of the words a row
  carries past the last column the header revealed, and those words are dropped. They
  belong to a row the table already claimed, so they are kept now - Table 1-1's merged
  cell reads "Can't cast spells tied to this ability" rather than "cast spells tied to
  this ability". A ruled grid has borders, and a word outside them is not in the table.
- **Floated sidebars and column breaks:** prose that wraps beside a sidebar
  box is read as its own stream after the main text, not interleaved with it
  line by line, and a paragraph that runs from the bottom of one column to
  the top of the next is joined when it clearly continues (mid-word, or a
  lowercase start after an unfinished line). Two streams fused on shared
  baselines with no visible gutter between them — a table set beside prose
  whose lines end in digits, which defeats the gap-based split — are cut
  apart at the word-free corridor that runs between them, and a stream cut
  off this way gets its own table pass, so a table fused with the prose
  beside it is still read.

## Install

Requires Python 3.9 or later.

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

The package is not on PyPI. The wheel and sdist built for the current release
are committed at the repository root as well, so from a clone either of these
works:

```bash
pip install pdf2md-0.2.2-py3-none-any.whl   # or the checkout above
pip install git+https://github.com/tantalumDesu/curly-potato.git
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
| `--keep-margins` | off | Keep running headers and footers. Bare page numbers are always removed. |
| `--keep-contents` | off | Keep table-of-contents and index blocks. |
| `--keep-front-matter` | off | Keep the cover banner, designer-credit and legal/address pages. |
| `--page-markers` | off | Insert `<!-- page N -->` comments. |
| `--no-sectioned-tables` | off | Do not read section-headed reference tables (stat-style matrices still run). |
| `--no-matrix-tables` | off | Do not read stat-style matrix tables (section-headed tables still run). |
| `--no-strip-tables` | off | Do not read roll tables whose entries snake across page strips. |
| `--workers N` | auto | Worker processes for page extraction: CPU count for documents of 8+ pages, serial otherwise. `1` forces serial; output is identical either way. |

From Python:

```python
from pdf2md import Options, convert_pdf

markdown = convert_pdf("report.pdf", Options(table_strategy="auto"))
```

The Python option matching `--workers` is `Options(workers=...)` (`None`
for auto, a positive integer to force a process count).

`convert_pdf` raises `OSError` when the file cannot be opened or read, and
`ValueError` when the PDF cannot be parsed (corrupt or encrypted input) or
contains no extractable text (for example a scanned document). The command
line reports either as `error: ...` and exits with status 1. Output files
are written atomically, so a failed conversion or write never leaves a
partial `.md` file behind.

## Output conventions

- Simple grids become GFM pipe tables. Tables with merged cells become HTML
  `<table>` elements, because Markdown cannot express spans.
- Line breaks inside a table cell appear as `<br>`.
- Footnotes are listed after a `---` rule as `[^n]: text`. A marker that
  appears more than once in the document is labelled with its page, for
  example `[^p3-1]`. If several notes on one page print the same marker,
  later ones get an occurrence suffix (`[^p3-1-2]`), and references are
  matched to the note from their own table, column or table run, so every
  definition label stays unique.
- Symbol glyphs whose font has no Unicode mapping (which would otherwise
  appear as `(cid:NNN)`) are emitted as `•` placeholders.

## Limitations

- **Scanned PDFs** have no text layer. The converter reports an error and does
  not run OCR. Run OCR first (for example `ocrmypdf`), then convert.
- **Multi-column layouts** are read column by column within each band of
  full-width content. Column gutters are found from word positions, so pages
  with a table spanning the gutter, or with an unusual gutter such as a
  table of contents, may be read less accurately.
- **Section-headed tables** need bold section headings and value cells that
  are `Yes`/`No`/`Maybe` or a page number at the end of the row. A table with
  other value types is read by the general table detectors instead.
- **Stat-style matrices** need a bold label on each row, and at least three
  of them: a matrix with one or two bold rows is read by the general table
  detectors. A matrix whose labels are not bold is read by the general table
  detectors too. Two tables with the same header prefix and the same row
  labels that sit on consecutive pages are treated as one continuing table,
  since a continuation and a repeated table look alike on the page.
- **Group membership** for sub-items is inferred from indentation, within each
  column. A sub-item indented by a different amount than its parent may be
  grouped differently.
- **Borderless tables** depend on consistent column alignment. A table with
  very ragged alignment may be read as text. Use `--tables lines` if a table is
  ruled, or check the output of a borderless table against the PDF.
- **Tables that share baselines with prose** cannot always be told apart from
  the prose around them. A captioned table whose rows are set at body-adjacent
  size and on the same baselines as surrounding prose defeats the guards that
  separate tables from text (rare, but it renders as prose when it happens);
  pages with three text streams — two narrow
  sub-columns beside a sidebar — can lose parts of the middle stream, and a
  page whose columns offer neither a word-free corridor nor a pair of aligned
  row edges (a value column whose cells land at a different x in every line)
  can still fuse into one table.
  A lore table whose fragment on one page has a single row, or a DC header of
  its own only on the following page, can still be read as prose or as a
  footnote definition.
- **Roll tables that snake across strips** are detected only when they chain:
  the first strip starts at 0 or 1, every next strip continues the sequence
  side by side, and the whole table holds at least 16 entries. A shorter
  table, a sequence starting elsewhere, or a single strip with no snake is
  left as plain text.
- **Oversized decorative words** (chapter-opening ornaments set several times
  the body size) can share a line's vertical midpoint with body text and are
  merged into that line, since lines are clustered by midpoint.
- **Contents and index blocks** are found from their heading ("Contents",
  "Index"). A contents page with no heading is not removed.
- A footnote marker with no matching definition on its page is kept as plain
  text, and a definition with no marker in the text is still listed.
- A numbered note set beside another table's rows can be read as prose in
  place instead of a footnote definition (the guards that keep a straddling
  table's rows out of the footnotes share their baselines); the note text is
  never dropped, only not filed as a definition.
- Images, charts and equations are not extracted.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

The test suite generates its own PDFs with reportlab (`tests/make_fixture.py`),
so the unit tests need nothing else. CI runs `ruff check pdf2md tests tools` as a
separate lint job and reports coverage on every test run (the pytest job gates at
90%).

The sample books in the repository root are picked up by
`tests/test_real_pdfs.py` as smoke tests: each file up to 2 MB is converted end to
end and checked for output that is identical between serial and parallel
extraction, for unmapped glyphs, and for footnote references that resolve to a
definition. The module skips when no PDFs are present; set
`PDF2MD_SMOKE_MAX_BYTES` to include larger books.

### The golden corpus

The repository tracks 41 sample books (296 MB) and their conversions in `md/`
(29 MB). `md/` is the oracle rather than documentation, and
`tests/test_golden_corpus.py` enforces it in two halves.

The cheap half reads `md/` alone and runs in every matrix leg, in under a
second: the corpus must meet its budgets — invalid GFM data rows stay 0, tables
whose delimiter row disagrees with the header stay 0 (GFM renders no table at all
then), bogus header rows stay at or below 3, HTML table fallbacks and
wrapped-prose rows stay under their ceilings, recovered columns and `<th>` header
rows stay above their floors — and no file may contain unmapped glyphs, leaked
tracebacks, dangling footnote references, or page markers (a marked build is a
different corpus, and would make the byte comparison lie).

The expensive half converts nine books and compares them byte for byte with
`md/`. It runs under `PDF2MD_GOLDEN=1`, as its own CI job (`golden-corpus`),
because it costs about five minutes and the smoke tests above cover only the 14 of
41 files that are under 2 MB. The books are chosen for how differently they
break, and between them carry the whole remaining defect inventory: the free-rule
wide table and ivory row bands of the *Player's Handbook*, the three ruled blocks
sharing a page in the *Dungeon Master's Guide*, the stat matrix of the *Monster
Manual*, two-column spell blocks in the *Spell Compendium*, dense small-type
tables in the *Rules Compendium*, the books whose gutters and captions defeated
the column search (*Cityscape*, *Complete Divine*), the 57 HTML table fallbacks
of the *Epic Level Handbook*, and the 38 `<th>` header rows of the *3.5 Update
Booklet*.

This exists because the corpus goes stale silently: a heuristic that moves one
table in one book leaves the other forty looking untouched in review. So the
workflow is change the reader, rebuild (`python tools/convert_list.py <list> md`),
read the diff, commit both together. `PINNED_PDFPLUMBER` records which
pdfplumber release produced `md/`; a dependency bump fails the byte comparison
until the corpus has been regenerated and read, rather than looking like a
regression in the reader.

## Corpus tools

The `tools/` directory holds the batch converter and audit scripts used to
develop the readers against large book corpora (see `tools/README.md`):
`convert_list.py` builds a corpus from a list of PDFs with or without page
markers; `compare_corpora.py` diffs the book-by-book table and footnote
profile of two corpora; `audit_word_loss.py` flags pages whose distinctive
words vanish between an old and a new build; `scan_junk.py` sweeps for
contents-line, folio and running-header remnants; and
`scan_digit_runs.py` flags prose paragraphs shaped like a fused roll table.
They are development aids and are linted but not run by CI.
