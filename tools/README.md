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
```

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

## Baseline for the shipped `md/` corpus

These are the numbers the committed corpus reports, so a detection change can
be measured instead of argued about. A rise in any of them is a regression;
a fall is worth a page diff to confirm it is a fix and not a loss.

| Scan | Reported |
| --- | --- |
| `scan_bogus_headers.py md` | 4 (`Complete Divine`, `Dungeon Master's Guide`, `Epic Level Handbook`, `Monster Manual`) |
| `scan_gfm_tables.py md` | 0 invalid rows; 118 rows read as wrapped prose |
| `scan_gfm_tables.py md` | 3366 GFM tables / 39115 data rows; 232 HTML tables, 46 of them with `<th>` |
| `scan_junk.py md` | no leader-dot contents lines, index headings or running headers left; 25 bare-number lines remain in 6 books (ELH 3, Monster Manual 3, Monster Manual III 1, Player's Handbook 2, Player's Handbook II 9, Savage Species 7) - table value columns printed as prose lists, identical in the previous corpus |
| `audit_word_loss.py OLD NEW` | 486 tokens of 4,860,490 differ against the previous corpus, and none is a loss: 467 are Magic Item Compendium's stranded `×` cells rejoined into their dice multipliers, the other 19 are hyphenation and case variants of text that is present |

The four header flags are known and unfixed: a row label too long for the
headerless rule to recognise, a caption printed inside the grid rather than
above it, and two tables whose rows are interleaved with a neighbouring
column. The wrapped-prose rows are the same column-interleaving family and
need a row-level guard, not a header rule.
