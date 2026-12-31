# Corpus tools

Batch and audit tooling used to develop and regression-check the converters
against large book corpora. They are development aids, not part of the
package; none of them are exercised by CI.

The usual loop when changing detection behaviour:

```bash
# 1. Build both corpora from the same PDF list, with page markers.
python tools/convert_list.py books.txt /tmp/old_m --page-markers
python tools/convert_list.py books.txt /tmp/new_m --page-markers

# 2. Word-loss audit: every page of OLD whose distinctive words are absent
#    from the whole NEW book. Flags are hints - diff the page before
#    believing a loss (markup changes dominate the raw output).
python tools/audit_word_loss.py /tmp/old_m /tmp/new_m

# 3. Junk sweep: leader-dot contents lines, surviving index headings,
#    bare-number lines, recurring running headers/footers.
python tools/scan_junk.py /tmp/new_m

# 4. Digit-run scan: prose paragraphs shaped like a fused roll table.
python tools/scan_digit_runs.py /tmp/new_m

# 5. Bogus-header scan: GFM tables whose header row is really a stat label
#    ("| Hit Dice: | 6d6+12 |"), the signature of a split or mis-detected row.
python tools/scan_bogus_headers.py /tmp/new_m

# 6. Table shape: GFM column counts, missing separators, one-row tables,
#    and how many HTML tables still carry a <th> header.
python tools/scan_gfm_tables.py /tmp/new_m

# 7. Column audit: how each page's column split was decided, and whether an
#    independent edge-alignment method agrees. A missed split interleaves two
#    prose columns, so its damage shows up downstream as bogus table headers
#    and glued rows; see the section on this tool below.
python tools/audit_columns.py /path/to/pdfs --out /tmp/cols.tsv --workers 2

# 8. Folio audit: which digits the page-number knockout strikes, split by
#    whether the digit repeats a digit above/below it in the same slot (a table
#    column) or stands alone (a real folio). Run it twice: FOLIO_GUARD=0 to see
#    what the guard is buying, with it on to confirm nothing table-shaped is
#    still being deleted.
python tools/scan_folios.py books.txt --max-pages 120
FOLIO_GUARD=0 python tools/scan_folios.py books.txt --max-pages 120

# 9. Table inventory: how many tables each book emits and the shape of every
#    one. This is the regression surface for any change to find_aligned_tables
#    or group_columns - build it before and after, and diff. It says nothing
#    about correctness; it says which pages to go look at.
python tools/table_inventory.py build/old_m/*.md --json build/inv_old.json
python tools/table_inventory.py build/new_m/*.md --json build/inv_new.json

# 10. Pixel audit: render the page and ask it. ink_in_void says a cell the
#     markdown prints empty has text on the page; unemitted_grid says the page
#     prints rows that break into the same columns somewhere no emitted table
#     covers. Flags are hints - open the page before believing one.
python tools/audit_pixels.py "Player's Handbook.pdf" --pages 20-40

# 11. Page-review gate: which tables a candidate build moved, page by page, and
#     a verdict sheet that keeps the review from being skipped. See "The
#     page-review gate" below.
python tools/pagecheck.py --diff books.txt --options page_markers=1,table_seam=1
python tools/pagecheck.py --status build/pagecheck/verdicts.json
```

### Reading the pixel audit

`ink_in_void` finds phantom columns as well as lost values, and the two look
identical in a flag line. *Player's Handbook* p39 (a monk class-skill table)
reports a dozen; the crop shows `Climb 4 Str -6` printed in four columns while
the markdown emits six, with `Climb` in column 0, an empty column 1, `4` in
column 2 and `Str` in column 3. Nothing is lost - the grid is wrong. p22's two
flags are the same story on a header row that wraps to two lines. So read a
cluster of `ink_in_void` on *alternating* columns as "the detector invented a
column", and one on a single column of a numeric table as a possible loss.
`unemitted_grid` has no such ambiguity: *Player's Handbook* p31 reports 20 and
22 rows breaking at x 148 and x 62 spanning top 389-698, beside one emitted
table - the left half of Table 3-6, which the page prints as a grid and the
converter drops. 89 flags over the first 40 pages of the PHB, 26 of them
`unemitted_grid`.

