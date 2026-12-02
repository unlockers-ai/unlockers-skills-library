#!/usr/bin/env bash
#
# Reviews one pull request on this machine, without Docker. The checkout, the diff and
# the check of findings.json are those of ReviewBench's scripts/try-agent.sh (the commit
# bench.sh pins); only `docker run` is replaced, by agent.sh run in a clean environment.
#
#   try-native.sh --manifest <test.json> --pr <index>
#
# Run it from the directory that receives ./findings/. Environment:
#   TRY_AGENT_WORK    work directory (required)
#   RB_CONFIG_SKILL, RB_CONFIG_MODEL    what to review with (required)
#   RB_TOOLS_BIN      directory holding the opencode binary, put first on the agent's PATH
#   RB_PROXY          forward proxy for the agent; without it the network is open
#   MODEL_URL, MODEL_API_KEY, MODEL_CONTEXT, MODEL_OUTPUT, CA_CERT    on-site model server
#
# What the container gave and this script does instead:
#   its own HOME            a fresh one under the work directory, with the skills, the docs
#                           and opencode.json: your own ~/.claude and ~/.config stay unseen
#   its own environment     env -i plus a short list, so your keys and tokens stay unseen
#   its closed network      only the proxy: a convention, not a wall (see the README)
#   its own file system     none: the agent runs as you and could read your files
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
die() { echo "try-native: $*" >&2; exit 1; }
usage() { sed -n '3,6p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

manifest="" only=""
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || usage
  case "$1" in
    --manifest) manifest="$2" ;;
    --pr) only="$2" ;;
    *) usage ;;
  esac
  shift 2
done
[ -f "$manifest" ] && [ -n "$only" ] || usage
skill="${RB_CONFIG_SKILL:?set RB_CONFIG_SKILL}"
work="${TRY_AGENT_WORK:?set TRY_AGENT_WORK}"
out_dir="$PWD/findings"
mirror_org="${MIRROR_ORG:-review-bench}"
mkdir -p "$work/repos" "$out_dir"
work="$(cd "$work" && pwd)"

has_commits() {
  local dir="$1"; shift
  local sha
  for sha in "$@"; do
    GIT_NO_LAZY_FETCH=1 git -C "$dir" cat-file -e "$sha^{commit}" 2>/dev/null || return 1
  done
}

entry=$(jq -c ".[$only]" "$manifest")
nwo=$(jq -r .nwo <<<"$entry"); pr=$(jq -r .pr_number <<<"$entry")
base=$(jq -r .base <<<"$entry"); head=$(jq -r .head <<<"$entry")
key="${nwo/\//_}_${pr}-${head:0:8}"
repo="$work/repos/${nwo/\//_}"
echo "== [$only] $nwo#$pr ($key)" >&2

# A checkout at head with base reachable. Fetch from the review-bench mirror (the snapshot
# the judge also uses), and fall back to upstream only if the mirror lacks a commit.
[ -d "$repo/.git" ] || git init -q "$repo"
git -C "$repo" remote remove origin 2>/dev/null || true
git -C "$repo" remote remove upstream 2>/dev/null || true
git -C "$repo" remote add origin "https://github.com/$mirror_org/${nwo/\//_}.git"
git -C "$repo" remote add upstream "https://github.com/$nwo.git"
if ! has_commits "$repo" "$base" "$head"; then
  GIT_LFS_SKIP_SMUDGE=1 git -C "$repo" fetch -q --filter=blob:none origin "$base" "$head" 2>/dev/null || true
fi
if ! has_commits "$repo" "$base" "$head"; then
  echo "   mirror $mirror_org/${nwo/\//_} lacks $base or $head; trying upstream" >&2
  GIT_LFS_SKIP_SMUDGE=1 git -C "$repo" fetch -q --filter=blob:none upstream "$base" "pull/$pr/head" 2>/dev/null \
    || GIT_LFS_SKIP_SMUDGE=1 git -C "$repo" fetch -q --filter=blob:none upstream "$base" "$head" 2>/dev/null || true
fi
has_commits "$repo" "$base" "$head" || die "could not fetch base $base and head $head"
GIT_LFS_SKIP_SMUDGE=1 git -C "$repo" checkout -q --force --detach "$head"
git -C "$repo" clean -qfdx

