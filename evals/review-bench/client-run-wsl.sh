#!/usr/bin/env bash
#
# client-run.sh without Docker, for WSL (or any Linux): the reviews run on this machine,
# as you, in a clean environment. Same settings file, same options, same results.
#
#   RB_ENV_FILE=~/client-review-bench.env evals/review-bench/client-run-wsl.sh <model id>
#
# Needs git, jq, node, npm, python3 and ripgrep (rg). OpenCode is installed by npm into
# ~/.cache/review-bench/native. What this gives up compared with Docker: see the README.
export RB_RUNTIME=native
exec bash "$(cd "$(dirname "$0")" && pwd)/client-run.sh" "$@"
