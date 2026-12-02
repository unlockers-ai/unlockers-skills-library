#!/usr/bin/env python3
"""Pack what may leave the site to be judged elsewhere, and nothing else.

Takes the findings of a run and rebuilds each file field by field, so that
transcripts, reports, proxy logs and any extra field stay behind. The messages are
free text written by a model on the client's infrastructure: they are also written
to `export-review.txt`, to be read before the archive goes anywhere.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tarfile
from pathlib import Path

PR_FIELDS = ("repo", "pr_number", "base", "head")
FINDING_FIELDS = ("file", "start_line", "end_line", "message", "producer")


class Refused(Exception):
    pass


def cleaned(document: dict) -> dict:
    return {
        "pr": {name: document["pr"][name] for name in PR_FIELDS},
        "agent": document["agent"],
        "findings": [{name: finding[name] for name in FINDING_FIELDS} for finding in document["findings"]],
    }


def renamed(config: str, alias: str | None) -> str:
    """The run's configuration, with the model's name replaced when asked to."""
    return re.sub(r"\bmodel=\S+", f"model={alias}", config) if alias else config


def export(run: Path, alias: str | None = None, forbidden: str | None = None,
           model_alias: str | None = None) -> tuple[Path, Path]:
    sources = sorted((run / "findings").glob("*.json"))
    if not sources:
        raise Refused(f"no findings in {run / 'findings'}")
    files = {"config.txt": renamed((run / "config.txt").read_text(), model_alias or alias)}
    review = []
    for source in sources:
        document = cleaned(json.loads(source.read_text()))
        files[f"findings/{source.name}"] = json.dumps(document, indent=2, ensure_ascii=False)
        review += [f"{source.name}  {f['file']}:{f['start_line']}\n  {f['message']}\n" for f in document["findings"]]
    if forbidden:
        pattern = re.compile(forbidden, re.IGNORECASE)
        hits = [name for name, text in files.items() if pattern.search(text) or pattern.search(name)]
        if hits:
            raise Refused(f"forbidden text in: {', '.join(hits)}")
    review_path = run / "export-review.txt"
    review_path.write_text("\n".join(review))
    archive = run / f"{alias or run.name}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            entry = tarfile.TarInfo(name)  # a bare entry carries no user name, host or timestamp
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return archive, review_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--as", dest="alias", help="neutral name replacing the model and run names")
    parser.add_argument("--forbid", help="regex that must not appear, e.g. the client's name and domains")
    parser.add_argument("--model-as", dest="model_alias", help="model name to publish, if not the --as name")
    args = parser.parse_args(argv)
    try:
        archive, review = export(args.run, args.alias, args.forbid, args.model_alias)
    except (Refused, OSError, KeyError, ValueError) as error:
        sys.exit(f"export refused: {error}")
    print(f"read {review} first, then take out {archive}")


if __name__ == "__main__":
    main()