Build the OLD side from the previous commit in a worktree, so it is the same
toolchain rather than whatever is installed:

```bash
git worktree add /tmp/old_src HEAD~1
(cd /tmp/old_src && python tools/convert_list.py books.txt /tmp/old_m --page-markers --pdf-dir /path/to/pdfs)
```

`audit_columns.py` wraps `detect_gutter` during a real conversion and records,
for every page, what the band search found, what the edge-seam fallback added,
and what its own seam estimate says. Keep `--workers` at 2 or fewer: a book
converts in memory and several at once will exhaust a small machine.

`convert_list.py` takes a text file with one PDF filename per line (resolved
against `--pdf-dir`, default the working directory) and writes one `.md` per
PDF, with or without `--page-markers`. A failing conversion is reported and
the run continues; the exit status says whether anything failed.

For unmarked corpora, `compare_corpora.py` gives the book-by-book profile
instead (character count, footnote definitions, tables, added/removed
definition labels):

```bash
python tools/convert_list.py books.txt /tmp/old
python tools/convert_list.py books.txt /tmp/new
python tools/compare_corpora.py /tmp/old /tmp/new
```

Scanners that take a corpus work with or without page markers; the
word-loss audit needs markers, since it compares page by page.

## The column audit

`audit_columns.py` exists because a survey that reuses the code under test
cannot find that code's blind spots. `detect_gutter` asks a page *where is there
a band nothing crosses*; the audit asks *where does the ink stop*, counting the
rows that end at one x and begin at another. The two methods agreeing is
evidence; their disagreeing is the bug list. It reports how many pages the
converter split, how many the fallback rescued, and how many stay in one column
despite a strong edge seam. On the shipped corpus it reports 5,408 pages split by
the band search, 265 rescued by the fallback, 580 left in one column, and 14
still unsplit.

Its seam estimate also demands that few rows cross the band's midpoint, which the
converter does not, so roughly a third of the rescues come back as "without edge
evidence". Those were reviewed page by page and are audit conservatism, not
damage: overhanging lines raise the crossing count at the midpoint of a real
gutter, which is the very failure the fallback exists to survive.

## The straddle scan

`audit_columns.py` asks whether a page's columns were found at all. A page can
have a perfect gutter and still be cut wrong, because a table set across the
full text width ignores it: `detect_gutter` is right that no *body* row crosses
the band, and the table's rows cross it anyway, so the table is detected as two
fragments and the prose wrapped around them is cut up.

`scan_straddles.py` asks the geometry question the stitch cannot answer about
itself: given the band a page elected, how many text rows carry ink *inside* it?
Rows that do not respect the band are one block wider than a column, and a run of
three or more is a table the split tore.

```sh
.venv/bin/python tools/scan_straddles.py . --out build/straddle.tsv   # ~1 h for 41 books at 2 workers
```

The scan measures word ink while the stitch compares table grid boxes, which the
column builder grows two points past the ink, so a page can be joined by the
converter and never appear in the TSV. That is not a false join: Magic Item
Compendium page 266 has no word inside its band, and its table is real - one
caption (Table A-1: Treasure) over one header row that prints `CR d% Coins Goods
Items` twice on a single baseline.

Over the shipped corpus the joins take rows of nine columns or more from 1,916 to
4,380, spread over 24 books; Spell Sheet Cleric alone goes from 0 such rows to 246.

Columns: book, PDF page, longest run of in-band rows, rows on the page, band
left edge, band right edge. A page in the TSV whose book's output still shows two
tables at that place is a stitch the guards refused: check it by eye. The
control case is the *Dungeon Master's Guide* page 272, two tables printed side by
side, one per column - 46 of its rows reach both columns, and *none* enters the
band, which is exactly the difference the stitch keys on. The Player's Handbook
page 8 is the opposite: 12 rows inside the band, and Table 1-1 torn in half.

