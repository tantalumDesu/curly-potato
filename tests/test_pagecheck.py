"""The page-review gate in tools/pagecheck.py can fail, and says why.

`tools/pagecheck.py` is not a converter change: it is the machinery behind the
acceptance bar in HANDOFF.md -- *nothing ships until every changed table has
been compared with the rendered page*. That bar is only a bar if a build with
an un-reviewed table fails. These tests drive the parts that decide:

* a table's shape and identity are read out of both markdown dialects,
* a change is reported per page, with added and removed tables included,
* ``--status`` exits 1 while any changed table has no verdict and 0 once it has,
* a verdict for a table that is no longer in the report does not count.

They need no PDFs and no conversion, so they run in every matrix leg.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import pagecheck as pc  # noqa: E402

MARKED = """<!-- page 1 -->
intro

<!-- page 2 -->
Table 2-1

| a | b |
| --- | --- |
| 1 | 2 |

<!-- page 3 -->
<table>
<tr><th>x</th><th>y</th></tr>
<tr><td>1</td><td rowspan="2">z</td></tr>
<tr><td>3</td><td>w</td></tr>
</table>
"""


def test_tables_are_found_with_page_and_shape():
    tables = pc._tables_in(MARKED, "BOOK")
    assert [t.key for t in tables] == ["BOOK p2 1", "BOOK p3 1"]
    gfm, html = tables
    assert (gfm.kind, gfm.cols, gfm.rows) == ("gfm", 2, 1)
    assert gfm.header == ["a", "b"]
    assert (html.kind, html.cols, html.rows, html.spans) == ("html", 2, 2, 1)
    assert html.header == ["x", "y"]


def test_a_changed_shape_is_reported_with_its_old_and_new_form():
    old = pc._tables_in(MARKED, "BOOK")
    changed = MARKED.replace("| a | b |", "| a | b | c |").replace(
        "| --- | --- |\n| 1 | 2 |", "| --- | --- | --- |\n| 1 | 2 | 3 |"
    )
    moved = pc._moved_tables(old, pc._tables_in(changed, "BOOK"))
    assert len(moved) == 1
    m = moved[0]
    assert m["change"] == "shape"
    assert m["old"].shape() == "2c x 1r gfm"
    assert m["new"].shape() == "3c x 1r gfm"
    assert m["page"] == 2


def test_an_added_or_removed_table_is_not_silently_dropped():
    old = pc._tables_in(MARKED, "BOOK")
    only_gfm = MARKED.split("<!-- page 3 -->", maxsplit=1)[0]
    moved = pc._moved_tables(old, pc._tables_in(only_gfm, "BOOK"))
    assert [m["change"] for m in moved] == ["removed"]
    assert moved[0]["key"] == "BOOK p3 1"

    added = pc._moved_tables(pc._tables_in(only_gfm, "BOOK"), old)
    assert [m["change"] for m in added] == ["added"]


def test_identical_tables_move_nothing():
    old = pc._tables_in(MARKED, "BOOK")
    assert pc._moved_tables(old, pc._tables_in(MARKED, "BOOK")) == []


def test_status_fails_until_every_changed_table_has_a_verdict(tmp_path, capsys):
    report = {
        "books": {
            "BOOK": {
                "identical": False,
                "moved": [
                    {
                        "key": "BOOK p2 1",
                        "page": 2,
                        "old": "2c x 1r gfm",
                        "new": "3c x 1r gfm",
                        "change": "shape",
                    }
                ],
            }
        }
    }
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    sheet_path = tmp_path / "verdicts.json"
    sheet_path.write_text("{}", encoding="utf-8")

    assert pc._status(sheet_path, report_path) == 1
    out = capsys.readouterr().out
    assert "BOOK p2 1" in out
    assert "no recorded page review" in out

    sheet_path.write_text(json.dumps({"BOOK p2 1": "fixed"}), encoding="utf-8")
    assert pc._status(sheet_path, report_path) == 0


def test_a_verdict_for_some_other_table_does_not_count(tmp_path):
    """A stale sheet entry cannot stand in for the table that moved."""
    report = {
        "books": {
            "BOOK": {
                "identical": False,
                "moved": [{"key": "BOOK p9 1", "page": 9, "old": None, "new": "x",
                           "change": "added"}],
            }
        }
    }
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    sheet_path = tmp_path / "verdicts.json"
    sheet_path.write_text(json.dumps({"BOOK p1 1": "ok"}), encoding="utf-8")
    assert pc._status(sheet_path, report_path) == 1


def test_table_seam_runs_warn_that_identity_is_not_evidence(tmp_path, capsys):
    """table_seam can leave a book byte-identical and still change nothing seen."""
    report = {"options": {"table_seam": True}, "books": {}}
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    sheet_path = tmp_path / "verdicts.json"
    sheet_path.write_text("{}", encoding="utf-8")
    assert pc._status(sheet_path, report_path) == 0
    assert "only bites on pages that elect a gutter" in capsys.readouterr().out


def test_the_cli_status_exits_1_on_an_unreviewed_report(tmp_path):
    report = {
        "books": {
            "BOOK": {
                "identical": False,
                "moved": [{"key": "BOOK p4 1", "page": 4, "old": "2c x 1r gfm",
                           "new": "2c x 2r gfm", "change": "shape"}],
            }
        }
    }
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (tmp_path / "sheet.json").write_text("{}", encoding="utf-8")
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "pagecheck.py"),
         "--status", str(tmp_path / "sheet.json"), "--report", str(tmp_path / "report.json")],
        capture_output=True, text=True, check=False,
    )
    assert run.returncode == 1, run.stdout + run.stderr
    assert "BOOK p4 1" in run.stdout
