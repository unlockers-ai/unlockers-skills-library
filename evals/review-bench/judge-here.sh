#!/usr/bin/env bash
#
# At home: import the archives brought back from the site and judge each one.
#
#   ANTHROPIC_API_KEY_FILE=<.env> evals/review-bench/judge-here.sh <archive.tar.gz> ...
#
# The judge is Anthropic's (JUDGE_MODEL, default claude-sonnet-5) and needs an API
# key. Compare runs only when the same judge scored them.
set -euo pipefail

[ $# -ge 1 ] || { sed -n '3,8p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
[ -z "${RB_ENV_FILE:-}${MODEL_URL:-}" ] || { echo "judge-here: site settings are loaded; unset RB_ENV_FILE and MODEL_URL" >&2; exit 1; }

here="$(cd "$(dirname "$0")" && pwd)"
home="${RB_HOME:-$HOME/.cache/review-bench}"
judge="$(printf '%s' "${JUDGE_MODEL:-claude-sonnet-5}" | tr '/:' '--')"
names=()
for archive in "$@"; do
  name="$(basename "$archive" .tar.gz)"
  # An archive already imported is judged only if it has no score yet.
  if [ ! -d "$home/runs/$name" ]; then
    python3 "$here/import_findings.py" "$archive" "$home/runs" >/dev/null
  fi
  [ -f "$home/runs/$name/scoring/$judge/results.json" ] || bash "$here/bench.sh" judge "$name"
  names+=("$home/runs/$name")
done
python3 "$here/summarize.py" --judge "$judge" "${names[@]}"
