#!/usr/bin/env bash
#
# One command: run a review skill of this repository on ReviewBench, then score it.
#
#   bench.sh review <claude|opencode> <skill|baseline> --model <id> [--pr <i> ...] [--run <name>]
#   bench.sh judge <run-name> [extra judge options]
#   bench.sh export <run-name> [--as <neutral name>]
#   bench.sh calibrate <producer prefix, e.g. ccr:> [<name>]
#
#   bench.sh review claude review-pr --model sonnet --pr 0
#   bench.sh review opencode review-pr --model ollama/qwen2.5-coder:32b --pr 0
#   bench.sh judge claude-review-pr-sonnet
#
# Without --pr, all 25 test-set pull requests. Running the same command again
# resumes: pull requests that already have findings are skipped.
# The judge uses ANTHROPIC_API_KEY (JUDGE_MODEL, default claude-sonnet-5), or the
# OpenAI-compatible server at JUDGE_URL. The claude reviewer uses
# CLAUDE_CODE_OAUTH_TOKEN (subscription) or an API key; CLAUDE_AUTH=api-key forces
# the key. ANTHROPIC_API_KEY_FILE names a file holding it (a .env: set
# ANTHROPIC_API_KEY_VAR to the variable's name). MAX_BUDGET_USD caps each PR. On site, put the settings in a file and
# name it in RB_ENV_FILE: see client.env.example.
# RB_RUNTIME=native runs the opencode reviewer on this machine without Docker (WSL, Linux):
# see client-run-wsl.sh and the README. The default, docker, runs each review in a container.
set -euo pipefail

if [ -n "${RB_ENV_FILE:-}" ]; then
  set -a; . "$RB_ENV_FILE"; set +a
fi
NODE_IMAGE="${NODE_IMAGE:-node:22-slim}"


here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
home="${RB_HOME:-$HOME/.cache/review-bench}"
rb="$home/ReviewBench"
rb_commit=86b8fd643e7bbcf41d1cdddd54cc450a420075d1
runs="$home/runs"   # outside the repository: nothing here belongs in git
proxy="rb-proxy-$$"  # one per launch, so that runs can go in parallel
runtime="${RB_RUNTIME:-docker}"
case "$runtime" in docker | native) ;; *) echo "bench: RB_RUNTIME is 'docker' or 'native'" >&2; exit 1 ;; esac
corpus="$home/ReviewBench-corpus"   # native: the manifest only, so that no expected finding is on disk
tools="$home/native/tools"
# shasum comes with perl; a minimal Linux may have only sha1sum, which prints the same format.
sha=shasum; command -v shasum >/dev/null || sha=sha1sum

# The key is read here and travels by variable name only: never printed, never on a command line.
if [ -n "${ANTHROPIC_API_KEY_FILE:-}" ]; then
  ANTHROPIC_API_KEY="$(bash "$here/read-key.sh" "$ANTHROPIC_API_KEY_FILE" "${ANTHROPIC_API_KEY_VAR:-ANTHROPIC_API_KEY}")" || exit 1
  export ANTHROPIC_API_KEY
fi

