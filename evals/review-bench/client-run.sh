#!/usr/bin/env bash
#
# On the client site, one command: check the server, try one pull request, review
# the rest with and without the skill, and pack what may leave. Nothing is judged here
# unless JUDGE_URL is set.
#
#   RB_ENV_FILE=~/client-review-bench.env evals/review-bench/client-run.sh <model id>
#
# <model id> is the name your server gives the model. Optional variables:
#   ALIAS          name used in run and archive names (default: from the model id)
#   PASSES         times each variant is run (default 1)
#   PRS            test-set indices (default: the six also run with Sonnet), or "all"
#   EXPORT_FORBID  regex that must not leave the site: client name, domains
#
# Running it again resumes: finished pull requests are skipped.
set -euo pipefail

[ $# -eq 1 ] || { sed -n '3,15p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
model="${1#client/}"
die() { echo "client-run: $*" >&2; exit 1; }

: "${RB_ENV_FILE:?copy client.env.example outside the repository, fill it in, and set RB_ENV_FILE to it}"
set -a; . "$RB_ENV_FILE"; set +a
[ -n "${MODEL_URL:-}" ] || die "MODEL_URL is empty in $RB_ENV_FILE"

here="$(cd "$(dirname "$0")" && pwd)"
home="${RB_HOME:-$HOME/.cache/review-bench}"
alias="${ALIAS:-$(printf '%s' "$model" | tr -c 'A-Za-z0-9._-' '-')}"
passes="${PASSES:-1}"
prs="${PRS:-11 18 8 0 6 20}"
pr_args=()
if [ "$prs" != all ]; then
  for i in $prs; do pr_args+=(--pr "$i"); done
fi

echo "== tools"
for tool in docker git jq node npm python3; do
  command -v "$tool" >/dev/null || die "'$tool' is not installed"
done
docker info >/dev/null 2>&1 || die "docker is not running"

echo "== model server"
python3 "$here/check_endpoint.py" --model "$model" || die "fix the server before spending hours on reviews"

review() {  # <skill> <run name> [pr options]
  local skill="$1" name="$2"; shift 2
  bash "$here/bench.sh" review opencode "$skill" --model "client/$model" --run "$name" "$@"
}

# Builds the image (registries, apt) and exercises streamed tool calls on the smallest PR.
echo "== one pull request first"
review review-pr "$alias-smoke" --pr 20 || die "see $home/runs/$alias-smoke/raw/*/transcript.jsonl"

outbox="$home/outbox"
mkdir -p "$outbox"
failed=()
for pass in $(seq 1 "$passes"); do
  for skill in review-pr baseline; do
    name="$alias-$skill-r$pass"
    echo "== $name"
    # A run with a missing pull request is not exported: the judge would not count it as misses.
    if review "$skill" "$name" ${pr_args[@]+"${pr_args[@]}"}; then
      bash "$here/bench.sh" export "$name" --as "$name" --model-as "$alias" ${EXPORT_FORBID:+--forbid "$EXPORT_FORBID"} || die "export of $name refused"
      cp "$home/runs/$name/$name.tar.gz" "$outbox/"
      cp "$home/runs/$name/export-review.txt" "$outbox/$name.review.txt"
    else
      failed+=("$name")
    fi
  done
done

echo
echo "In $outbox:"
echo "  1. read every *.review.txt: the text the model wrote on this infrastructure"
echo "  2. take out the *.tar.gz archives only"
[ ${#failed[@]} -eq 0 ] || die "incomplete, not exported: ${failed[*]} (run the same command again to retry)"
