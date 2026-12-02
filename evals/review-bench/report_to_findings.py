#!/usr/bin/env python3
"""Turn the Markdown reports of the `review-*` skills into ReviewBench's findings.json.

Deterministic on purpose: no model sits between a skill's report and the judge, so
two backends are compared on what they reviewed, not on how well they re-typed it.
The report shape is `docs/review-protocol.md` § 6: one `###` heading per finding
with a `**Location:** path:line` line, closed by `X Critical, Y Major, Z Minor`.

A report whose parsed findings disagree with its own summary line is an error: an
unparsed finding would silently count as a miss.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SUMMARY = re.compile(r"(\d+) Critical, (\d+) Major, (\d+) Minor")
SUMMARY_LINE = re.compile(r"^[-* \t]*" + SUMMARY.pattern, re.MULTILINE)
HEADING = re.compile(r"^#{1,3} ", re.MULTILINE)
FIELD = re.compile(r"^\*\*([A-Za-z ]+?):?\*\*:?[ \t]*", re.MULTILINE)
LOCATION = re.compile(r"`?(?P<file>[^\s`:,;()]+)`?(?::(?P<start>\d+)(?:\s*[-–]\s*(?P<end>\d+))?)?")
MESSAGE_FIELDS = ("Issue", "Why it matters")


class BadReport(Exception):
    pass


def fields(block: str) -> dict[str, str]:
    marks = list(FIELD.finditer(block))
    return {
        mark.group(1): block[mark.end(): following.start() if following else len(block)].strip()
        for mark, following in zip(marks, [*marks[1:], None])
    }


def relative(path: str, repo: str) -> str:
    return path.removeprefix(repo.rstrip("/") + "/").removeprefix("./").lstrip("/")


def finding(block: str, producer: str, repo: str) -> dict | None:
    """One `###` block, or None when it is not a finding (it has no Location)."""
    parts = fields(block)
    if "Location" not in parts:
        return None
    location = LOCATION.match(parts["Location"])
    if not location:
        raise BadReport(f"unreadable location: {parts['Location']!r}")
    title = re.sub(r"^#+\s*(\d+[.)]\s*)?", "", block.splitlines()[0]).strip()
    body = " ".join(" ".join(parts[name].split()) for name in MESSAGE_FIELDS if name in parts)
    # A finding about a file as a whole has no line; the contract still wants integers.
    start = int(location["start"] or 1)
    return {
        "file": relative(location["file"], repo),
        "start_line": start,
        "end_line": max(start, int(location["end"] or start)),
        "message": f"{title}: {body}" if body else title,
        "producer": producer,
    }


def parse_report(text: str, producer: str, repo: str = "/work/repo") -> list[dict]:
    summaries = SUMMARY.findall(text)
    if not summaries:
        raise BadReport("no 'X Critical, Y Major, Z Minor' summary line")
    starts = [m.start() for m in HEADING.finditer(text)]
    blocks = [text[a:b] for a, b in zip(starts, [*starts[1:], len(text)])]
    # The closing summary is not part of the last finding's text.
    found = [f for b in blocks if b.startswith("### ") and (f := finding(SUMMARY_LINE.split(b)[0], producer, repo))]
    announced = sum(map(int, summaries[-1]))
    if len(found) != announced:
        raise BadReport(f"summary announces {announced} findings, parsed {len(found)}")
    return found


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args(argv)
    env = os.environ
    findings = []
    for report in args.reports:
        try:
            findings += parse_report(report.read_text(), env["RB_AGENT"])
        except (OSError, BadReport) as error:
            sys.exit(f"{report}: {error}")
    pr = {
        "repo": f"https://github.com/{env['RB_NWO']}",
        "pr_number": int(env["RB_PR_NUMBER"]),
        "base": env["RB_BASE"],
        "head": env["RB_HEAD"],
    }
    Path(env["RB_OUT"]).write_text(json.dumps({"pr": pr, "agent": env["RB_AGENT"], "findings": findings}, indent=2))
    print(f"{len(findings)} finding(s) from {len(args.reports)} report(s)", file=sys.stderr)


if __name__ == "__main__":
    main()