## The frame scan

`scan_frames.py` asks a different question from every other tool here: not what
the markdown says, but what the **PDF draws**. pdf2md decides columns, rows,
headers and captions from word positions; these books also state some of it with
vectors — rules and bars marking rows, and ruled blocks with an extent the words
never declare. The scan samples pages and reports, per book:

| column | meaning |
| --- | --- |
| `framed` | pages drawing ≥3 horizontal edges in one x-range |
| `pitch2x` | drawn regions whose period is ~2× the text line pitch — **striping every other row, not two-line cells** (see the correction below) |
| `tall-head` | regions whose first band is taller than its successors: the print marks a header band |
| `captions out/in` | `Table N-N:` lines lying outside / inside every drawn region |

Across all 41 books: **2,371 of 6,253 pages draw a ruled region** — 3,245
regions, of which **1,296 rule at twice the text line frequency** (striping, not
row height — see the correction below) and 379 open with a taller first band. **607 table captions lie outside every drawn region, 137 inside:
82% of them are titles the reader is being asked to treat as ink belonging to the
table.** In the *Dungeon Master's Guide* alone (163 framed pages, 219 regions):

- **187 of its regions rule every 20.8pt over text set every 10.4pt** — which this
  section first read as two-line cells. It is not; see the correction below.
- **132 of 139 table captions fall outside every drawn region** — the captions are
  not in the boxes. Only 7 are inside, and those are the ones that really are
  header cells.

The caption number is why *Player's Handbook* Table 1–1 works and page 96 of the
DMG still does not: the caption-vs-header question has a printed answer, and the
reader never looks at it. `pdf2md/frames.py` now reads that structure (regions,
pitch, edges, `title_above_box`), plumbed from the extraction worker so the
converter stays free of live pdfplumber pages.

### Correction: a region's period is not its row height

The first reading of `pitch2x` — a region ruled every 20.8pt over 10.4pt text must
hold two lines per cell, so the wrapped-prose rows are written into the file — was
**wrong**, and it was load-bearing: it went into the CHANGELOG, the numbers above,
and a check in an earlier version of the integrity audit.

Two pages disprove it:

- *Dungeon Master's Guide* page 96: rules at 84.7, 105.5, 126.3…; text lines at
  89.9, 100.3, 110.7… **Not one of twelve text lines lands on a rule.** The
  printed rows are 10.4pt and the rules fall between every *second* of them:
  zebra striping at half frequency, the way these books shade long tables.
- *Cityscape* page 8: a `d%`/Alignment table the converter emits **correctly** as
  ten one-line rows (`01–20 | Lawful good` … `96–100 | Chaotic evil`, fill 1.00),
  inside a region ruled every 20pt. The pitch-based check flagged it as split rows.

So a drawn period says where a block is and how wide it is — which is what
`fused_blocks` uses it for, and what the column-group partition should use it for.
It does not say how tall a row is. Row height has to come from the rows themselves.