usage() { sed -n '3,25p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
die() { echo "bench: $*" >&2; exit 1; }

setup_reviewbench() {
  if [ ! -d "$rb/.git" ]; then
    git clone -q https://github.com/review-bench/ReviewBench "$rb"
  fi
  # Checking out takes the index lock: skip it when parallel runs find it already done.
  [ "$(git -C "$rb" rev-parse HEAD)" = "$rb_commit" ] || git -C "$rb" checkout -q "$rb_commit"
}

# try-agent.sh gives the container an open network and forces amd64. Derive a copy
# on the closed network, native architecture; refuse to run if the line moved.
patch_try_agent() {
  local original="$rb/scripts/try-agent.sh" patched="$rb/scripts/try-agent.local.sh"
  local line='docker run --rm --platform linux/amd64 \\$'
  grep -q "$line" "$original" || die "try-agent.sh changed; cannot close the network"
  # The proxy comes from RB_PROXY, so every launch writes the same file; the rename keeps
  # it whole for a run that is already reading it.
  sed "s|$line|docker run --rm --user $(id -u):$(id -g) --network rb-internal -e NO_PROXY= -e no_proxy= -e HTTPS_PROXY=\"\$RB_PROXY\" -e HTTP_PROXY=\"\$RB_PROXY\" -e https_proxy=\"\$RB_PROXY\" -e http_proxy=\"\$RB_PROXY\" \\\\|" \
    "$original" > "$patched.$$"
  grep -q -- '--network rb-internal' "$patched.$$" || die "patching try-agent.sh failed"
  chmod +x "$patched.$$"
  mv "$patched.$$" "$patched"
}

build_image() {
  local backend="$1" image="$2" args=()
  args=(--build-arg BACKEND="$backend" --build-arg NODE_IMAGE="$NODE_IMAGE"
        --build-arg APT_MIRROR="${APT_MIRROR:-}" --build-arg NPM_REGISTRY="${NPM_REGISTRY:-}")
  if [ -n "${CA_CERT:-}" ]; then
    args+=(--secret "id=ca,src=$CA_CERT" --build-arg CA_HASH="$(shasum "$CA_CERT" | cut -c1-12)")
  fi
  [ -z "${NPMRC:-}" ] || args+=(--secret "id=npmrc,src=$NPMRC")
  DOCKER_BUILDKIT=1 docker build -q -f "$here/Dockerfile" "${args[@]}" -t "$image" "$root" >/dev/null
}

# host:port of a URL, as the proxy's allowlist spells it.
endpoint() {
  node -e 'const u = new URL(process.argv[1]); console.log(`${u.hostname}:${u.port || (u.protocol === "https:" ? 443 : 80)}`)' "$1"
}

start_proxy() {
  local allow="$1"
  docker network inspect rb-internal >/dev/null 2>&1 || docker network create --internal rb-internal >/dev/null 2>&1 ||
    docker network inspect rb-internal >/dev/null  # a parallel run may have just created it
  docker run -d --name "$proxy" --add-host=host.docker.internal:host-gateway \
    -e ALLOW="$allow" -v "$here/egress-proxy.mjs:/proxy.mjs:ro" "$NODE_IMAGE" node /proxy.mjs >/dev/null
  docker network connect rb-internal "$proxy"
}

# --- without Docker -----------------------------------------------------------------------
# The expected findings are in golden/: the reviewer runs as the user here, so the clone it
# can find holds corpus/ only. The full clone stays for the judge.
setup_corpus() {
  if [ ! -d "$corpus/.git" ]; then
    git clone -q --filter=blob:none --sparse https://github.com/review-bench/ReviewBench "$corpus"
    git -C "$corpus" sparse-checkout set corpus
  fi
  [ "$(git -C "$corpus" rev-parse HEAD)" = "$rb_commit" ] || git -C "$corpus" checkout -q "$rb_commit"
}

# OpenCode at the version the image pins, in a directory of its own.
install_tools() {
  local version
  version="$(sed -n 's/^ARG OPENCODE_VERSION=//p' "$here/Dockerfile")"
  [ -n "$version" ] || die "no OPENCODE_VERSION in the Dockerfile"
  if [ "$(cat "$tools/version" 2>/dev/null)" != "$version" ] || [ ! -e "$tools/node_modules/.bin/opencode" ]; then
    mkdir -p "$tools"
    echo "bench: installing opencode-ai@$version in $tools" >&2
    (
      if [ -n "${NPM_REGISTRY:-}" ]; then export npm_config_registry="$NPM_REGISTRY"; fi
      if [ -n "${CA_CERT:-}" ]; then export NODE_EXTRA_CA_CERTS="$CA_CERT"; fi
      npm install --prefix "$tools" --no-audit --no-fund ${NPMRC:+--userconfig "$NPMRC"} "opencode-ai@$version" >/dev/null
    ) || die "could not install opencode-ai@$version (npm registry? set NPM_REGISTRY)"
    echo "$version" > "$tools/version"
  fi
  [ -x "$tools/node_modules/.bin/opencode" ] || die "opencode is not in $tools/node_modules/.bin"
}

# The same forward proxy as in the container, on a port of this machine and for this machine only.
start_native_proxy() {
  local port n
  port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  proxy_log="$(mktemp "${TMPDIR:-/tmp}/rb-proxy.XXXXXX")"
  ALLOW="$1" HOST=127.0.0.1 PORT="$port" node "$here/egress-proxy.mjs" > "$proxy_log" 2>&1 &
  proxy_pid=$!
  for n in $(seq 1 50); do grep -q '^allow:' "$proxy_log" && break; sleep 0.1; done
  grep -q '^allow:' "$proxy_log" || die "the egress proxy did not start: $(cat "$proxy_log")"
  proxy_url="http://127.0.0.1:$port"
}

review() {
  [ $# -ge 2 ] || usage
  local backend="$1" skill="$2"; shift 2
  local model="" run="" prs=()
  while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || usage
    case "$1" in
      --model) model="$2" ;;
      --pr) prs+=("$2") ;;
      --run) run="$2" ;;
      *) usage ;;
    esac
    shift 2
  done
  [ -n "$model" ] || usage
  [ "$skill" = baseline ] || [ -f "$root/skills/$skill/SKILL.md" ] || die "no skill '$skill'"

  local allow auth="" env_args=()
  case "$backend" in
    claude)
      [ "$runtime" = docker ] || die "without Docker (RB_RUNTIME=native) only the opencode backend is supported"
      allow=api.anthropic.com:443
      auth="${CLAUDE_AUTH:-}"
      if [ -z "$auth" ]; then
        if [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then auth=subscription; else auth=api-key; fi
      fi
      case "$auth" in
        subscription)
          [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] || die "run 'claude setup-token', then export CLAUDE_CODE_OAUTH_TOKEN"
          env_args=(-e CLAUDE_CODE_OAUTH_TOKEN) ;;
        api-key)
          [ -n "${ANTHROPIC_API_KEY:-}" ] || die "set CLAUDE_CODE_OAUTH_TOKEN (subscription), or ANTHROPIC_API_KEY(_FILE)"
          export ANTHROPIC_API_KEY
          env_args=(-e ANTHROPIC_API_KEY) ;;
        *) die "CLAUDE_AUTH is 'subscription' or 'api-key'" ;;
      esac
      env_args+=(-e RB_CONFIG_AUTH="$auth")
      [ -z "${MAX_BUDGET_USD:-}" ] || env_args+=(-e RB_CONFIG_MAX_BUDGET_USD="$MAX_BUDGET_USD") ;;
    opencode)
      if [ -n "${MODEL_URL:-}" ]; then
        # On site: one server is reachable, the one named in the settings.
        allow="$(endpoint "$MODEL_URL")"
        export MODEL_URL MODEL_API_KEY="${MODEL_API_KEY:-unused}"
        export MODEL_CONTEXT="${MODEL_CONTEXT:-65536}" MODEL_OUTPUT="${MODEL_OUTPUT:-8192}"
        env_args=(-e MODEL_URL -e MODEL_API_KEY -e MODEL_CONTEXT -e MODEL_OUTPUT)
      elif [ "$runtime" = native ]; then
        allow=localhost:11434,localhost:8080
      else
        allow=host.docker.internal:11434,host.docker.internal:8080
      fi ;;
    *) usage ;;
  esac

  run="${run:-$backend-$skill-$(printf '%s' "$model" | tr '/:' '--')}"
  local dir="$runs/$run"
  mkdir -p "$dir/raw" "$dir/findings"

  # A run mixes no two versions of the skills: its scores must mean one thing.
  local version
  version="$(cd "$root" && { git ls-files -co --exclude-standard skills docs
    printf 'evals/review-bench/%s\n' Dockerfile agent.sh report_to_findings.py client-config.mjs opencode.json
  } | sort | xargs $sha | $sha | cut -c1-12)"
  local config="backend=$backend skill=$skill model=$model${auth:+ auth=$auth} version=$version reviewbench=$rb_commit"
  if [ -f "$dir/config.txt" ] && [ "$(cat "$dir/config.txt")" != "$config" ]; then
    die "run '$run' was made with: $(cat "$dir/config.txt") — pick another --run"
  fi
  echo "$config" > "$dir/config.txt"

  local manifest image="rb-reviewer-$backend:local" failed=0 i key status
  if [ "$runtime" = native ]; then
    setup_corpus
    manifest="$corpus/corpus/test/test.json"
    install_tools
    start_native_proxy "$allow"
    trap 'kill "$proxy_pid" 2>/dev/null || true; rm -f "$proxy_log"' EXIT
  else
    setup_reviewbench
    patch_try_agent
    build_image "$backend" "$image"
    start_proxy "$allow"
    trap 'docker rm -f "$proxy" >/dev/null 2>&1 || true' EXIT
    manifest="$rb/corpus/test/test.json"
  fi
  [ ${#prs[@]} -gt 0 ] || prs=($(seq 0 $(($(jq length "$manifest") - 1))))
  for i in "${prs[@]}"; do
    key="$(jq -r ".[$i] | (.nwo | sub(\"/\"; \"_\")) + \"_\" + (.pr_number|tostring) + \"-\" + .head[0:8]" "$manifest")"
    if [ -f "$dir/findings/$key.json" ]; then echo "== [$i] $key: done, skipped" >&2; continue; fi
    status=0
    if [ "$runtime" = native ]; then
      (cd "$dir" && RB_PROXY="$proxy_url" TRY_AGENT_WORK="$home/work/$run" RB_TOOLS_BIN="$tools/node_modules/.bin" \
        RB_CONFIG_SKILL="$skill" RB_CONFIG_MODEL="$model" bash "$here/try-native.sh" --manifest "$manifest" --pr "$i") || status=$?
    else
      (cd "$dir" && RB_PROXY="http://$proxy:3128" TRY_AGENT_WORK="$home/work/$run" "$rb/scripts/try-agent.local.sh" "$image" --pr "$i" \
        -e RB_CONFIG_SKILL="$skill" -e RB_CONFIG_MODEL="$model" ${env_args[@]+"${env_args[@]}"}) || status=$?
    fi
    rm -rf "$dir/raw/$key"
    [ -d "$home/work/$run/out/$key" ] && cp -R "$home/work/$run/out/$key" "$dir/raw/$key"
    [ "$status" -eq 0 ] || failed=$((failed + 1))
  done
  if [ "$runtime" = native ]; then
    sort "$proxy_log" | uniq -c > "$dir/egress.log" || true
  else
    docker logs "$proxy" 2>&1 | sort | uniq -c > "$dir/egress.log" || true
  fi

  echo "run '$run': $failed failed; findings in $dir/findings" >&2
  [ "$failed" -eq 0 ] || die "the judge would drop failed PRs instead of counting misses; re-run to retry them"
  if [ -n "${JUDGE_URL:-}" ] || { [ -z "${MODEL_URL:-}" ] && [ -n "${ANTHROPIC_API_KEY:-}" ]; }; then
    judge "$run"
  else
    echo "next: $0 judge $run   (or: $0 export $run)" >&2
  fi
}

judge() {
  [ $# -ge 1 ] || usage
  local dir="$runs/$1"; shift
  [ -d "$dir/findings" ] || die "no findings in $dir"
  # No apostrophe inside ${VAR:?message} here: macOS bash 3.2 reads it as an opening quote.
  local provider model concurrency models name="${dir##*/}"
  mkdir -p "$home/judge"
  models="$(mktemp "$home/judge/models.XXXXXX")"
  if [ -n "${JUDGE_URL:-}" ]; then
    provider=local
    model="${JUDGE_MODEL:?set JUDGE_MODEL to the model id of the judge on your server}"
    concurrency="${JUDGE_CONCURRENCY:-1}"
    # The reviewer's key is reused only for the reviewer's own server.
    if [ -z "${JUDGE_API_KEY:-}" ] && [ "$JUDGE_URL" = "${MODEL_URL:-}" ]; then JUDGE_API_KEY="${MODEL_API_KEY:-}"; fi
    export JUDGE_API_KEY="${JUDGE_API_KEY:-unused}"
    [ -z "${CA_CERT:-}" ] || export NODE_EXTRA_CA_CERTS="$CA_CERT"
    jq -n --arg url "$JUDGE_URL" --arg id "$model" \
      --argjson context "${JUDGE_CONTEXT:-65536}" --argjson output "${JUDGE_OUTPUT:-8192}" \
      '{providers: {local: {baseUrl: $url, api: "openai-completions", apiKey: "JUDGE_API_KEY",
        compat: {supportsDeveloperRole: false, supportsReasoningEffort: false},
        models: [{id: $id, reasoning: false, contextWindow: $context, maxTokens: $output}]}}}' > "$models"
  else
    # Using Anthropic from the site would send the findings out without anyone deciding to.
    [ -z "${MODEL_URL:-}" ] || die "on-site settings are loaded and JUDGE_URL is not set: judging with Anthropic would send the findings outside"
    [ -n "${ANTHROPIC_API_KEY:-}" ] || die "the judge needs ANTHROPIC_API_KEY (an API key, not the subscription token) or JUDGE_URL"
    provider=anthropic
    model="${JUDGE_MODEL:-claude-sonnet-5}"
    concurrency="${JUDGE_CONCURRENCY:-4}"
    # The pinned pi (0.75.5) predates this model. Without forceAdaptiveThinking it sends the
    # old thinking format, the API answers 400, and the matcher reports "invalid JSON".
    jq -n --arg id "$model" \
      '{providers: {anthropic: {apiKey: "ANTHROPIC_API_KEY",
        models: [{id: $id, reasoning: true, contextWindow: 1000000, maxTokens: 64000,
          compat: {forceAdaptiveThinking: true}}]}}}' > "$models"
  fi
  setup_reviewbench
  if [ ! -x "$rb/node_modules/.bin/tsx" ]; then
    (cd "$rb" && if [ -n "${NPM_REGISTRY:-}" ]; then export npm_config_registry="$NPM_REGISTRY"; fi && npm ci --silent)
  fi
  mkdir -p "$home/judge/$provider"
  mv "$models" "$home/judge/$provider/models.json"
  # One directory per judge: two judges on the same findings never overwrite each other.
  local output="$dir/scoring/$(printf '%s' "$model" | tr '/:' '--')/results.json"
  (cd "$rb" && PI_CODING_AGENT_DIR="$home/judge/$provider" npm run judge -- --candidate "$dir/findings" \
    --provider "$provider" --model "$model" --output "$output" \
    --repo-dir "$home/judge-repos/$name" --concurrency "$concurrency" "$@")
}

