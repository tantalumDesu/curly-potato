# Changelog

Notable changes to `pdf2md`. The package reads its version from the
installed distribution metadata (`importlib.metadata`), so the version here
tracks `pyproject.toml`.

## Unreleased

The gate and audit tooling below changed no behaviour and no corpus; the *Fixed*
section does, and `md/` was regenerated with it. The corpus in this tree is
byte-for-byte what this code produces - verified for all 41 books, nine of them
again by re-conversion in `tests/test_golden_corpus.py`.

- **The shipped corpus is now a gate.** `tests/test_golden_corpus.py` asserts a
  set of budgets over `md/` (invalid GFM data rows and header-disagreeing
  delimiter rows must stay 0; bogus header rows, HTML table fallbacks and
  wrapped-prose rows stay under their ceilings; GFM tables, data rows, recovered
  columns and `<th>` rows stay above their floors), and that no corpus file
  carries unmapped glyphs, leaked tracebacks, dangling footnote references or
  page markers. It reads `md/` alone, so it runs in every CI matrix leg.
- **Nine books are compared byte for byte.** Under `PDF2MD_GOLDEN=1`, the same
  module converts *Player's Handbook*, *Dungeon Master's Guide*, *Monster
  Manual*, *Spell Compendium*, *Rules Compendium*, *Cityscape*, *Complete
  Divine*, *Epic Level Handbook* and the *3.5 Update Booklet* — chosen for
  covering every remaining flagged table rather than for size — and fails on any
  difference from `md/`, with the first differing lines in the message. CI runs
  it as a separate `golden-corpus` job, about five minutes.
- **A missing pinned book fails the byte comparison instead of skipping it.**
  The nine books are tracked in the repository, so a checkout without one is
  broken rather than a checkout the test does not apply to. `pytest.skip` in
  `test_golden_book_matches_shipped_markdown` would have let the whole
  golden job go green having compared nothing; the absence is now a
  `pytest.fail` naming the file and the `git checkout --` that restores it
  (`_require_golden_pdf`). The guard can fail: `test_golden_books_are_all_present`
  checks the nine are present and tracked in every matrix leg, and
  `test_a_missing_golden_book_fails_instead_of_skipping` asserts the absent case
  raises while the present case returns its path. The `golden-corpus` CI job
  also fails if any skip is reported at all (`-rs` plus a grep on the summary).
- **A build is scored against the pages whose printed shape was read
  (`tests/shape_expectations.json`, `tests/shape_oracle.py`,
  `tools/shape_score.py`).** A corpus diff says that tables moved, not whether
  they got better; the oracle scores nine pages whose shape was read off the
  rendered page and gives a number that can go up and down. Measured with the
  file as written: the default build scores **1/9** and `table_seam` scores
  **2/9** - PHB p31 (16 columns, header labels recovered) joins Savage Species
  p12; DMG p317 reaches 18 columns but still misses on the lost right-half
  header labels. Running it also corrected two things: the handoff's `DMG 320`
  is the printed folio of PDF page 314 (list of numbered tables), not a PDF
  index, and PHB p325 is not `ok` merely because the seam flag leaves it
  alone - the page prints two 4-column skill tables that both builds read as
  prose. The scorer is tested cheaply in every matrix leg and exercises both
  real builds under `PDF2MD_GOLDEN=1`.
- **The page review is a gate now (`tools/pagecheck.py`).** The acceptance bar
  - every changed table compared with the rendered page - was a manual pass
  whose bookkeeping could be skipped. `--diff` converts a candidate build and
  reports, page by page, every table whose shape moved (with its old and new
  shape, and any table added or removed); `--evidence` renders the page and
  prints the candidate markdown beside the shipped page and a unified diff;
  `--status` reads a verdict sheet and exits 1 while any moved table has no
  recorded verdict. It compares against a page-marked baseline rebuilt from the
  shipped code, not against `md/`'s bytes, and it warns when `table_seam` is
  set, because a page that never elected a gutter is invisible to a diff.
  `tests/test_pagecheck.py` drives the reader, the pairing and the exit status
  (including a stale verdict that must not count), so the gate itself can fail.
- **`PINNED_PDFPLUMBER`** records which pdfplumber release produced `md/`, so a
  dependency bump surfaces as "regenerate the corpus and read it" instead of
  looking like a regression in the readers.

Fixed

- **A table's own digits are no longer page numbers.** The folio knockout looked
  for bare numbers in the bottom tenth of the page and deleted them. The PHB runs
  Table 3-2 (Advancement, page 22) down to top 712.9 on a 792-point page, so its
  last three "Class Skill Max Ranks" values lay in that band and were struck out:
  the corpus shipped `| 18th | 153,000 |  | 10-1/2 | 7th | — |`, with the XP
  column intact beside the hole. A digit that is one row of a printed column is
  now kept — `_in_digit_column` finds another digit of the same type size,
  horizontally overlapping, 3-22 points above or below, and content wins over the
  band. Measured with `tools/scan_folios.py` over the first 120 pages of all 41
  books: 1851 digits struck, none of them table digits; with the guard disabled,
  the PHB's 21/22/23 return to the struck set. Rows 18th-20th now read
  `| 18th | 153,000 | 21 | 10-1/2 | 7th | — |`.