**The first application of it failed, and the failure is the useful part.** Wired
as a veto — drop a leading table row whose ink sits above a box that starts under
it — it vetoed genuine header rows (Cityscape's `Weekly Net`, DMG's `Base` over
`Attack Bonus`, a data row of a snaking table) and still missed page 96, which is
where the lesson is: by the time `tables.py` has a *row*, that row's ink spans all
three blocks on the page, because fusing them is the defect. Coverage of a fused
row against any one block is 11%, so any predicate that requires the ink to stand
over the box is defeated by the very thing it is meant to detect. Frames have to
be consulted **before rows are formed** — as the column-group partition, and as
the row pitch inside each group — not as a post-hoc veto on the result. Two
regularity bugs surfaced on the way and are fixed in `frames.py`: real tables omit
rules (a strict spacing spread discarded two of page 96's three blocks), and a
region must be under the ink rather than merely touching it.

## The shape oracle

`shape_score.py` answers the question the corpus diff cannot: *is this build
better?* Every heuristic trades pages against each other (the seam merge gains
PHB page 31 and folds DMG page 317's right-half header), so "the diff moved 14
tables" says nothing about direction.

`tests/shape_expectations.json` holds the nine pages whose printed shape was
read off a rendered page. The oracle scores a build against them: printed
column count, the header labels, the number of tables a page prints. The score
is a number that can rise and fall.

```bash
python tools/shape_score.py --pages                    # the default build
python tools/shape_score.py --options table_seam=1 --pages
python tools/shape_score.py --md build/candidate        # a pre-built marked corpus
```

Measured (pdfplumber 0.11.11): the default build scores **1/9** and `table_seam`
**3/9**. The seam build gets PHB p31's 16 columns and header labels and DMG
p317's four sections as four 18-column tables (13/11/17/6 data rows, all 18
header labels, a caption per section). That last page flipped when the stitcher
learned to split a block at its repeated header rows and pair each section with
its own right half, as the oracle anticipated: `tests/test_shape_oracle.py`
failed until its two expected scores were tightened, which is the deliberate
step, not a nuisance.

Two things the oracle established that the handoff table does not carry:

* **Its page numbers mix two systems.** `DMG 320` is the printed folio of PDF
  page 314; the other rows are PDF page indices. Both are recorded in the
  expectations file.
* **A page a flag does not touch is not automatically correct.** The handoff
  marks PHB 325 `ok` because `table_seam` leaves it alone, but the printed page
  carries two 4-column skill tables and both builds read them as prose.

A score is not proof: a cell can be in the wrong column while the shape is
right. It says which pages to open with `tools/pagecheck.py`, not that the
others are fine.

## The page-review gate

`pagecheck.py` automates the mechanical half of the acceptance bar: *nothing
ships until every changed table has been compared with the rendered page*. The
comparison itself is still yours; what the tool removes is the bookkeeping that
made it easy to skip, and it refuses to call a build reviewed while a moved
table has no recorded verdict.

```bash
# 1. Convert a candidate build with the options under test and diff every table
#    against md/ (page-indexed, so the report names pages, not offsets).
python tools/pagecheck.py --diff books.txt --options page_markers=1,table_seam=1
# -> build/pagecheck/report.json: per book, every moved table with its old and
#    new shape plus the page it sits on, plus any table added or removed.

# 2. For each page named in the report: render it, print the candidate markdown,
#    then the shipped markdown, then a unified diff of that page.
python tools/pagecheck.py --evidence "Dungeon Master's Guide.pdf" 317 \
    --options page_markers=1,table_seam=1

# 3. Record what you saw. Free text belongs in CHANGELOG.md; the sheet only
#    records that the page was looked at.
python tools/pagecheck.py --verdict build/pagecheck/verdicts.json   # shows what to add

# 4. The gate: exits 1 while any moved table has no verdict, 0 once all have.
python tools/pagecheck.py --status build/pagecheck/verdicts.json
```

Verdicts are a JSON object keyed by the report's table key (``"BOOK p317 1"``)
with ``ok``, ``fixed`` or ``bad``. A verdict for a table that is no longer in
the report does not count for one that is.

Two things this tool cannot do, stated because both have already misled a
review:

* It compares against a **page-marked baseline rebuilt from the shipped code**,
  not against ``md/``'s bytes, because a marker comment can change blank-line
  output. A candidate that moves no table shape therefore reports nothing even
  when it has changed whitespace or prose -- that is a byte-level question for
  `tests/test_golden_corpus.py`, not this one.
* It diffs **emitted markdown**. ``table_seam`` only fires on pages that elect a
  gutter, so a book can be byte-identical under it while a page it should have
  helped is untouched: the tool prints a warning when the candidate sets
  ``table_seam``. The way to see those pages is `tools/scan_straddles.py`, or
  the shape expectations of the seam work in `HANDOFF.md`.

## The table integrity audit

Every other check in this folder reads the markdown and counts. A table can pass
all of them — right number of pipes in every row, a delimiter row, a header of the
right length, no prose glued into data — and still be **not the table the page
printed**: `| d% Encounter | Number CR |` is a well-formed GFM table whose header
says nothing, because the page prints `d%`, `Encounter`, `Number`, `CR` as four
columns and the reader made three.

`audit_irregular.py` closes that gap by running the real converter and hooking
`convert._layout_page`, so it captures the `TableBlock` itself — bbox, grid, each
cell's own bbox and its `rowspan`/`colspan` — instead of re-deriving structure
from the markdown. Each table is then tested against the page it came from.

| check | what it means |
| --- | --- |
| `split_column` | an emitted column whose cells hold two values separated by the **same ≥10pt gap** in over half the rows: a printed column edge the reader never found |
| `glued_header` | a header cell whose ink crosses a boundary the data rows respect, and stands where the next column's data sits: two column names in one cell |
| `thin_fill` | the claimed grid is mostly holes — merged cells the markdown cannot represent |
| `prose_header` | a header full of low-value words: a paragraph emitted as a table |
| `subtitle_row` | a data row holding exactly one value in a multi-column table: a section label inside the grid |
| `dead_column` | a column the grid claims and no row fills |
| `nested` | a cell whose bbox swallows a sibling's: the grid is a lie |
| `fused_blocks` | a gutter inside the table plus ≥2 drawn regions in its rect: the page drew several tables, the reader emitted one |

The audit needs `workers=1`, because the hook lives in this process and the
parallel path lays out pages inside workers; and it runs with `table_frames=True`
so the page's drawn regions reach `_Page.frames` as numbers.

### What it found in the nine golden books (1,033 tables)

| book | tables | suspect | % |
| --- | --- | --- | --- |
| *Dungeon Master's Guide* | 289 | 31 | 10.7 |
| *Epic Level Handbook* | 243 | 28 | 11.5 |
| *Player's Handbook* | 167 | 13 | 7.8 |
| *Monster Manual* | 71 | 9 | 12.7 |
| *Complete Divine* | 93 | 9 | 9.7 |
| *Rules Compendium* | 65 | 5 | 7.7 |
| *Cityscape* | 40 | 5 | 12.5 |
| *Spell Compendium* | 96 | 4 | 4.2 |
| *3.5 Update Booklet* | 69 | 6 | 8.7 |
| **total** | **1,033** | **110** | **10.6** |

By reason: `split_column` 54, `thin_fill` 54, `prose_header` 8, `glued_header` 2.

Three of the flagged tables, checked against the ink rather than against the tool:

- *Cityscape* p145, 52×3, **fill 1.00** — `| d% Encounter | Number CR | 3 |`. The
  page prints five columns; every count-based check passes it.
- *Player's Handbook* p162, 32×3, **fill 1.00** — `Strength Score Light Load` in
  one cell over rows like `10 lb. or less | 11–20 lb.`. The printed column starts
  are at x 96, 129, 204, 276 and beyond; the reader found three.
- *Dungeon Master's Guide* p105, 11×2, **fill 1.00** — Table 4-1 prints `Hireling |
  Per Day | Hireling | Per Day` (ink at x 300, 387, 427, 522); it emits as two
  columns, each cell holding a name and a price.

`subtitle_row`, `dead_column`, `nested` and `fused_blocks` reported **nothing**
across 1,033 tables. That is not evidence the corpus is clean of those defects —
*Cityscape* p10's `Knowledge | Skill | Inf. DC` two-line header is a real subtitle
case — it means those four thresholds are unvalidated on this corpus and are
currently inert. Trust the four reasons that fired.

### Two checks this round withdrew

`split_rows` and `outside_columns` were written, measured, and deleted:

- `split_rows` compared a drawn row period to emitted row heights and claimed
  printed rows had been split in two. It fired 18 times on *Cityscape* — including
  on p8's `d%`/Alignment table, which the converter emits **correctly**. The page
  rules every *second* row (see the correction above), so period said nothing.
- `outside_columns` looked for the table's rows continuing past its own edge. On
  the *Player's Handbook* alone it flagged 150 tables: it was reading the adjacent
  page column, which is where every two-column book's body text lives.

Both are the same mistake twice — inferring a table's structure from something
*periodic or neighbouring* rather than from its own ink. `split_column` survived
because its evidence is inside the cells, and because its threshold moved from 5pt
to 10pt once measurement showed intra-cell word spacing runs 3–6pt.

## Baseline for the shipped `md/` corpus

These are the numbers the committed corpus reports, so a detection change can
be measured instead of argued about. A rise in any of them is a regression;
a fall is worth a page diff to confirm it is a fix and not a loss.

| Scan | Reported | was in 0.2.1 |
| --- | --- | --- |
| `scan_bogus_headers.py md` | 3 (`Dungeon Master's Guide`, `Epic Level Handbook`, `Monster Manual`) | 4 |
| `scan_gfm_tables.py md` | 0 invalid rows; 92 rows read as wrapped prose (82 before the stitch, which shows an interleaved pair in one row instead of two fragments) | 0; 118 |
| `scan_gfm_tables.py md` | 3106 GFM tables / 34256 data rows / 11915 columns; 236 HTML tables, 46 with `<th>`; 4,318 rows of nine columns or more (1,916 before the stitch) | 3366 / 39115 / 11666; 232 |
| `scan_junk.py md` | no leader-dot contents lines, index headings or running headers left; 25 bare-number lines remain in 6 books (ELH 3, Monster Manual 3, Monster Manual III 1, Player's Handbook 2, Player's Handbook II 9, Savage Species 7) - table value columns printed as prose lists, unchanged | 25 in the same 6 books |
| `scan_gfm_tables.py md` | 0 tables whose delimiter row disagrees with the header (`gfm_bad_separator`: GFM renders no table then) | not counted |
| `audit_word_loss.py build/new41 build/new43` | 0 pages of 6,253 flagged (0.2.1 -> 0.2.2 comparison: 63 pages, 352 tokens; none is a loss - the tokens are hyphen fragments (`effec-`, `tive`) now assembled into whole words, and old column-glue artifacts (`deniedge`, `creait`, `StartingTraitsAbility`) that no longer exist | - |

The row and column gains since that baseline are one fix: a merged cell the
page's column seam cut in two used to fold the rows below it into the header band,
so the table printed holes. `md/` now carries 0 lines containing a run of six or
more dashes (42 before), because those runs are leaders drawn in text, not values.

### The corpus is a test fixture now

These numbers are no longer only an argument to have by hand.
`tests/test_golden_corpus.py` imports `scan_file()` from both scanners, so the
budgets it asserts over `md/` are measured by the same code that prints this
table rather than restated in a test, and a pull request that regenerates the
corpus worse trips CI. Nine of these books are additionally converted and
compared byte for byte with `md/` in the `golden-corpus` CI job.

Two consequences for working here. A new counter belongs in the scanners, not in
a test: that is how `gfm_bad_separator` came about — writing the gate needed a
way to make it fail, and the audit had a blind spot for tables GFM does not parse
at all. And changing a reader means rebuilding `md/` in the same commit: the byte
comparison is the thing that notices a stale corpus, and it is the check that a
fix to one book did not quietly move a table in another.

The three remaining header flags are a caption printed inside the grid rather
than above it, and two tables whose rows are interleaved with a neighbouring
column. The wrapped-prose rows are the same interleaving family.

The Complete Divine flag was documented in 0.2.1 as a row label too long for the
headerless rule to recognise. That reading came from the scanner's message
rather than from the table, and it was wrong: the block was the SAMPLE BLIGHTER
stat block on one side of the page and CHURCH INQUISITOR sidebar prose on the
other, fused because the page's gutter had not been found at all. Raising the
word cap would have kept the fabrication and only hidden the warning.
