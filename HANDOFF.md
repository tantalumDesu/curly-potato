# Handoff — table fidelity work

Branch `arena/f520c4c4-curly-potato`. **PR #25 is merged** into `main` (`4f09e04`, whose
second parent is `e4acf40`), so this branch has no open PR; new work needs a new one. The
only commits the branch has that `main` lacks are these handoff notes — everything below
describes code that is already in `main`.

Arena's branch banner may still read `pr_open` for this session; `gh pr view 25` says
`MERGED`. Trust GitHub.

## State, in one paragraph

The converter, its tests, the audit tools and the 41-book corpus in `md/` are all merged.
`md/` is **byte-for-byte unchanged** by the last two rounds: the page-gutter seam merge
that fixes *Player's Handbook* page 31 ships behind `Options(table_seam=False)` (default
off), because reading the pages showed the same rule damages tables that are currently
correct. 301 tests pass (`PDF2MD_GOLDEN=1`, nothing skipped), `ruff` is clean, the corpus
byte gate holds.

## The one unfinished piece, precisely

`table_seam` cannot become the default until **wide tables that are set in stacked
sections** are paired section-against-section. Today `stitch_straddle_halves` picks one
candidate half per fragment, so a 57-row left half is matched with whichever right-hand
fragment it reached first.

* Reproduce: `convert_pdf("Dungeon Master's Guide.pdf", Options(page_markers=True,
  workers=1, table_seam=True))`, page 317 (PDF page 317, folio 317). Table 1-1 prints
  **18 columns** in three sections headed `Low Population`, `Average Population`,
  `High Population`, each repeating the header row, each with its own right-hand half
  (`Pal|Rgr|Rog|Sor|Wiz|Adp|Ari|Com|Exp|War`).
* Current output with the flag on: one 57-row grid with 8 filled columns plus 10 columns
  whose header never prints and whose cells are blank on 39 of 57 rows; the right-hand
  halves still emitted separately as 14x10, 12x10, 7x10.
* Wanted: three tables of 18 columns with complete headers, section headings kept as
  headings (not rows). That means splitting **both** halves at their repeated header rows
  before pairing (see `_split_at_new_tables`), then pairing on shared baselines per
  section.
* After that, the default flip requires a full 41-book regeneration (~50 min,
  `tools/convert_list.py`), a fresh `tools/table_inventory.py` run against the baseline
  **3077 tables**, and a page-by-page read of every grid whose shape moved — the same
  pass that found the defects listed below. Update the budgets in
  `tests/test_golden_corpus.py` only from measured numbers.

## Acceptance bar (set by the user, still in force)

The mechanical half of the first bullet is now a tool: `tools/pagecheck.py`
(`--diff` lists every moved table by page, `--evidence` renders the page beside
both outputs, `--status` exits 1 until every moved table has a verdict in the
sheet, see `tools/README.md`). Reading the page is still yours; the sheet is
what stops the pass being skipped.

* Nothing ships until every changed table has been **compared with the rendered page**.
  A changed shape that has not been read against its image is not shippable. Row counts
  are not evidence; "the gate passes" is not evidence.
* Measured rejections must be recorded in `CHANGELOG.md`, not silently retried.
* A gate that cannot fail is decoration: tests that assert a guard must also show the
  unguarded output is reachable.

## Ground truth already read (do not re-derive)

**Three corrections to this table, found by scoring it with
`tests/shape_expectations.json` (see `tools/shape_score.py`):**

* `DMG 320` is a **printed folio**; the PDF page index is **314** (the *List of
  Numbered Tables* page). Its index text is emitted as a 3-column table of 51
  rows plus a 2-column one — not the "52×3 pseudo-table" this table said.
  Every other row here is a PDF index.
* `PHB 325` is **not `ok`**. The flag leaves the page alone, but the page prints
  two 4-column skill tables (half-elf and half-orc starting packages) and both
  builds read them as prose. "Unchanged by this flag" was recorded as "fine".
* `DMG 317` prints **four** sections — `Low Population` (13 rows), `Average
  Population` (11), `High Population` (17), `Special` (6) — not three, and the
  table is 18 columns wide across them. The seam build now reads it as four
  sections of 18 columns each, with the right-half labels (`Pal` … `War`) and
  the `Total` printed over `Pop.` kept.

Measured scores with the tables and options as they stand (pdfplumber 0.11.11):
**default 1/9** (Savage Species p12 only), **`table_seam` 3/9** (adds PHB p31
and DMG 317). The stitcher splits a block at its repeated header rows and pairs
each section with its own right half, so DMG 317's four sections come out as
four 18-column tables with their captions and `Total<br>Pop.`.

| Page | Printed | Shipped `md/` | With `table_seam=True` |
|---|---|---|---|
| PHB 31 | 16 cols × 20 rows, `Special` = `Turn or rebuke undead` once then blank | folded header, 10 cols | **exact** |
| PHB 72 | two tables: 6 cols (spanning `— New Attitude (DC to achieve) —`) + a separate 3-col table | 7 cols | 11 cols (welds both) |
| PHB 325 | skill table beside a sidebar column; page elects **no** gutter | ok | sidebar prose becomes 2 columns |
| DMG 317 | 18 cols in 4 sections; right half only in `md/`, no district names at all | 10-col right half | four 18-col tables (13/11/17/6 rows), captions + all 18 header labels, **exact** |
| DMG 320 | index text in 4 columns — not a table | 52×3 pseudo-table | 57×3 pseudo-table |
| Complete Divine 21 | Table 2-2: **7** cols × 10 rows | 6 cols (loses `Spells per Day`) | 10 cols |
| Savage Species 12 | Table 2-2: 6 cols × 27 rows | ok on that page | changes land on the monster-class tables (54×20 → 46×11) |
| Spell Sheet Cleric 3 | 11 cols beside the checkbox rule × 27 rows | 9 cols | 10 — closer |
| Spell Sheet Exalted Deeds 1 | 11 cols | 8 cols | 9 — closer |

