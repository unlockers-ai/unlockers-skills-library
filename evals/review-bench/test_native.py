"""The review without Docker: try-native.sh and the egress proxy it relies on.

Nothing here touches the network or a container: the "mirror" of the pull request is a
local git repository, and `opencode` is a script that writes a report.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
SHA = re.compile(r"[0-9a-f]{40}")

needs_tools = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("git", "jq", "python3", "bash")),
    reason="needs git, jq, python3 and bash")


def git(cwd, *args):
    environment = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    done = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=environment,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


FAKE_OPENCODE = """#!/usr/bin/env bash
# Stands in for the agent: records what it was given, writes a report, prints a transcript.
out="$(dirname "$RB_OUT")"
{
  echo "HOME=$HOME"
  echo "KEY=${ANTHROPIC_API_KEY:-absent}"
  echo "PROXY=${HTTPS_PROXY:-none}"
  echo "NOPROXY=[${NO_PROXY:-}]"
  echo "PWD=$PWD"
  echo "WINDOWS_ENTRIES=$(printf %s "$PATH" | tr ':' '\\n' | grep -c '^/mnt/')"
  echo "STDIN=[$(cat)]"
  echo "SKILLS=$(ls "$HOME/.claude/skills" | tr '\\n' ' ')"
  echo "DOCS=$(ls "$HOME/.claude/docs" | tr '\\n' ' ')"
} > "$out/seen.txt"
mkdir -p reviews
cat > reviews/code-review-issues.md <<'EOF'
# Review
### 1. A finding
**Location:** app.py:1-2
**Issue:** x
**Why it matters:** y

0 Critical, 1 Major, 0 Minor
EOF
[ -e "$(dirname "$0")/no-skill" ] ||
  echo '{"type":"tool_use","part":{"tool":"skill","state":{"input":{"name":"review-pr"},"status":"completed"}}}'