pr_dir="$work/pr/$key"; out="$work/out/$key"
rm -rf "$pr_dir" "$out"; mkdir -p "$pr_dir" "$out"
git -C "$repo" diff "$base...$head" > "$pr_dir/diff.patch"
jq '{repo, pr_number: (.pr_number | tonumber), base, head, nwo, title, body}' <<<"$entry" > "$pr_dir/pr.json"

# The agent's own home: what the image held, built afresh for each pull request.
agent_home="$work/home"
rm -rf "$agent_home"; mkdir -p "$agent_home/.claude" "$agent_home/.config/opencode" "$work/tmp"
cp -R "$root/skills" "$agent_home/.claude/skills"
cp -R "$root/docs" "$agent_home/.claude/docs"
# opencode.json names the host as a container sees it; here the host is this machine.
sed 's/host\.docker\.internal/localhost/g' "$here/opencode.json" > "$agent_home/.config/opencode/opencode.json"

# agent.sh is the image's entrypoint, with its paths: /opt/rb holds the scripts, /work/repo the checkout.
case "$here$repo" in *'|'* | *'&'* | *'\'*) die "a path contains | & or \\: $here $repo" ;; esac
sed -e "s|/opt/rb|$here|g" -e "s|/work/repo|$repo|g" "$here/agent.sh" > "$work/agent.sh"

# No /mnt entry: on WSL they open the Windows programs to the agent.
agent_path="$(printf '%s' "$PATH" | tr ':' '\n' | { grep -v '^/mnt/' || true; } | paste -sd: -)"
[ -z "${RB_TOOLS_BIN:-}" ] || agent_path="$RB_TOOLS_BIN:$agent_path"
agent_env=(
  HOME="$agent_home" PATH="$agent_path" LANG="${LANG:-C.UTF-8}" TERM=dumb TMPDIR="$work/tmp"
  BACKEND=opencode RB_CONFIG_SKILL="$skill" RB_CONFIG_MODEL="${RB_CONFIG_MODEL:?set RB_CONFIG_MODEL}"
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*'
  RB_NWO="$nwo" RB_PR_NUMBER="$pr" RB_BASE="$base" RB_HEAD="$head"
  RB_AGENT=try-native RB_REPO="$repo" RB_DIFF="$pr_dir/diff.patch" RB_PR_JSON="$pr_dir/pr.json"
  RB_OUT="$out/findings.json" RB_ATTEMPT=1
)
if [ -n "${RB_PROXY:-}" ]; then
  agent_env+=(HTTP_PROXY="$RB_PROXY" HTTPS_PROXY="$RB_PROXY" http_proxy="$RB_PROXY" https_proxy="$RB_PROXY" NO_PROXY= no_proxy=)
fi
for name in MODEL_URL MODEL_API_KEY MODEL_CONTEXT MODEL_OUTPUT; do
  [ -z "${!name:-}" ] || agent_env+=("$name=${!name}")
done
[ -z "${CA_CERT:-}" ] || agent_env+=(NODE_EXTRA_CA_CERTS="$CA_CERT")

status=0
# Empty standard input, as in a container started without -i: `opencode run` reads it to the end.
env -i "${agent_env[@]}" "$(command -v bash)" "$work/agent.sh" < /dev/null || status=$?

file="$out/findings.json"
[ "$status" -eq 0 ] || die "FAIL: exit code $status"
jq -e . "$file" >/dev/null 2>&1 || die "FAIL: no valid JSON at RB_OUT"
problem=$(jq -r --arg head "$head" --argjson pr "$pr" '
  if .pr.head != $head then "pr.head is not RB_HEAD"
  elif (.pr.pr_number | tonumber? // null) != $pr then "pr.pr_number is not RB_PR_NUMBER"
  elif (.findings | type) != "array" then "findings is not an array"
  else ([.findings[] | select((.file | type) != "string" or (.start_line | type) != "number" or (.end_line | type) != "number" or (.message | type) != "string" or (.file | startswith("./") or startswith("/")))] | length) as $bad
    | if $bad > 0 then "\($bad) finding(s) miss file, start_line, end_line or message, or use a ./ or / path" else "" end
  end' "$file")
[ -z "$problem" ] || die "FAIL: $problem"
cp "$file" "$out_dir/$key.json"
echo "   ok: $(jq '.findings | length' "$file") finding(s)" >&2