## Dead ends — measured, do not retry

* **Vertical-extent overlap ≥ 0.6** as a pairing gate: rejects the case the stitcher
  exists for (a half whose rows were swallowed by a merged cell starts lower on the
  page). Broke `test_stitch_pairs_rows_by_baseline_not_by_index`.
* **Row coverage ≥ 0.5 of the longer half** as a pairing gate: silences DMG 317 but
  split 11 correct merges (DMG 287 → 298 tables; NPC tables back in two; Complete
  Divine's 48-row deity table → 24×2 + 40×4; Savage Species 54×20 → 46×11). Coverage
  cannot tell a continuation from a fragment.
* Promoting rows by segment count or `>= fullest` — promotes footnotes. The working rule
  is exactly one cell deeper, ≤3 words per cell, starts on repeated positions.
* Gating the `deep` row promotion alone: the collateral came from the straddle
  truncation, not `deep`.
* Grouping column starts in **line** order (collapsed 330 starts into one group). Sort
  before chaining a distance test.
* Cutting a straddling span into touching pieces (clustering welds within 2.0pt). Pull
  the end back with `STRADDLE_PULL` instead.
* Detecting leader rules via `w.hidden`: never fires on PHB 72; the dashes are ordinary
  glyphs.

## Environment — the sandbox loses `build/` and `.venv`

Rebuild first, and **check `git log --oneline -1` before concluding work is lost** (this
session's sandbox was swapped twice; once it also wiped the index, which `git reset
-q e4acf40` fixed with the tree intact):

```sh
python3 -m venv .venv
.venv/bin/pip install "pdfplumber==0.11.11" pypdfium2 pillow numpy pytest ruff reportlab
.venv/bin/ruff check -q . && PDF2MD_GOLDEN=1 .venv/bin/python -m pytest -q tests/   # 301 pass
```

* **The clone is shallow** (`.git/shallow` exists), so local graph arithmetic lies:
  `git log origin/main..HEAD` listed all 53 branch commits as unmerged even though
  `4f09e04`'s second parent *is* `e4acf40`. Check containment with the API
  (`gh api "repos/{owner}/{repo}/commits?sha=main&per_page=3"`), and remember that
  `HEAD` in `compare/main...HEAD` means the default branch, not your checkout.
* One book takes ~50–90 s. Page-marked conversions need `workers=1` (the straddle
  stitcher is order-dependent). `convert_pdf` has no page-range option.
* Scripts placed under `build/` need a `sys.path` insert to `import pdf2md`.
* `tools/table_inventory.py` takes **files**, not a directory: `tools/table_inventory.py
  build/x/*.md --json build/inv.json`.
* `Cell` has no `.text` (use `_plain`); `pytest --timeout` is unsupported; patch imported
  names as `pdf2md.convert.X`, not `pdf2md.X`.

## Files that matter

* `pdf2md/tables.py` — column detection and the seam. `find_aligned_tables(..., band=)`
  only receives the page's elected corridor when `table_seam` is on; `_aligned_table`
  gates the straddle truncation (`STRADDLE_PULL`), the wrapped-header span rule and the
  relaxed column-usage guard on `seam` (≥2 block lines crossing the band, and the block
  not spanning from before the band to past it). `_merge_halves` builds the merged grid;
  `stitch_straddle_halves` now tries candidates in order of shared baselines and can
  decline a pair (`None` → both halves emitted separately).
* `pdf2md/convert.py` — `Options.table_seam`; three `find_aligned_tables` call sites
  (~597 and ~798 pass `pr.gutter` when the flag is on, ~871 the sidebar call passes none).
* `tests/test_page_truth.py` — page truth from the real books, incl.
  `test_real_page_31_table_3_6_is_one_sixteen_column_table` (asks for the flag) and
  `test_real_page_31_widening_is_opt_in` (pins the default grid so flipping the default
  has to delete a passing test).
* `tests/test_golden_corpus.py` — byte and budget gate over `md/`.
* `tools/` — `table_inventory.py`, `audit_pixels.py` (`--pages 31`), `scan_folios.py`,
  `convert_list.py` (bulk regeneration).
* `CHANGELOG.md` — the full running account, including every measured rejection.

## Baselines

* Corpus: **3077 tables**, `gfm_bad_rows 0`, `bogus_headers 3`, `gfm_prose_rows 89`,
  `gfm_data_rows 34,438`, `gfm_columns 11,854`, `html_tables 236`.
* *Player's Handbook*: 179 tables. With the flag on: 179 tables, one shape changed
  (p31 10→16 columns).
* Known open defects, unchanged: PHB 36 (druid headings as rows), PHB 39 (phantom
  columns), Complete Divine 109 (deity rowspan collapsed), PHB 72's `Disable Device`
  table (4 cols, mangled header), DMG 320 (index columns emitted as a table).
