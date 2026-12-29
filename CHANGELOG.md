# Changelog

Notable changes to `pdf2md`. The package reads its version from the
installed distribution metadata (`importlib.metadata`), so the version here
tracks `pyproject.toml`.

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