- **A word space is not a cell break.** The small-type table pass split a line
  wherever two words were further apart than 0.45 of that line's own size. In
  eight-point text that threshold is 3.6 points, which is exactly what the space
  between two words measures, so any justified sentence in small type was six
  segments and several stacked sentences were a grid. *Player's Handbook* page 20
  emitted `3x7` out of three lines of prose about ship capacity. The tight gutter
  is now floored at `MIN_TIGHT_GUTTER = 5.0` points — wider than a space in any
  body face, narrower than the smallest real cell gutter, which measures 6.6
  points on that same page's *actual* tables. The PHB loses one "table" (180 to
  179) and the golden nine lose five; all six are one-row prose grids, verified
  against the rendered page, and no real table was lost with them.
- **A full-width line the gutter search cut in two is one line again.**
  `group_columns` groups words by side of the elected band, so a footnote or
  caption printed across the page width loses its tail whenever the band lands
  inside one of its word spaces: the head stays in the left column group and
  the tail is read as the right column's line. The tail leaked into body prose
  and the note stopped mid-sentence - *Dungeon Master's Guide* p94 shipped
  `Precipitation (normal for season) Hot, windy ... Downpour aquatic. regions
  are slightly warmer in winter.` - and the same tear truncated notes in
  *Complete Warrior* p132, *Rules Compendium* p157, *Player's Handbook* p31,
  *Dungeon Master's Guide* p95/p112/p122 and the *Epic Level Handbook* p37.
  Two fragments are rejoined when they share a baseline and type size, the gap
  between them is a word space rather than a gutter (0.6 of the type size,
  floored at nothing - a column edge measures four or five times that), and
  each half is internally as tight as prose: no gap inside an 8-9pt footnote or
  caption line is wider than 0.8 of its size, while a mis-elected box column on
  *Dungeon Master's Guide* p39 has 12.4pt spaces. The marker's own indent is
  exempt (a note's `1` or `*` is set off by a wider space than its text) but
  only at the head of a left-hand fragment, because a right half that happens
  to begin with a number is the middle of a sentence, not a note's start -
  without that, p39 welded `... 25 to` to `50 granting them based on specific
  accomplishments.` The rejoined line keeps the left fragment's column, so it
  stays in the same column group as the table it explains and the note
  collectors still see it.
  Measured with a join census (`pdf2md.layout._rejoin_cut_lines` hooked, every
  rebuilt line printed) over the eight books the tear was found in: 253 joins,
  down from 487 before the type-size and tightness guards, and all of the
  false-positive pairs on *Dungeon Master's Guide* p39 and p128 and *Epic Level
  Handbook* p24 are gone. `tests/test_layout.py` has four tests that fail with
  their guard disabled: a note split at a word space rejoins in the left column
  group, a note opening with a marker still rejoins, two real columns do not
  rejoin (p39's mis-elected band), and a right fragment starting with a bare
  number does not rejoin (p39's `50 granting`). `tests/test_page_truth.py`
  pins *Dungeon Master's Guide* p94 against the real book: both notes complete,
  and their tails no longer in the weather-table row.
- **The seam build keeps the row it used to get for free.** With `table_seam`
  on, a half-page table is recognised by how many of its lines cross the band
  (`crossings >= 2`). *Player's Handbook* page 31's right half cleared that bar
  partly by accident: the page's two footnote lines also crossed the band, and
  once the rejoin reads them as notes the count is 1, the seam flag goes off and
  the `undead 3 1+1 ...` row is folded into the spell-level header. A single
  crossing line that is one cell deeper than the rest of the block, with every
  cell sitting on a start the block repeats, is a row rather than a spanning
  label or a wrapped tail (both carry fewer segments) and now sets the seam flag
  on its own. `tests/test_tables.py` pins the row; the test fails without the
  rule, and the shape oracle stays at 3/9 with `table_seam` on.
- **Tests that read the page, not the row count.** `tests/test_page_truth.py`
  asserts both fixes against the real books' extracted text — the digit stack on
  page 22 in its own column, the invented `3x7` grid on page 20 — and each test
  disables the guard it depends on and asserts the old, wrong behaviour is
  reachable again. A test that cannot fail is decoration.

- **`Player's Handbook` Table 3-6 (page 31) is one 16-column table again.** The
  page prints the cleric's advancement grid full width, over both prose columns,
  so the elected gutter (226-295) cut it in two and the seam stitcher never had a
  pair to work with. Three separate guards were each, in turn, the only obstacle;
  all three were fixed at the table layer, so no page's reading order changed:
  * a column the table labels and then prints once now counts its users over the
    whole block, not just the rows shaped like the majority - `Special` carries
    `Turn or rebuke undead` on the 1st level row and nothing on 2nd-20th. The
    vouching row must be cell-shaped (at most three words, no comma, not a
    lowercase continuation), which is what keeps sidebar prose on page 325 from
    manufacturing columns;
  * a wrapped header label no longer welds two columns together. `Base Attack
    Bonus` is printed as one segment starting 10.1pt after `Level`, inside the
    body gutter, and that span used to swallow the x62 start the 20 rows below it
    repeat. The span is now truncated just short of a start the block repeats -
    dropping it outright was tried and fragments the p116 weapons table from 8
    columns into 5 + 3, because there the wide span genuinely is one cell;
  * a line one cell deeper than the table's rows, whose cells sit on the starts
    those rows repeat, is a row and not a wrapped tail. This is the case the
    seam creates: the cut leaves `undead 3 1+1 - -` opening with a lowercase
    word, and folding it into the label row cost 1st level its spell values and
    misaligned the two halves by a row.

  `tools/audit_pixels.py --pages 31` found the defect (`unemitted_grid`: 20 rows
  breaking at x148 beside one emitted table) and `tests/test_page_truth.py` pins
  the result against the real book: 16 columns, 20 rows, `Turn or rebuke undead`
  in the first `Special` cell, blank after, and 1st level's cantrip count back.

  Read against their pages, three of the six collateral shapes named above were
  real regressions, and the rules were scoped until only the intended one
  remained. Each scope came from an image, not from a tally:

  * *p72* prints two tables side by side: `Table 4-2: Changing Attitude`, six
    columns (`Initial Attitude` plus the five under a spanning `--- New Attitude
    (DC to achieve) ---`), and a separate three-column table beside it. The new
    rules took the left table from 7 columns to 11, because one long spanning
    header label reached into the corridor band and that was enough to call the
    whole block a table the gutter had cut. A block now needs **two or more** of
    its lines crossing the band: rows of a table printed across the seam cross it
    consistently, while a single wide line is just a wide line.
  * *p325* (the half-orc monk) has no elected gutter at all, so its skill table
    and the sidebar column beside it form one block; the relaxed column-usage
    guard let the sidebar's sentences (`this profession. But for the few who do,
    the`, `HALF-ORC MONK`, `STARTING PACKAGE`) join the skill table as two of its
    columns. That guard is now scoped to seam blocks as well.
  * A block that reaches from before the band to past it was never split by the
    corridor - it already saw the whole page - so it is excluded too.

  With those three conditions the *Player's Handbook* inventory differs from the
  shipped corpus in exactly one record: page 31's table, 10 columns to 16. Every
  other grid in the book, and all 288 tests, are unchanged.

  Run across the corpus, the same rules move five other books (3077 tables to 3076),
  so the behaviour is opt-in as `Options(table_seam=True)` and the corpus is left as
  it was - `Complete Divine` and the *Dungeon Master's Guide* re-convert byte-for-byte
  identically with the flag off, which is the guarantee that matters while the rest of
  those pages go unverified.

  Reading the *Dungeon Master's Guide*'s Table 1-1 (page 317) against its page also
  corrected a call made from the tally alone. That table prints **18 columns** -
  `District Type, Pop., Bbn, Brd, Clr, Drd, Ftr, Mnk, Pal, Rgr, Rog, Sor, Wiz, Adp,
  Ari, Com, Exp, War` - in three sections headed `Low Population`, `Average
  Population` and `High Population`. The shipped corpus emitted only the right half:
  10 columns with the correct labels and rows of bare numbers, no district names at
  all. The merge recovers all 18 columns and every row, so it is closer to the page,
  not further; what it gets wrong is the header (only the eight labels from the left
  half survive, `Pal` through `War` vanish) and the section headings, which arrive as
  data rows. That is the work the flag gates: keep both halves' header rows, and keep
  a section heading a heading.

  Every page the merge moves was then rendered and read, and the flag stays off
  because the results split three ways.

  *Closer to the page:* the two spell sheets. The cleric sheet (page 3) prints 11
  columns beside its checkbox rule - `Spell, Description, Schl, Comp, Time, Range,
  Target/Effect/Area, Duration, Save, SR, PHB` - and the corpus emits 9; the merge
  makes it 10. The exalted deeds sheet prints the same 11 and goes 8 to 9.
  Neither reaches the page, both are nearer.

  *No table either way:* page 320 of the *Dungeon Master's Guide* is index text in
  four columns. The corpus emits a 52-row, 3-column grid from it; the merge emits 57
  rows. Index columns should not be tables at all, which is a separate defect.

  *Not fit to be a default:* the rest. *Complete Divine* page 21's Table 2-2 prints
  **7** columns (`Class Level, Base Attack Bonus, Fort, Ref, Will, Special, Spells per
  Day`) and the merge emits 10. In the *Dungeon Master's Guide* the merge leaves
  Table 1-1's left half as a 57-row grid whose `Pal`..`War` cells are blank on 39 of
  those rows, because the page sets that table in three sections and the stitcher
  pairs the whole left half with whichever right-hand fragment it reached first.

  Two gates were tried against that last case, and the second was worse than the
  defect. Gating on the halves' vertical extents (an overlap of 0.6 of the taller
  half) rejected the situation the stitcher exists for: a half whose rows were
  swallowed by a merged cell starts lower down the page, and
  `test_stitch_pairs_rows_by_baseline_not_by_index` is that case. Gating instead on
  row *coverage* - the continuation has to finish at least half the longer half's
  rows - does silence page 317 (its grid narrows to the 8 columns it has ink in),
  and measured across the books it also destroyed eleven merges that were right:
  the *Dungeon Master's Guide* went from 287 tables to 298, splitting its NPC tables
  back in two (`Level|hp|AC|Melee|Ranged|F/R/W|Feats|per Day|Gear` at 40 rows became
  a 28-row 7-column table plus `per Day|Gear` fragments), the deity table on
  *Complete Divine* page 48 (`Name|Portfolio|AL|Domains|Fav Weapon|Rank`, 48 rows)
  into 24x2 and 40x4, and the monster-class table in *Savage Species* from 54x20 to
  46x11. Coverage cannot tell a continuation from a fragment: both have the same
  shape. Reverted.

  What the merge actually needs, before it can be the default, is to split both
  halves at their repeated header rows and pair section against section - page 317
  prints three sections, each with its own right-hand half, and one left half is
  being matched to one of them.

Not fixed, measured

- **Page 36** (druid companion lists) turns its `7th Level or Higher (Level -6)`
  headings into single-cell rows and leaves the last entries' other cells blank.
- **`Complete Divine` page 109** still emits the deity rowspan grid as three short
  rows (Defect 1); the pixels say the cell text is one printed block.

- **A table the page gutter cut in two no longer loses its merged cells.**
  *Player's Handbook* Table 1-1 (Ability Modifiers and Bonus Spells, page 8) prints
  one cell — `Can't cast spells tied to this ability` — across the ten spell
  columns. Twelve columns run the full text width, so the page is read as two
  fragments and the seam cut that sentence after `Can't`. Three consequences, all
  fixed, all measured against that page:
  * the right fragment's remainder begins with lowercase `cast`, which
    `_is_continuation` accepted as a wrapped label, folding five data rows into the
    header band and producing the tall header cell (claimed `rowspan=1`, bbox
    61pt deep) whose stolen ink left the emitted table 24 rows against one half's
    19. A line whose text the block prints more than once is no longer a tail:
    `Table 1-1` sets that sentence once per row it spans, so five identical lines
    reach the predicate and each stays a row of its own.
  * Geometry was tried for that rejection first, and it does not work. The seam's
    remainder hangs 19.7pt left of the line above it; a continuation that must
    fold hangs further. On page 31 the cleric table's spell header starts at x296
    and its wrapped continuation `undead 3 1+1 ...` at x258, 37.5pt left of it,
    and there the fold is right. A threshold on that hang (2pt, then 6pt, then
    12pt) rejected both folds, and the stat table printed as one run-on paragraph -
    45 rows of a class feature lost from the corpus. Repetition is the difference:
    a wrapped tail is printed once, a merged cell's value once per row.
  * a line *identical* to the one above it is a value repeated down the table, not
    its tail; five rows printed the same sentence and were folded into one cell.
  * `stitch_straddle_halves` rejoins the phrase — ink within `JOIN_GUTTER` (5pt;
    a printed column gap in these books measures 10pt or more, a word space 2-6pt)
    — and places it in the column its own leader rule stands in, leaving the
    spanned columns empty, which is the nearest GFM gets to a `colspan`.
- **Typographic rules are no longer cell content.** `pdf2md.text.is_ornament`
  already hides sidebar border glyphs; it now also hides a run of six or more
  identical dash-like characters, which is how these books draw a leader through a
  merged cell and set a spanning header. The same score row's single `—` (no bonus
  spells) is untouched, as are `2–3` and `–5`. Table 1-1 was emitting
  `| 1 | –5 | | | ———————————— | Can't |` with the leader in a cell of its own;
  corpus-wide the runs appear in 10 table rows and 32 other lines.
- **`etc. . . .` below a grid is its own row again.** A truncated table's trailing
  note begins lowercase, so it glued onto the last data row as
  `| 44–45<br>etc. . . . |`.
- The header band a straddling table carries back to its own column is rendered as
  output, so it now skips hidden rules: `Bonus Spells (by Spell Level)` rather than
  `Bonus Spells (by Spell Level) ————————————`.

- A book made of nothing but typographic rules crashed conversion. Hiding rule
  ink as cell content (above) is what exposed it: `layout._find_gutter` took the
  minimum of a column the caller had already emptied, so *Magic Item Compendium*
  raised `min() arg is an empty sequence` out of `regroup_full_bands`. Every call
  site that filters `not w.hidden` before measuring was audited; it is the only one
  that can receive no words. A page with no measurable gutter now returns `None`
  and the band is left alone.

- `tools/scan_gfm_tables.py` now flags a table whose delimiter row disagrees
  with its header (`gfm_bad_separator`). GFM parses no table in that case — the
  block renders as literal pipes — and the counter only covered data rows, so a
  corpus-wide audit could report zero invalid rows while such a table sat in it.
  The shipped corpus has none. Found by trying to make the new gate fail.
- `tools/scan_bogus_headers.py` exposes `scan_file()`, so the gate asserts the
  scanner's own count instead of restating its rules.

Added

- `pdf2md/frames.py` reads the structure a page *draws* — horizontal rules, filled
  row bars and the regions they bound — rather than inferring all of it from word
  positions. Taken in the extraction worker beside ruled-table detection and
  carried on the page record as numbers, so no pdfplumber page object outlives
  extraction (`_extract_serial` is what bounds conversion memory).
  `Options.table_frames` consults it, off by default; `tools/scan_frames.py`
  measures, book by book, what it would offer.
- `tools/audit_irregular.py` audits whether an emitted table is supported by the
  page it came from, for the cases every current check passes: it runs the real
  converter, captures the `TableBlock` each page's layout returned (so the audit
  reads the reader's claims — cell bboxes, `rowspan`/`colspan`, fill ratio —
  rather than re-deriving them from markdown), and reports `split_column`,
  `glued_header`, `thin_fill`, `prose_header`, `subtitle_row`, `dead_column`,
  `nested` and `fused_blocks`. Across the nine golden books it flags **110 of
  1,033 tables (10.6%)**, almost all of them `split_column` (54) and `thin_fill`
  (54): *Cityscape* p145 reads `| d% Encounter | Number CR | 3 |` at fill 1.00 where
  the page prints five columns, the *Player's Handbook* p162 load table `Strength
  Score Light Load` (five printed columns, three emitted), the *DMG* p105 hireling
  table `Hireling | Per Day` twice across the page (four printed columns, two
  emitted). All three pass every count-based check in this repository; each was
  confirmed against the PDF's word positions, not against the tool. See
  `tools/README.md`.

- `tests/test_tables.py` pins the seam behaviour on Table 1-1's measured geometry:
  the phrase the gutter cut rejoins into the column its leader rule stands in, two
  numbers the gutter divides stay two cells, and the continuation guards hold in
  both directions — a line the block prints twice is a row, a tail that hangs
  37.5pt left of the line above it still folds. A future relaxation of
  `JOIN_GUTTER`, the repetition rule or the rule-hiding predicate therefore fails
  loudly rather than silently re-shredding that table. `tests/test_text.py` pins
  which dash runs are ink and which are words.
- `tests/test_frames.py` pins the module against the geometry measured from
  *Dungeon Master's Guide* page 96 — three blocks 151pt wide, rules every 20.8pt,
  a caption 11pt outside the box it titles — and converts a fixture serially and
  in parallel, so the record has to survive pickling to reach layout at all.

### Corrected

- **A drawn region's period is not its row height.** The first frame notes read a
  region ruled every 20.8pt over 10.4pt text as one holding two-line cells — the
  wrapped-row class, written into the file. At DMG page 96 not one of twelve text
  lines lands on a rule: the bars mark every *other* row, the way these books
  shade long tables. A `split_rows` check built on that reading flagged
  *Cityscape* page 8, whose `d%`/Alignment table is emitted correctly as ten
  one-line rows; the check is removed and the numbers in `tools/README.md` are
  restated as periodicity, not row height. Row structure has to come from the
  rows; the drawing says where a block is and how wide it is.
- *Cityscape* p80's `Base Attack Level` header, first cited here as two column
  names merged into one cell, is not: the page sets `Base`/`Attack`/`Level` on
  three lines over a single column. What that table really suffers is different —
  it emits twice on the page, as a 3×6 and a 5×11, so its rows were split across
  blocks. Checked against the ink, not against the heuristic.
- `Frames.row_pitch` took the widest region on the page, so a table was judged
  against a neighbouring block's striping; it now takes a y-band and answers with
  the median of the regions inside it.
- Regions were grouped by x-extent alone, so two tables stacked in one page
  column merged into a single region whose edge list jumped from one grid to the
  other and reported a period belonging to neither. `Frames.from_page` now splits
  a region across a void wider than three of its own periods — while keeping the
  one-period gap a real table leaves where a cell spans rows, which is what broke
  the first attempt at this (DMG p96) — and `row_pitch` returns 0.0 when the
  regions sharing an x-range disagree by more than 1.5×, rather than averaging
  them into a fiction. `tests/test_frames.py` pins both.


Measured, and not shipped as a fix

- Wiring `table_frames` as a header veto — drop a leading table row whose ink sits
  above a box the page starts below it — was tried and rejected. It vetoed genuine
  header rows (Cityscape's `Weekly Net`, a data row of a snaking DMG table) and
  still missed the page 96 caption it was written for: by the time `tables.py`
  holds a *row*, that row's ink spans all three ruled blocks, because fusing them
  is the defect, so coverage against any one block is 11% and no predicate on
  fused rows can see past the fusion. The scan says the information is worth
  having — 132 of 139 DMG captions lie outside every drawn region, and 187 of its
  regions are ruled at twice the line frequency (which, see below, is striping and
  not row height) — but it has to be consulted upstream of
  row formation, as the column-group partition. See `tools/README.md`. The option
  stays, off, with this recorded.
- Two defects in `frames.py` surfaced while measuring it. Regions were judged
  regular by the spread of their spacing, which discarded two of page 96's three
  blocks because a printed table omits a rule where a cell spans rows — now a
  median-relative test, tolerant of the occasional tall band. And a region merely
  *touching* a line's x-range counted as that line's box, so a header was judged
  against its neighbour block and read as hanging outside it.
- `tools/scan_frames.py` opened each book once and was killed by pdfplumber's
  per-page object retention on the full corpus; it works in page batches now, the
  way `_extract_serial` does.
- **The dead ends are tests now (`tests/test_dead_ends.py`).** `HANDOFF.md`
  records seven measured rejections — the vertical-extent overlap ≥0.6 pairing
  gate, the row-coverage ≥0.5 gate, promoting rows by segment count or
  `>= fullest`, gating only the `deep` row promotion, grouping column starts in
  line order, cutting a straddling span into touching pieces, and detecting
  leader rules via `w.hidden` — but prose is not a safeguard: a refactor that
  revives one of them fails nothing. Each is now an executable claim about the
  converter's own functions: what the shipped code does with the input the
  heuristic was tried on, plus, where the rejected rule can be revived with a
  `monkeypatch` (`STRADDLE_PULL`), the wrong output it produced
  (`["Level Base", "Fort", "Special"]` at pull 0, three columns for a four-column
  table). Each test was shown to fail when its rule is mutated back in: making
  the deep promotion `>= fullest` breaks the footnote test; making the column-use
  guard unconditional breaks the band test; unsorting the start grouping breaks
  the line-order test; re-adding the overlap or coverage gate to the stitcher
  breaks both stitcher tests. A completeness test maps every `## Dead ends`
  bullet in `HANDOFF.md` to its `test_dead_end_*` function by name, so a dead end
  cannot be dropped from the handoff or left without a test. No converter
  behaviour and no corpus changed.
- **A table printed in sections is paired section by section
  (`pdf2md/tables.py`).** The DMG's Table 1-1 (p317) prints one grid in four
  population sections, each with its own title, its own header row and the
  `Total` set over the `Pop.` column. The left half arrived as one 57-row grid
  and each right half on its own, so the stitcher paired the whole block with
  whichever right fragment shared the most baselines: only the High section
  paired, the other three right halves were emitted a second time beside the
  merged grid, and the header kept only the left eight labels. The stitcher now
  splits a block at its repeated header rows, pairs each section with its own
  right half, keeps each section's caption and folds the `Total` over `Pop.`
  into the header cell as `Total<br>Pop.`. Measured on the page: four 18-column
  tables of 13/11/17/6 data rows, all 18 header labels, the four captions
  intact. The oracle scores `table_seam` **3/9** now (it was 2/9).
  * The split is deliberately narrow: it fires only when the repeated rows look
    like column labels, a section has at least one row of its own, and the
    sections map one-to-one onto distinct right halves. A table that merely
    repeats its header down a page and has no right neighbour - the DMG's trap
    and scroll tables, the playing-card grid - is still one table; the first
    version of the rule emitted a caption per page-quire of rows for nothing.
    Both false positives it produced (Rules Compendium, 3.5 Update Booklet) and
    a third on DMG p239 were caught by the golden corpus and are pinned by
    `test_a_repeated_header_with_one_right_half_is_not_split`.
  * The default (shipped) build is byte-identical: `md/` is untouched and
    `tests/test_golden_corpus.py` passes all 16 checks. `table_seam` stays off
    by default, as before.

## 0.2.2 - 2026-12-29

Page-layout fixes rather than table fixes: the malformed tables that were left in
the sample-book conversions share one cause — a page whose two columns were never
recognised — and the tables that were cut in half share its opposite, a page whose
columns *were* recognised and a table that ignores them. No breaking API or
CLI changes: every `Options` field and command-line flag of 0.2.1 keeps its
meaning. `md/` is regenerated.

- **A gutter is also found from where the ink stops, not only from where it is
  absent.** `detect_gutter` trusted a band `min_gap` (12 pt) wide that no text row
  crosses, but a genuine gutter can be broken into smaller fragments by a handful
  of lines that overhang it, and then the whole page is read as a single column:
  each output line carries the left column's sentence jammed into the right
  column's, and the borderless-table reader sees the column gap as a table column
  and fabricates a header out of two unrelated sentences. Complete Divine page 27
  has an 18 pt gutter cut to runs of 9 and 3 pt by the sidebar headings
  REQUIREMENTS and CLASS SKILLS beginning 10 pt into it, which is what produced
  that book's last bogus header (`| Blighter Spells Prepared (...) | church
  inquisitors that investigate |`). The new `_seam_gutter` fallback looks for the
  place many rows end and many rows begin at the same pair of positions, which is
  independent of how narrow the gap is — and which a word space is not, because a
  word space lands at a different x in every line. (Reported against the shipped
  corpus: bogus-header tables 4 -> 3, rows reading as wrapped prose 118 -> 82,
  and Complete Adventurer's introduction no longer interleaves its two columns.)
  An audit of the corpus (`tools/audit_columns.py`, 6,253 pages over 41 books)
  found the band search splitting 5,408 pages (86.5%), the fallback rescuing 265
  more (4.2%), and 580 left as single-column. Rules Compendium page 18 read
  `# Attacks of Opportunity PROVOKING ATTACKS` with `actively OF OPPORTUNITY
  avoiding attacks` inside its sentence, and Savage Species page 158 read `three
  wise identical with fear as cast by an 8th-level sorcerer (save times per day`;
  both now read correctly.
- **The fallback is guarded against the layouts that look like columns and are
  not.** Each side must hold a quarter of the page's words and average 60 pt of
  ink per row, so a contents page's dot-leader strip and a page-number column are
  not taken for a column; and neither side may be segmented at gutter width in
  most of its rows, so the cell boundaries of a wide table — which align exactly
  as column edges do — cannot split the page in two (Tome of Battle's class
  tables are that shape). `tools/audit_columns.py` measures the decision with an
  edge-alignment method of its own instead of the converter's rule, because a
  survey that reuses the code under test cannot find its blind spots.

## 0.2.1 - 2026-12-29

Table-shape fixes for the malformed tables in the sample-book conversions
(Monster Manual, Player's Handbook, 3.5 Update Booklet), plus the corpus
scans that measure them. No breaking API or CLI changes: every `Options`
field and command-line flag of 0.2.0 keeps its meaning, and only the
Markdown the table readers emit is affected. `md/` is regenerated.

- **Stat matrices survive tall wrapped rows**: a monster stat table whose
  Skills or Feats cell wraps over many lines is no longer split in two at
  the row gap, and the rows under the gap (including a bold colon-less row
  label such as `Environment`) join the table above instead of becoming a
  fragment table with a data row as its header. (Reported against the
  Monster Manual: 37 malformed stat tables -> 1.)
- **Contents blocks**: a contents heading printed white on the cover band
  (the 3.5 Update Booklet's "Table of Contents") is no longer knocked out
  with the other margin decoration, so the whole contents block is found
  and dropped instead of leaking its page-number column into the adjacent
  prose as a bogus digit table; a contents heading sharing its baseline
  with another column's text is recognized as the heading of its own
  column, and leftover entries in foreign columns must carry a page
  reference to be swept, so short prose fragments ("No.", "popular
  product.") are no longer dropped with the block.
- **Wide class tables keep their tail columns**: the virtual column corridor
  no longer cuts a page where a class table's rightmost value columns leave a
  word-free band down the page. Those columns now stay attached to their table
  instead of becoming a second table of orphan columns, and the table is no
  longer left with a fabricated header: Tome of Battle and Tome of Magic
  together went from 10 malformed tables to none. The refusal stands aside
  where the same x is genuinely a column boundary - on the Book of Exalted
  Deeds' Vassal of Bahamut page the prose/sidebar split sits at the class
  table's column edge - so the corridor weighs how much running text lies
  beside it before refusing.
- **Multi-line headers fold, captions do not**: when several bold lines sit
  above a grid's first data row they fold into one header row
  (`Base<br>Attack Bonus`), instead of a header row followed by body rows
  holding half a column name each. A numbered caption above that run
  ("Table 1-1: The Crusader") is left in the prose, where the page prints
  it, rather than being read as the header row.
- **Headerless tables stay headerless**: a table whose every row opens with a
  colon-ended label (`Hit Dice:`, `Speed:`) is a stat block rather than a
  headed table, and a table of one row has nothing to head; both now render
  every row as data, so GFM stops printing the first stat line as the column
  names (Monster Manual III: 2 malformed tables -> 0).

## 0.2.0 - 2026-12-29

Borderless-table reading, folio removal and the audit/CI tooling. No breaking
API or CLI changes: every `Options` field and command-line flag of 0.1.0 keeps
its meaning, and the new readers are gated by the same existing
`table_strategy` switches.

### Added

- **Indexed roll and lore table reader**: digit-indexed tables whose prose
  cells wrap (monster lore tables, d20 hook tables, reputation lists) are read
  as one table with a two-cell header line where one is printed. A headerless
  run renders as an HTML table whose every row stays a data row, since GFM
  pipe tables have no headerless form. Numbered note chains below or beside
  other tables share this shape and are still filed as footnotes.
- **Virtual gutter split**: two text streams fused on shared baselines with no
  visible gutter between them - a table set beside prose whose lines end in
  digits, which defeats the gap-based sidebar split - are cut apart at the
  word-free corridor that runs between them, and a stream cut off this way
  gets its own borderless-table pass, so a table fused with the prose beside
  it is still read as a table.
- **Folio removal**: oversized decorative folios sharing a baseline with the
  last body line, doubled-digit overprinted folios, trailing folio words on a
  shared baseline, and body-sized folios printed on the last body line's
  baseline beside a border glyph are all removed without taking body text
  with them.
- **Numbered-entry paragraphs**: run-in numbered lists (domain spell lists)
  read as one paragraph per entry, with wrapped continuations rejoined to
  their own entry, driven by the step of the numbers and a short caption
  above the first one.
- **Corpus audit tooling** in `tools/`: batch conversion of a PDF list with or
  without page markers, book-by-book corpus comparison, a per-page word-loss
  audit across two marked corpora, a print-junk sweep (contents lines, folio
  remnants, recurring running headers), and a scan for prose paragraphs shaped
  like a fused roll table. Development aids; linted but not run by CI.

### Changed

- **Borderless aligned tables** keep rows whose cells print at varying gaps in
  one table: the column pattern most rows share is read as the table's shape,
  so a lone wider row (a single-value roll in a list of ranges) no longer
  folds the grid into one column, a trailing tight row is not dropped from its
  table, and an offset header no longer stretches a neighbouring column's left
  edge over the column beside it.
- **A table wider than one column is stitched back into one table.** A page is
  read column by column, so a table set across the full text width is *found* as
  two fragments, one per column: the Player's Handbook's TABLE 1–1 (twelve columns
  on a two-column page) printed the left half's six columns as one table and the
  right half's six as another, and because the halves sit in different columns they
  were emitted where each happened to fall — the right half between two bullet
  lines, cutting "(Exceptions: Off-hand attacks receive only one" away from its own
  sentence. `stitch_straddle_halves` reunites two fragments that sit in different
  columns, overlap vertically and share row baselines, and where at least one
  carries ink inside the band that supposedly separates the columns: the boundary
  between the halves is a table column gap, not a gutter. Two tables set side by
  side keep their distance from the band and are left alone: the first false pair the
  guards accepted were two Complete Mage tables that were never halves, so the
  intrusion test demands ink *inside* the band, not merely close to it. The same
  malformation runs through the spell-relation booklets, whose twelve-column sheets
  printed one table per page column, so `Spell Sheet Wizard` listed each spell with
  nothing but its short description: the School, Components, Casting Time, Range,
  Target, Duration, Save, SR and page columns now sit in the row they were printed
  on (24 tables -> 12 in that book). Merged cells are undone as they are found: a
  cell that repeats one line over several rows held a merged cell whose rows the cut
  swallowed, so the copies are spread back down into the empty rows.
- **A header band stranded by that cut follows its table.** Table 1–1 prints
  "Bonus Spells (by Spell Level)" above its right-hand columns; read as prose in the
  right column, it was emitted at the head of that column — between the bullet and
  the sentence it had just cut. A stitched table now carries the short,
  unpunctuated lines above its right half with it, printed above the table.
- **Words that overrun a borderless grid are no longer dropped.** A text-detected
  table's grid ends where the ink the header row revealed says it does, and `_build`
  threw away any word whose centre fell outside that box - even a word on a row the
  table had already claimed. Table 1-1 is the case in miniature: its merged cell reads
  "Can't cast spells tied to this ability", but "Can't" sits at 317-334 pt, past the
  left half's last column edge, so the shipped corpus printed "cast spells tied to
  this ability" and dropped the only word that makes the sentence say anything. A word
  is kept only when its own line was claimed as a table row, so prose beside a table
  stays prose, and a ruled grid - which has drawn borders to fall outside of - still
  rejects it.

- **A table with blank positions stays a pipe table.** Recovered halves leave holes:
  the rows a merged cell spans have no value in the columns that cell covers. The
  renderer read any hole as a span-shaped table and fell back to HTML, which turns a
  readable twelve-column pipe table into a wall of `<td>` tags and shortens every row
  it skips (`html tables` 236 -> 471 before this, and the stitched rows rendered with
  fewer cells than their header). A grid whose cells never span is plain whatever
  holes it has, so an empty position now prints as an empty cell; HTML output also
  stopped escaping apostrophes inside cells, which had turned "Bear's Endurance" into
  `Bear&#x27;s Endurance`.

- CI: the lint job covers `tools/` as well as `pdf2md` and `tests`; the pytest
  job reports coverage and fails below 90%.

### Fixed

- Remaining page losses found by full-corpus audits: footnote definitions are
  no longer harvested from the rows of a table that straddles the column
  gutter, sidebar-border ornament glyphs are dropped from the text while still
  shaping the layout, and front-matter and folio remnants are caught on more
  layouts.
- The real-PDF smoke suite no longer fails on one-page documents (its page
  split skipped the only page).

### Development

- Heuristic unit tests per reader module, and a real-PDF smoke suite that
  converts any PDFs placed in the repository root end to end (serial vs
  parallel identity, unmapped glyphs, footnote-reference resolution).
- reportlab is capped below 6 on Python 3.10+ so a future reportlab major
  cannot break the test fixtures before it is checked (5.2.0 verified).

## 0.1.0

Initial published version: ruled and borderless table readers, stat-style
matrices, section-headed reference tables, snaking strip tables, footnote
collection, contents/index and front-matter stripping, running-header and
folio removal, parallel page extraction.
