#!/usr/bin/env bash
# Image entrypoint: one pull request, one review skill, one findings.json.
# The backend (claude | opencode) is fixed when the image is built.
set -euo pipefail

skill="${RB_CONFIG_SKILL:?set RB_CONFIG_SKILL (review-pr, review-all, ..., or baseline)}"
model="${RB_CONFIG_MODEL:?set RB_CONFIG_MODEL}"
out_dir="$(dirname "$RB_OUT")"
[ -s /opt/rb/ca.pem ] && export NODE_EXTRA_CA_CERTS=/opt/rb/ca.pem
[ -z "${MODEL_URL:-}" ] || node /opt/rb/client-config.mjs "$HOME/.config/opencode/opencode.json"
cd /work/repo
rm -f reviews/*-review-issues.md reviews/code-review-issues.md
mkdir -p reviews

if [ "$skill" = baseline ]; then
  task="Review this pull request for bugs, design, security and test problems."
else
  task="Load the skill '$skill' with your skill tool and follow it in full, including the documents it links."
fi

# Identical for both backends, so a score difference is not a prompt difference.
prompt="$task
compare_ref=$RB_HEAD base_ref=$RB_BASE. The checkout in $PWD is already at compare_ref.
PR title and body: $RB_PR_JSON. Diff: $RB_DIFF.
You run unattended and offline: do not fetch, publish, post, fix code or ask questions. Skip any publishing step and any fix loop.
Write the report(s) under $PWD/reviews/ (a single-lens or general review: $PWD/reviews/code-review-issues.md; review-all: the five lens reports at their usual names).
Every finding is a '### N. Title' heading followed by '**Location:** path:start-end', '**Issue:**' and '**Why it matters:**' lines.
Every report ends with 'X Critical, Y Major, Z Minor', matching its number of findings."

echo "backend=$BACKEND skill=$skill model=$model" >&2
case "$BACKEND" in
  claude)
    case "${RB_CONFIG_AUTH:?}" in
      subscription)
        : "${CLAUDE_CODE_OAUTH_TOKEN:?run claude setup-token on the host and export its token}"
        # With an API key present, `claude -p` bills the API instead of the subscription.
        unset ANTHROPIC_API_KEY ;;
      api-key)
        : "${ANTHROPIC_API_KEY:?}"
        unset CLAUDE_CODE_OAUTH_TOKEN ;;
    esac
    budget=()
    [ -z "${RB_CONFIG_MAX_BUDGET_USD:-}" ] || budget=(--max-budget-usd "$RB_CONFIG_MAX_BUDGET_USD")
    # Subagents use the model under test too; otherwise review-all picks its own.
    export CLAUDE_CODE_SUBAGENT_MODEL="$model"
    claude -p "$prompt" --model "$model" \
      --permission-mode dontAsk \
      --allowedTools "Read,Glob,Grep,Write,Edit,Bash,Skill,Agent,Task" \
      --disallowedTools "WebSearch,WebFetch" \
      --setting-sources user --strict-mcp-config --no-session-persistence ${budget[@]+"${budget[@]}"} \
      --output-format stream-json --verbose > "$out_dir/transcript.jsonl"
    # A skill that did not load leaves a plain review that would be scored under its name.
    if [ "$skill" != baseline ]; then
      jq -e -s --arg skill "$skill" 'any(.[]; .type == "assistant" and any(.message.content[]?;
          .type == "tool_use" and .name == "Skill" and .input.skill == $skill))' \
        "$out_dir/transcript.jsonl" >/dev/null || { echo "the model never loaded skill '$skill'" >&2; exit 1; }
    fi
    ;;
  opencode)
    opencode run --model "$model" --auto --format json "$prompt" > "$out_dir/transcript.jsonl"
    if [ "$skill" != baseline ]; then
      jq -e -s --arg skill "$skill" 'any(.[]; .type == "tool_use" and .part.tool == "skill"
          and .part.state.input.name == $skill and .part.state.status == "completed")' \
        "$out_dir/transcript.jsonl" >/dev/null || { echo "the model never loaded skill '$skill'" >&2; exit 1; }
    fi
    ;;
  *) echo "unknown BACKEND '$BACKEND'" >&2; exit 2 ;;
esac

shopt -s nullglob
if [ "$skill" = review-all ]; then
  reports=()
  for lens in complexity testing architecture security slop; do
    reports+=("reviews/$lens-review-issues.md")  # a missing lens fails the PR
  done
elif [ -f reviews/code-review-issues.md ]; then
  reports=(reviews/code-review-issues.md)
else
  reports=(reviews/*-review-issues.md)  # a single lens may use its own file name
fi
[ ${#reports[@]} -gt 0 ] || { echo "no report written" >&2; exit 1; }
mkdir -p "$out_dir/reports"
cp reviews/*.md "$out_dir/reports/" 2>/dev/null || true
python3 /opt/rb/report_to_findings.py "${reports[@]}"
