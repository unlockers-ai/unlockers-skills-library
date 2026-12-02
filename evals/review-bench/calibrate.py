#!/usr/bin/env python3
"""How far can a judge be trusted? Three measures, none needing a second reviewer.

prepare: one producer's expected findings become a candidate to be judged, while
         `--exclude-producer` removes them from the reference.
check:   the benchmark's golden set is deduplicated, so a match on those findings
         is a suspected false match; the others are classified, and the judge's
         tp/fp is compared with the label the benchmark published.
agree:   the same findings scored twice (two judges, or one judge twice).
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def load_goldens(directory: Path) -> dict[str, dict]:
    return {path.stem: json.loads(path.read_text()) for path in directory.glob("*.json")}


def prepare(goldens: dict[str, dict], keys: list[str], producer: str, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for key in keys:
        golden = goldens[key]
        findings = [
            {name: f[name] for name in ("file", "start_line", "end_line", "message")} | {"producer": "calibration"}
            for f in golden["findings"] if f["producer"].startswith(producer)
        ]
        if not findings:
            continue
        pr = {name: golden["pr"][name] for name in ("repo", "pr_number", "base", "head")}
        (out / f"{key}.json").write_text(json.dumps({"pr": pr, "agent": "calibration", "findings": findings}, indent=2))
        total += len(findings)
    return total


def identity(finding: dict) -> tuple:
    return finding["file"], finding["start_line"], finding["end_line"], finding["message"]


def check(goldens: dict[str, dict], details: list[dict], producer: str) -> dict:
    """`labels` counts (published label, judge's label) for the classified findings."""
    labels: Counter = Counter()
    matched = 0
    for pr in details:
        published = {
            identity(f): f["tp_fp"] for f in goldens[pr["pr_key"]]["findings"] if f["producer"].startswith(producer)
        }
        for finding in pr["candidate_findings"]:
            if finding["matched_to_ground_truth"]:
                matched += 1
            elif "classifier_tp_fp" in finding:
                labels[published[identity(finding)], finding["classifier_tp_fp"]] += 1
    return {"suspected_false_matches": matched, "labels": dict(labels)}


def agree(first: list[dict], second: list[dict]) -> dict:
    """Agreement between two scorings of the same findings, against the same reference."""
    def by_finding(details):
        return {(pr["pr_key"], *identity(f)): f for pr in details for f in pr["candidate_findings"]}

    one, two = by_finding(first), by_finding(second)
    if one.keys() != two.keys():
        raise ValueError("the two files did not score the same findings")
    matches = [(set(one[k]["covered_golden_indices"]), set(two[k]["covered_golden_indices"])) for k in one]
    unmatched_twice = [
        (one[k]["classifier_tp_fp"], two[k]["classifier_tp_fp"])
        for k in one if "classifier_tp_fp" in one[k] and "classifier_tp_fp" in two[k]
    ]
    return {
        "findings": len(one),
        "same_matches": sum(a == b for a, b in matches),
        "matched_by_first_only": sum(bool(a) and not b for a, b in matches),
        "matched_by_second_only": sum(bool(b) and not a for a, b in matches),
        "classified_by_both": len(unmatched_twice),
        "same_tp_fp": sum(a == b for a, b in unmatched_twice),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare")
    p.add_argument("--golden", type=Path, required=True)
    p.add_argument("--test-set", type=Path, required=True)
    p.add_argument("--producer", required=True)
    p.add_argument("--out", type=Path, required=True)
    c = commands.add_parser("check")
    c.add_argument("--golden", type=Path, required=True)
    c.add_argument("--producer", required=True)
    c.add_argument("--details", type=Path, required=True)
    a = commands.add_parser("agree")
    a.add_argument("first", type=Path)
    a.add_argument("second", type=Path)
    args = parser.parse_args(argv)

    if args.command == "agree":
        result = agree(json.loads(args.first.read_text()), json.loads(args.second.read_text()))
        print(json.dumps(result, indent=2))
        return
    goldens = load_goldens(args.golden)
    if args.command == "prepare":
        keys = [
            f"{e['nwo'].replace('/', '_', 1)}_{e['pr_number']}-{e['head'][:8]}"
            for e in json.loads(args.test_set.read_text())
        ]
        total = prepare(goldens, keys, args.producer, args.out)
        if not total:
            raise SystemExit(f"no expected finding has a producer starting with {args.producer!r}")
        print(f"{total} findings to judge")
        return
    result = check(goldens, json.loads(args.details.read_text()), args.producer)
    print(f"suspected false matches: {result['suspected_false_matches']}")
    for (published, judged), count in sorted(result["labels"].items()):
        print(f"published {published}, judged {judged}: {count}")


if __name__ == "__main__":
    main()
