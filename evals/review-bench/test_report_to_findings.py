import json

import pytest

from report_to_findings import BadReport, main, parse_report

PROTOCOL_REPORT = """# Security Review: abc

**Compare:** abc (x)  ·  **Base:** def (main)  ·  **Merge base:** def

## Major

### 1. Path traversal
**Location:** `src/server/handlers.ts:438-454`
**Issue:** The path is not
validated.
**Why it matters:** Arbitrary file read.
**Suggestion:** Resolve it.

## Minor

### 2. Changelog is wrong
**Location:** /work/repo/CHANGELOG.md
**Issue:** It claims a fix that is absent.

0 Critical, 1 Major, 1 Minor
"""


def test_each_finding_keeps_its_anchor_and_explanation_but_not_the_suggestion():
    assert parse_report(PROTOCOL_REPORT, "me") == [
        {"file": "src/server/handlers.ts", "start_line": 438, "end_line": 454, "producer": "me",
         "message": "Path traversal: The path is not validated. Arbitrary file read."},
        {"file": "CHANGELOG.md", "start_line": 1, "end_line": 1, "producer": "me",
         "message": "Changelog is wrong: It claims a fix that is absent."},
    ]


def test_an_empty_review_is_a_valid_result():
    assert parse_report("# Review\n\n0 Critical, 0 Major, 0 Minor\n", "me") == []


@pytest.mark.parametrize("report, reason", [
    ("# Review\n", "no .* summary line"),
    ("### 1. Lost\nsee a.py\n\n1 Critical, 0 Major, 0 Minor\n", "announces 1 findings, parsed 0"),
])
def test_a_report_that_would_silently_lose_findings_is_refused(report, reason):
    with pytest.raises(BadReport, match=reason):
        parse_report(report, "me")


def test_several_reports_become_one_findings_file(tmp_path, monkeypatch):
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text(PROTOCOL_REPORT)
    out = tmp_path / "findings.json"
    for key, value in {"RB_AGENT": "me", "RB_NWO": "o/r", "RB_PR_NUMBER": "7", "RB_BASE": "b" * 40,
                       "RB_HEAD": "h" * 40, "RB_OUT": str(out)}.items():
        monkeypatch.setenv(key, value)

    main([str(tmp_path / "a.md"), str(tmp_path / "b.md")])

    written = json.loads(out.read_text())
    assert written["pr"] == {"repo": "https://github.com/o/r", "pr_number": 7, "base": "b" * 40, "head": "h" * 40}
    assert len(written["findings"]) == 4
