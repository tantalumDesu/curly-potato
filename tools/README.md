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
```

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

## Baseline for the shipped `md/` corpus

These are the numbers the committed corpus reports, so a detection change can
be measured instead of argued about. A rise in any of them is a regression;
a fall is worth a page diff to confirm it is a fix and not a loss.

| Scan | Reported | was in 0.2.1 |
| --- | --- | --- |
| `scan_bogus_headers.py md` | 3 (`Dungeon Master's Guide`, `Epic Level Handbook`, `Monster Manual`) | 4 |
| `scan_gfm_tables.py md` | 0 invalid rows; 82 rows read as wrapped prose | 0; 118 |
| `scan_gfm_tables.py md` | 3437 GFM tables / 39231 data rows / 11888 columns; 236 HTML tables, 46 with `<th>` | 3366 / 39115 / 11666; 232 |
| `scan_junk.py md` | no leader-dot contents lines, index headings or running headers left; 25 bare-number lines remain in 6 books (ELH 3, Monster Manual 3, Monster Manual III 1, Player's Handbook 2, Player's Handbook II 9, Savage Species 7) - table value columns printed as prose lists, unchanged | 25 in the same 6 books |
| `audit_word_loss.py OLD NEW` | 63 pages of 6,156 flagged, 352 tokens; none is a loss - the tokens are hyphen fragments (`effec-`, `tive`) now assembled into whole words, and old column-glue artifacts (`deniedge`, `creait`, `StartingTraitsAbility`) that no longer exist | - |

The three remaining header flags are a caption printed inside the grid rather
than above it, and two tables whose rows are interleaved with a neighbouring
column. The wrapped-prose rows are the same interleaving family.

The Complete Divine flag was documented in 0.2.1 as a row label too long for the
headerless rule to recognise. That reading came from the scanner's message
rather than from the table, and it was wrong: the block was the SAMPLE BLIGHTER
stat block on one side of the page and CHURCH INQUISITOR sidebar prose on the
other, fused because the page's gutter had not been found at all. Raising the
word cap would have kept the fabrication and only hidden the warning.
