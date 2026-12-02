#!/usr/bin/env python3
"""Put scored runs side by side: every pass, then all passes of a variant pooled.

A variant is a model, a skill and a version, read from the run's config.txt: an edited
skill is never pooled with the one it replaces. Counts are
pooled over pull requests (the benchmark's "micro" average), so a large pull
request weighs more than a small one.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

COUNTS = ("golden_covered_count", "golden_tp_count", "matched_tp_count", "matched_count",
          "unmatched_tp_count", "candidate_count")


def load(run: Path, judge: str) -> dict:
    config = dict(re.findall(r"(\w+)=(\S+)", (run / "config.txt").read_text()))
    results = json.loads((run / "scoring" / judge / "results.json").read_text())
    per_pr = {pr["pr_key"]: pr["metrics"]["overall"] for pr in results["per_pr"]}
    return {"name": run.name, "model": config["model"], "skill": config["skill"], "version": config["version"],
            "per_pr": per_pr}


def pooled(counts: list[dict]) -> Counter:
    return Counter({name: sum(c[name] for c in counts) for name in COUNTS})


def ratio(part: int, whole: int) -> str:
    return f"{part:>3}/{whole} = {100 * part / whole:.1f}%" if whole else "  -"


def row(label: str, c: Counter) -> str:
    return (f"  {label:<4}{ratio(c['golden_covered_count'], c['golden_tp_count']):<18}"
            f"{ratio(c['matched_tp_count'], c['matched_count']):<18}"
            f"{ratio(c['matched_tp_count'] + c['unmatched_tp_count'], c['candidate_count'])}")


def summary(runs: list[dict]) -> str:
    if len({frozenset(run["per_pr"]) for run in runs}) > 1:
        raise ValueError("the runs do not cover the same pull requests: "
                         + ", ".join(f"{run['name']} ({len(run['per_pr'])})" for run in runs))
    variants: dict[tuple, list[dict]] = {}
    for run in runs:
        variants.setdefault((run["model"], run["skill"], run["version"]), []).append(run)
    versions = Counter((model, skill) for model, skill, _ in variants)
    # The version is shown only where it is what tells two variants apart.
    suffix = {key: key[2] if versions[key[:2]] > 1 else "" for key in variants}
    lines = [f"  {'':<4}{'grounded_recall':<18}{'grounded_prec.':<18}augmented_prec."]
    for key, passes in variants.items():
        lines.append(f"{key[0]} / {key[1]}" + (f" @ {suffix[key]}" if suffix[key] else ""))
        for number, run in enumerate(passes, 1):
            lines.append(row(f"r{number}", pooled(list(run["per_pr"].values()))))
        lines.append(row("all", pooled([c for run in passes for c in run["per_pr"].values()])))
    lines.append("\nexpected findings found per pull request, one figure per pass")
    for key in sorted(runs[0]["per_pr"]):
        cells = [variant[1] + (f"@{suffix[variant]}" if suffix[variant] else "") + " "
                 + " ".join(str(r["per_pr"][key]["golden_covered_count"]) for r in passes)
                 for variant, passes in variants.items()]
        lines.append(f"  {key:<48} of {runs[0]['per_pr'][key]['golden_tp_count']:<3} " + "   ".join(cells))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+", help="run directories, passes in order")
    parser.add_argument("--judge", default="claude-sonnet-5", help="name of the scoring directory")
    args = parser.parse_args(argv)
    try:
        print(summary([load(run, args.judge) for run in args.runs]))
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"summary refused: {error}")


if __name__ == "__main__":
    main()
