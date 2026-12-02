# ReviewBench harness

Scores the `review-*` skills of this repository on the 25-PR test set of
[ReviewBench](https://github.com/review-bench/ReviewBench).

Each PR runs in a fresh container holding one CLI (Claude Code or OpenCode) plus
`skills/` and `docs/`. Its only network route is a proxy that reaches the model:
the expected findings are public. A second model, the judge, then scores the
findings.

## Run

Needs docker, git, jq, node, and a running Docker daemon.

Claude Code on a subscription (`claude setup-token` prints the token; export it
in your own shell and never commit it):

```bash
export CLAUDE_CODE_OAUTH_TOKEN=...
evals/review-bench/bench.sh review claude review-pr --model sonnet --pr 20
```

OpenCode on a local model served by Ollama on the host:

```bash
OLLAMA_CONTEXT_LENGTH=65536 ollama serve
evals/review-bench/bench.sh review opencode review-pr --model ollama/qwen2.5-coder:32b --pr 20
```

Other models are declared in `opencode.json`; for `llama-server`, start it with
`--jinja -c 65536 --port 8080` and use `--model llamacpp/local`.

With an API key instead of the subscription, name the file that holds it. The same
key then pays for the judge, which runs right after the review. `MAX_BUDGET_USD`
caps the reviewer's spend per PR, not the judge's. From a `.env` file, only the
variable named by `ANTHROPIC_API_KEY_VAR` (default `ANTHROPIC_API_KEY`) is read. The reviewer reads untrusted
pull requests with the key in its environment: use a dedicated, capped key.

```bash
ANTHROPIC_API_KEY_FILE=~/path/to/key MAX_BUDGET_USD=2 \
  evals/review-bench/bench.sh review claude review-pr --model claude-sonnet-5-5 --pr 20
```

Drop `--pr` for the 25 PRs. Skill names: `baseline` (no skill), `review-pr`,
`review-all`, or any single lens. Use `--run <name>` to repeat a configuration.

Score (an API key, billed separately from the subscription):

```bash
ANTHROPIC_API_KEY=... evals/review-bench/bench.sh judge claude-review-pr-sonnet
```

Results, raw reports, transcripts and the proxy's `egress.log` are under
`~/.cache/review-bench/runs/<run>/`.

## On a client site, with local models only

The site produces findings with its own model; they are judged elsewhere. It needs
docker, git, jq, node, npm and python3, this directory with `skills/` and `docs/`,
GitHub access, and Debian packages: if `deb.debian.org` is unreachable, set
`APT_MIRROR`.

Get the client's written agreement before taking anything out: the PRs are public,
but their model wrote the findings on their infrastructure.

1. Copy `client.env.example` outside the repository and fill it in. `MODEL_CONTEXT`
   must be what the server really serves.
2. On site:

   ```bash
   RB_ENV_FILE=~/client-review-bench.env EXPORT_FORBID='clientname|\.internal' ALIAS=coder36 PASSES=3 \
     evals/review-bench/client-run.sh <model id on the server>
   ```

   It checks tool calls and the context window (a server can fail both without an
   error), reviews the smallest PR, then runs `review-pr` and `baseline` on six PRs
   (`PRS=all` for the 25). Running it again resumes. A run with a missing PR is not
   exported. Nothing limits the duration of one review: watch the first one. After the
   smoke run, check with `docs_read.py` (below) that the model read the documents.
   The transcripts stay on site, so this check is made there.
3. Read every `*.review.txt` in `~/.cache/review-bench/outbox/`, then take out the
   `*.tar.gz` archives only (findings and configuration).
4. Elsewhere, without the client settings loaded:

   ```bash
   ANTHROPIC_API_KEY_FILE=~/path/to/.env evals/review-bench/judge-here.sh ~/Downloads/coder36-*.tar.gz
   ```

   It imports, judges what has no score yet and prints every pass side by side.

To judge on site instead, set `JUDGE_URL` and `JUDGE_MODEL`.

### Without Docker (WSL, Linux)

Same command, same settings file, same archives; `client-run-wsl.sh` replaces
`client-run.sh`:

```bash
RB_ENV_FILE=~/client-review-bench.env EXPORT_FORBID='clientname|\.internal' ALIAS=coder36 PASSES=3 \
  evals/review-bench/client-run-wsl.sh <model id on the server>
```

It needs git, jq, node, npm, python3 and ripgrep (`rg`), not Docker. OpenCode is installed
by npm, at the version of the Dockerfile, in `~/.cache/review-bench/native` (`NPM_REGISTRY`,
`CA_CERT` and `NPMRC` apply). `RB_RUNTIME=native` does the same for `bench.sh review opencode`.

On WSL:

- Clone the repository inside WSL (`~/...`), not under `/mnt/c`: git is slow there, and Windows
  line endings break the scripts (`.gitattributes` asks git for LF).
- `MODEL_URL` is the address WSL reaches, not `host.docker.internal`. A server on Windows is
  `localhost` with `networkingMode=mirrored` in `.wslconfig`, else the Windows host's address
  (`ip route show default`).
- The proxy that restricts the reviewer connects to the model server directly: a server only
  reachable through a corporate proxy does not work (same as with Docker).

What the container did and this does instead:

| | Docker | Without Docker |
|---|---|---|
| Network | closed; one proxy that reaches the model | the reviewer is *told* to use the same proxy (`HTTP(S)_PROXY`): a command that ignores those variables, such as `curl --noproxy '*'`, gets out |
| Files | the checkout and the diff | the reviewer runs as you and can read your files; it has its own `HOME` (skills, docs, OpenCode config) and the clone it could find holds no expected finding |
| Environment | the variables passed with `-e` | `env -i` and a short list: your keys and tokens are not passed; `/mnt/...` is removed from `PATH`, so the Windows programs are out of reach |
| `egress.log` | everything the container tried | what went through the proxy |

Skills, docs, `agent.sh`, `opencode.json` and the OpenCode version are the same, so the run
version is the same and runs from both modes can be compared. Say which mode a result comes
from: the expected findings are public, and this mode does not stop a reviewer from looking
them up.

### Check the local judge before trusting it

- **Against the published labels, nothing leaves the site:**
  `bench.sh calibrate ccr:` submits the expected findings of one producer as if a
  reviewer had written them, and removes them from the reference. A match is a
  suspected false match; for the rest, the judge's tp/fp is compared with the label.
  It does not show the matches a judge misses.
- **Against itself:** judge a run twice, the second time with `--output <other file>`.
- **Against a reference judge:** score the same findings with both, then
  `python3 evals/review-bench/calibrate.py agree <a>.details.json <b>.details.json`.

Decide what agreement is good enough before looking. What matters most: do both
judges rank two reviewer variants in the same order?

## When the judge says "matcher returned invalid JSON response"

It also says so when the model call itself failed (a rejected key, observed;
presumably an unreachable server too). See the real error by calling the judge's
client directly:

```bash
cd ~/.cache/review-bench/ReviewBench
PI_CODING_AGENT_DIR=~/.cache/review-bench/judge/<anthropic|local> \
  npx --no-install pi --provider <anthropic|local> --model <id> --no-session --no-tools -p ping
```

With a local judge, export `JUDGE_API_KEY` first.

Seen with Anthropic: ReviewBench's own recipe for declaring Claude Sonnet 5 to the
pinned judge gets a 400 on the thinking format. `bench.sh` adds
`compat.forceAdaptiveThinking`; the judge's prompts are unchanged.

## Passes in parallel

Each launch has its own proxy, work directory and judge cache, so runs with
different `--run` names can go side by side. Do not edit `bench.sh` while one is
running: bash reads it as it goes.

`python3 evals/review-bench/summarize.py <run directory> ...` prints each pass, the
passes of a variant pooled, and the findings per pull request. Two versions of a skill are
listed apart.

## Did the reviewer read the rules?

```bash
python3 evals/review-bench/docs_read.py ~/.cache/review-bench/runs/<run> ...
```

For each review, the share of each document that the tools actually returned to the
model. Opening a file is not reading it: `head -80` opens it too. A skill's score says
nothing about rules the reviewer never saw, so check this before comparing scores.

## Reading the scores

- `grounded_recall`: share of the expected true findings that the review found.
- `grounded_precision`: among the review's findings that match an expected one, the
  share whose match is labelled true. An expected finding labelled false is a known
  wrong alarm.
- `augmented_precision`: share of all the review's findings that are valid, whether
  matched to a true expected finding or judged valid by the judge on its own.

- Compare runs only with the same judge model and the same PRs.
- Compare each skill with `baseline` on the same reviewer model.
- 25 PRs and one run each is a small sample; repeat before concluding.
- Some expected findings were first produced by LLM reviewers, Claude included.
  Check with `judge <run> --exclude-producer llm_review:claude --output <other file>`.
- Offline scores are not leaderboard scores.
- Grounded precision ignores findings that match nothing: report their number too.

## Tests

```bash
cd evals/review-bench && python3 -m pytest -q
```