"""


@pytest.fixture
def scenario(tmp_path):
    """One pull request on a local 'mirror', a manifest naming it, and a fake agent."""
    mirror = tmp_path / "mirror" / "review-bench" / "owner_repo.git"
    work = tmp_path / "source"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    (work / "app.py").write_text("print('base')\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "base")
    base = git(work, "rev-parse", "HEAD")
    (work / "app.py").write_text("print('head')\n")
    git(work, "commit", "-q", "-am", "head")
    head = git(work, "rev-parse", "HEAD")
    mirror.parent.mkdir(parents=True)
    git(tmp_path, "init", "-q", "--bare", str(mirror))
    git(mirror, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(work, "push", "-q", str(mirror), "HEAD:refs/heads/main")

    manifest = tmp_path / "test.json"
    manifest.write_text(json.dumps([{
        "nwo": "owner/repo", "pr_number": 7, "base": base, "head": head,
        "repo": "https://github.com/owner/repo", "title": "A title", "body": "A body"}]))

    tools = tmp_path / "tools"
    tools.mkdir()
    opencode = tools / "opencode"
    opencode.write_text(FAKE_OPENCODE)
    opencode.chmod(0o755)

    out = tmp_path / "out"
    out.mkdir()
    return SimpleNamespace(tmp=tmp_path, manifest=manifest, tools=tools, head=head, base=base,
                           work=tmp_path / "work", out=out, key=f"owner_repo_7-{head[:8]}")


def try_native(s, skill="baseline", extra_env=None):
    environment = {
        **os.environ,
        "ANTHROPIC_API_KEY": "sk-not-a-real-key",
        "PATH": f"/mnt/c/Windows/System32:{os.environ['PATH']}",
        "TRY_AGENT_WORK": str(s.work),
        "RB_TOOLS_BIN": str(s.tools),
        "RB_PROXY": "http://127.0.0.1:3128",
        "RB_CONFIG_SKILL": skill,
        "RB_CONFIG_MODEL": "ollama/qwen2.5-coder:32b",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.file://{s.tmp / 'mirror'}/.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://github.com/",
        **(extra_env or {}),
    }
    # stdin stays open and silent, as when a terminal or a parent process holds it: a container
    # started without -i gave the agent an empty one, and `opencode run` waits for it to end.
    process = subprocess.Popen(["bash", str(HERE / "try-native.sh"), "--manifest", str(s.manifest), "--pr", "0"],
                               cwd=s.out, env=environment, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        process.wait(timeout=60)
    except subprocess.TimeoutExpired:
        process.kill()
        pytest.fail("the review is waiting for its standard input to end")
    finally:
        done = SimpleNamespace(returncode=process.returncode, stdout=process.stdout.read(), stderr=process.stderr.read())
        process.stdin.close()
    return done


def seen(s):
    lines = (s.work / "out" / s.key / "seen.txt").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines)


@needs_tools
def test_a_pull_request_is_reviewed_without_a_container(scenario):
    done = try_native(scenario)

    assert done.returncode == 0, done.stderr
    findings = json.loads((scenario.out / "findings" / f"{scenario.key}.json").read_text())
    assert findings["pr"]["head"] == scenario.head
    assert [(f["file"], f["start_line"]) for f in findings["findings"]] == [("app.py", 1)]


@needs_tools
def test_the_agent_sees_the_pull_request_checkout_and_nothing_of_the_users_environment(scenario):
    try_native(scenario)

    environment = seen(scenario)
    assert environment["PWD"].endswith("/repos/owner_repo")
    assert (Path(environment["PWD"]) / "app.py").read_text() == "print('head')\n"
    assert environment["KEY"] == "absent"
    assert environment["PROXY"] == "http://127.0.0.1:3128"
    assert environment["NOPROXY"] == "[]"
    assert environment["WINDOWS_ENTRIES"] == "0"


@needs_tools
def test_the_agent_gets_its_own_home_with_the_skills_and_the_docs(scenario):
    try_native(scenario)

    environment = seen(scenario)
    assert Path(environment["HOME"]).is_relative_to(scenario.work)
    assert "review-pr" in environment["SKILLS"].split()
    assert "review-protocol.md" in environment["DOCS"].split()
    # Provider addresses in opencode.json name the container's host: here it is localhost.
    config = (Path(environment["HOME"]) / ".config" / "opencode" / "opencode.json").read_text()
    assert "host.docker.internal" not in config
    assert "localhost:11434" in config


@needs_tools
def test_a_skill_that_was_never_loaded_fails_the_review(scenario):
    (scenario.tools / "no-skill").write_text("")

    done = try_native(scenario, skill="review-pr")

    assert done.returncode != 0
    assert "never loaded skill 'review-pr'" in done.stderr
    assert not list((scenario.out / "findings").glob("*.json"))


@needs_tools
def test_a_loaded_skill_passes(scenario):
    assert try_native(scenario, skill="review-pr").returncode == 0


@needs_tools
def test_an_unreachable_pull_request_fails_without_calling_the_agent(scenario):
    manifest = json.loads(scenario.manifest.read_text())
    manifest[0]["head"] = "0" * 40
    scenario.manifest.write_text(json.dumps(manifest))

    done = try_native(scenario)

    assert done.returncode != 0
    assert "could not fetch" in done.stderr
    assert not (scenario.work / "out" / scenario.key / "seen.txt").exists()


def test_agent_sh_only_names_container_paths_that_try_native_rewrites():
    """try-native.sh runs agent.sh with /opt/rb and /work/repo rewritten. A new absolute path would break it silently."""
    script = (HERE / "agent.sh").read_text().split("\n", 1)[1]  # not the shebang

    absolute = set(re.findall(r"(?<![\w$}.-])/(?:opt|work|home|usr|var|etc|tmp)[\w/.-]*", script))

    assert {path for path in absolute if not path.startswith(("/opt/rb/", "/work/repo"))} == set()


# --- the egress proxy, now also run on the host -------------------------------------------

def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def echo_server():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()

    def serve():
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            connection.sendall(b"hello")
            connection.close()

    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1]
    server.close()


def connect_through(proxy_port, target):
    with socket.create_connection(("127.0.0.1", proxy_port), timeout=5) as sock:
        sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        return sock.recv(200).decode()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_proxy_reaches_what_is_allowed_and_nothing_else(echo_server, tmp_path):
    port = free_port()
    log = tmp_path / "proxy.log"
    proxy = subprocess.Popen(
        ["node", str(HERE / "egress-proxy.mjs")], stdout=log.open("w"), stderr=subprocess.STDOUT,
        env={**os.environ, "ALLOW": f"127.0.0.1:{echo_server}", "PORT": str(port), "HOST": "127.0.0.1"})
    try:
        for _ in range(50):
            if "allow:" in log.read_text():
                break
            time.sleep(0.1)

        allowed = connect_through(port, f"127.0.0.1:{echo_server}")
        refused = connect_through(port, "example.com:443")

        assert allowed.startswith("HTTP/1.1 200")
        assert refused.startswith("HTTP/1.1 403")
        assert "DENY example.com:443" in log.read_text()
    finally:
        proxy.terminate()
        proxy.wait(timeout=5)
