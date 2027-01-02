# Output audit — tables, footnotes, prose

Slice #6: the converter was exercised over the whole 41-book corpus in `md/` and
the outputs were audited for (a) messed-up tables, (b) absent or incorrect
footnotes and (c) garbled prose. Every number below was measured on this tree
(default build, `pdfplumber==0.11.11`); flags were followed back to the rendered
page before being recorded as defects.

Re-run the mechanical side with:

```sh
.venv/bin/python tools/scan_gfm_tables.py md
.venv/bin/python tools/scan_bogus_headers.py md
.venv/bin/python tools/scan_junk.py md
.venv/bin/python tools/scan_digit_runs.py md
```

## Summary

| Area | Measured | Verdict |
|---|---|---|
| GFM table syntax | 3077 tables, 34438 data rows, **0** bad rows, **0** bad separators | gate holds |
| Tables read as prose | 89 rows (`gfm_prose_rows`, ceiling 110) | known, ceiling holds |
| HTML fallback tables | 236 tables, 46 `<th>` rows | known |
| Bogus headers | 3 (`scan_bogus_headers`) — DMG, Epic Level Handbook, Monster Manual | known |
| Tables with an empty header cell | **602 of 2813** plain GFM blocks | largest open class |
| Footnote definitions | **444** definitions, **303** referenced labels | 141 never referenced |
| Footnote references | 0 dangling (every reference is defined) | gate holds |
| Truncated footnote definitions | **48** end without terminal punctuation; **11** end on a dangling function word | **open defect** |
| Footnote continuations stranded in body text | **1 confirmed** (DMG p94), **1 in a split table row** (CW p132) | **open defect** |
| Bare-number lines leaked into prose | 22 across 6 books | known, smallest class |
| Fused-digit-run paragraphs | 107 flagged | mostly known tables-as-prose |

## (a) Messed-up tables

The syntax gates hold: no malformed rows, no missing separators, and `bogus_headers`
stays at 3 (the DMG/ELH/MM stat-label headers already logged).

The largest open table class is **empty header cells**: 602 of 2813 plain GFM
blocks have at least one empty header cell (`| | | ... |`), so a reader sees a
grid whose column names are blank. This is the `split_column` / `glued_header`
family `tools/audit_irregular.py` reports (91 of 691 blocks flagged).

`scan_gfm_tables` reports **89 `gfm_prose_rows`** — GFM rows whose cells read as
wrapped prose (more than one long, mid-sentence cell). Ceiling is 110, so the
gate holds, but the rows are still wrong: `Book of Exalted Deeds` (lines
2326-2336, 2691-2692, 3093, 3541), `Dungeon Master's Guide` (1853, 3055, 6713,
7866-7867, 8697, 10970-10977, 15695, 19246-19247), `Complete Warrior`
(4835-4847) and others. These are the same class the handoff lists as open
(PHB 36/39, Complete Divine 109, DMG 314/320, PHB 72).

`scan_digit_runs` flags **107 paragraphs** carrying a digit-led run — the
signature of a roll table read as prose. Most are known (`Unearthed Arcana`
variant lists, `Savage Species` monster-class grids, `Spell Compendium`,
`Complete Warrior`). None is a new regression.

## (b) Absent or incorrect footnotes

**No dangling references**: every `[^label]` in the corpus resolves to a
definition (the golden gate checks this).

**141 of 444 definitions are never referenced.** 30 in Epic Level Handbook,
22 in DMG, 10 in Monster Manual, 8 in Rules Compendium. Some are definition-only
notes (a note printed without a corresponding marker in the body), but the
shape means a marker the resolver failed to attach or a reference the renderer
lost. This needs a page read to split genuine print-only notes from lost refs.

**48 definitions end without terminal punctuation.** Of those, **11 end on a
dangling function word** (`to`, `of`, `the`, `from`, `ignore`, `Each`, `not`,
`do`). A footnote that stops mid-sentence is an incomplete footnote. The
confirmed cases:

* **DMG p94, `[^p94-1]` and `[^p94-2]`** — printed full-width lines below
  Table 3-23, so the page gutter cuts each in two. The collector keeps only the
  left slice as the definition and the right slice is welded into the body. Only
  the *first* line of each note survives; the wrapped continuation is lost.
* **Complete Warrior p132** — notes 1 and 2 lose their final words
  (`unfriendly) unless otherwise noted.`, `description in the Player's
  Handbook.`); those words are welded into the table row above
  (`md/Complete Warrior.md:6624`).
