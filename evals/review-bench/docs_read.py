#!/usr/bin/env python3
"""How much of each document a reviewer was actually shown, per review.

Opening a file is not reading it: `head -80` on a longer document opens it too. So this
counts the document's lines that came back in the transcript's tool results.

    python3 docs_read.py <run dirs> [--docs review-protocol code-design-rules ...]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

DOCS = ["review-protocol", "code-design-rules", "testing-rules", "hexagonal-architecture-rules"]
MIN_LINE = 20  # shorter lines ("```bash", table rules) show up in unrelated output


def _text(content) -> str:
    if isinstance(content, list):
        return "\n".join(_text(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content)


def seen_text(transcript: Iterable[str]) -> str:
    """Everything the tools returned to the model, in Claude Code or OpenCode format."""
    seen = []
    for raw in transcript:
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if event.get("type") == "user":
            content = event.get("message", {}).get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_result":
                    seen.append(_text(block.get("content", "")))
        elif event.get("type") == "tool_use":
            seen.append(_text(event.get("part", {}).get("state", {}).get("output", "")))
    return "\n".join(seen)


def coverage(document: str, seen: str) -> float:
    lines = [line.strip() for line in document.splitlines() if len(line.strip()) >= MIN_LINE]
    return sum(line in seen for line in lines) / len(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--docs", nargs="+", default=DOCS)
    parser.add_argument("--docs-dir", type=Path, default=Path(__file__).resolve().parents[2] / "docs")
    args = parser.parse_args(argv)
    documents = {name: (args.docs_dir / f"{name}.md").read_text() for name in args.docs}
    full = dict.fromkeys(documents, 0)
    total = 0
    for run in args.runs:
        for transcript in sorted(run.glob("raw/*/transcript.jsonl")):
            seen = seen_text(transcript.read_text(errors="replace").splitlines())
            shares = {name: coverage(text, seen) for name, text in documents.items()}
            total += 1
            for name, share in shares.items():
                full[name] += share >= 0.95
            print(f"{run.name:38} {transcript.parent.name.rsplit('-', 1)[0][:34]:34} "
                  + "  ".join(f"{share:4.0%}" for share in shares.values()))
    print(f"\ncolumns: {', '.join(documents)}")
    for name, count in full.items():
        print(f"read in full (95% or more of its lines): {count:2}/{total}  {name}")


if __name__ == "__main__":
    main()
