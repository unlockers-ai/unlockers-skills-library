#!/usr/bin/env python3
"""Unpack an archive made by `bench.sh export` into a run that can be judged.

The archive comes from another machine, so nothing is extracted blindly: only
config.txt and findings/<name>.json are accepted, and no run is overwritten.
"""

from __future__ import annotations

import argparse
import re
import sys
import tarfile
from pathlib import Path

from export_findings import Refused

ENTRY = re.compile(r"config\.txt|findings/[A-Za-z0-9._-]+\.json")


def unpack(archive: Path, runs: Path) -> Path:
    run = runs / archive.name.removesuffix(".tar.gz")
    if run.exists():
        raise Refused(f"run {run} already exists")
    with tarfile.open(archive) as tar:
        files = {}
        for member in tar.getmembers():
            if not member.isfile() or not ENTRY.fullmatch(member.name):
                raise Refused(f"unexpected entry in {archive.name}: {member.name}")
            files[member.name] = tar.extractfile(member).read()
    (run / "findings").mkdir(parents=True)
    for name, data in files.items():
        (run / name).write_bytes(data)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("runs", type=Path)
    args = parser.parse_args(argv)
    try:
        print(unpack(args.archive, args.runs).name)
    except (Refused, OSError, tarfile.TarError) as error:
        sys.exit(f"import refused: {error}")


if __name__ == "__main__":
    main()