* **Player's Handbook p257 `[^p257-1]`** (`…connection to`) — also matches a
  table row's value at `md/Player's Handbook.md:23005`.

The same truncation shape appears in `Book of Exalted Deeds` (p34-3, p41-2),
`Complete Divine` (p11-0, p24-0, p121-star), `Complete Mage` (p126-star),
`Epic Level Handbook` (p140-2, p315-star), `Savage Species` (p32-1),
`Tome of Magic` (p137-1, `[^2]`), `Unearthed Arcana` (p56-1, p203-1) and
`Fiendish Codex I/II`. Several are benign (a heading-like final word, e.g.
`Described under ring of instant escape`, `Races of Stone`, `Feeblemind`), but
the dangling-function-word group is not.

**Root cause (DMG p94):** the footnote collector only accepts lines that
`order.group_line` places in a single column group, and `regroup_full_bands`
leaves the page alone for a cluster of fewer than four rows. A page with a
full-width note (a single run of words crossing the gutter at small type in the
footnote zone) is read as two separate column lines, so the second half never
joins the note and instead gets emitted as body text. This affects any page
whose footnotes are printed across the full width rather than confined to a
column.

## (c) Garbled prose

`scan_junk.py` is clean except for **22 bare-number lines** across 6 books
(Player's Handbook II 9, Savage Species 7, Epic Level Handbook 3,
Monster Manual 3, Player's Handbook 2, Monster Manual III 1) — leftover page
folios or index numbers in running text.

The DMG p94 case in (b) is also a prose defect: `… Precipitation (normal for
season) Hot, windy Thunderstorm, snowstorm3 Duststorm Windstorm, blizzard4,
hurricane, tornado Downpour aquatic. regions are slightly warmer in winter.`
(`md/Dungeon Master's Guide.md:5549`) is the table row welded to the two
orphaned footnote tails. `Complete Warrior` line 6624 shows the same welding.

No other new garbled-prose class was found; the known fused roll tables and
merged-cell holes remain as recorded.

## Status after slice 6

**Fixed: full-width footnotes and captions torn at the gutter.** `group_columns`
now rejoins a line the gutter search split at a word space (`_rejoin_cut_lines`
in `pdf2md/layout.py`). Verified against the rendered pages: *Dungeon Master's
Guide* p94 both notes complete (`Temperate includes forest, hills, marsh,
mountains, plains, and warm aquatic.`), *Complete Warrior* p132 both notes
complete, *Rules Compendium* p157 both notes complete (including the `force`
word that spanned the band), *Player's Handbook* p31's stray note now a proper
footnote, *Dungeon Master's Guide* p38 XP-table notes complete, *Monster
Manual* p69's dragon-reach row extended with its tail. Guards proved by tests
that fail with them disabled: two real columns do not rejoin (DMG p39's
mis-elected band), a display heading beside column text does not rejoin (BoED
p4 was losing a sentence), and a right fragment opening with a bare number is
mid-sentence (DMG p39 `50 granting ...`).

A join census over the eight books the tear appears in counts **253** joins
(hooked at `layout._rejoin_cut_lines`), down from 487 before the type-size and
tightness guards. Correct joins include DMG p94/p95/p112/p115/p122, PHB/MM/ELH
tables and Tome of Magic p11/p30/p40 (where the same tear had mangled the
prose).

**Still open at the end of slice 6** (unchanged from the measurements above):
empty header cells (602), unreferenced definitions (141), bare-number lines
(22), digit-run paragraphs (107), and the *Rules Compendium* p157 over-absorbed
note (`[^p157-2]` holds the `Checked:` / `Knocked Down:` / `Blown Away:`
paragraphs - the continuation test admits a 10.99pt gap).

## Recommended fix order

1. **Rejoin full-width footnote lines** (DMG p94 class): treat a small-type line
   in the footnote zone whose words span the gutter as one footnote line, not
   two column lines. This is the same root cause for the CW p132 truncations and
   would clear the 11 dangling-word endings. Regression tests: DMG p94
   (`Temperate includes forest, hills, marsh, mountains, plains, and warm
   aquatic.`), CW p132 notes 1 and 2 intact.
2. **Empty header cells** (602 tables): report as a separate pass, start from the
   `audit_irregular` flags.
3. **Unreferenced definitions** (141): audit whether the marker is absent from
   the body or the resolver dropped it, book by book.