export_run() {
  [ $# -ge 1 ] || usage
  local run="$1"; shift
  python3 "$here/export_findings.py" "$runs/$run" "$@"
}

# How well does this judge agree with the benchmark's labels? Nothing leaves the machine
# when JUDGE_URL is local: the "reviewer" is one producer's expected findings, removed
# from the reference set.
calibrate() {
  [ $# -ge 1 ] || usage
  local producer="$1" name="${2:-calibration-$(printf '%s' "$1" | tr -c 'a-zA-Z0-9' '-')}"
  setup_reviewbench
  python3 "$here/calibrate.py" prepare --golden "$rb/golden" --test-set "$rb/corpus/test/test.json" \
    --producer "$producer" --out "$runs/$name/findings"
  local output="$runs/$name/scoring/$(printf '%s' "${JUDGE_MODEL:-claude-sonnet-5}" | tr '/:' '--')/results.json"
  judge "$name" --exclude-producer "$producer" --output "$output"
  python3 "$here/calibrate.py" check --golden "$rb/golden" --producer "$producer" \
    --details "${output%.json}.details.json"
}

command="${1:-}"; [ $# -gt 0 ] && shift
case "$command" in
  review) review "$@" ;;
  judge) judge "$@" ;;
  export) export_run "$@" ;;
  calibrate) calibrate "$@" ;;
  *) usage ;;
esac
