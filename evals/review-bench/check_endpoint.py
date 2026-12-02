#!/usr/bin/env python3
"""Two ways a model server ruins a run without saying so, checked before any review.

Tool calls: an agent needs structured `tool_calls`. Some servers hand the call back
as plain text, and the review then does nothing.
Context: some servers silently drop the start of a long prompt. Reviews still come
out, and the model gets the blame for what it never read.

Reads MODEL_URL, MODEL_API_KEY, MODEL_CONTEXT and CA_CERT from the environment.
Passing does not cover streaming: a one-PR smoke run does.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from typing import Callable

Complete = Callable[[dict], dict]

CODE_WORD = "PERIWINKLE-4817"
TOKENS_PER_LINE = 10
TOOL = {"type": "function", "function": {
    "name": "read_file", "description": "Read a file of the repository.",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}


def reply(complete: Complete, model: str, prompt: str, **extra) -> dict:
    payload = {"model": model, "temperature": 0, "max_tokens": 2048,
               "messages": [{"role": "user", "content": prompt}]} | extra
    return complete(payload)["choices"][0]["message"]


def tool_call_problem(complete: Complete, model: str) -> str | None:
    message = reply(complete, model, "Read README.md with the read_file tool.", tools=[TOOL])
    calls = message.get("tool_calls")
    if not calls:
        return f"no tool_calls in the answer; the server sent text instead: {str(message.get('content'))[:300]}"
    try:
        json.loads(calls[0]["function"]["arguments"])
    except ValueError:
        return f"the tool arguments are not JSON: {calls[0]['function']['arguments'][:300]}"
    return None


def context_problem(complete: Complete, model: str, context: int) -> str | None:
    tokens = int(context * 0.6)  # leaves room for the answer
    filler = "\n".join(f"Log line {i:06d}: nothing to report." for i in range(tokens // TOKENS_PER_LINE))
    prompt = f"The code word is {CODE_WORD}.\n{filler}\nWhat is the code word? Answer with the code word only."
    content = str(reply(complete, model, prompt).get("content"))
    if CODE_WORD in content:
        return None
    return (f"the start of a prompt of about {tokens} tokens was not seen (answer: {content[:100]!r}): "
            "raise the server's context window (Ollama: OLLAMA_CONTEXT_LENGTH) or lower MODEL_CONTEXT")


def seen_from_the_host(url: str) -> str:
    """Containers call the machine `host.docker.internal`; the machine itself does not know that name."""
    return url.replace("//host.docker.internal", "//localhost", 1)


def server(url: str, key: str, ca_cert: str | None) -> Complete:
    tls = ssl.create_default_context(cafile=ca_cert or None)

    def complete(payload: dict) -> dict:
        request = urllib.request.Request(
            f"{url.rstrip('/')}/chat/completions", data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(request, context=tls, timeout=900) as response:
            return json.load(response)

    return complete


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True, help="model id on the server, with or without client/")
    args = parser.parse_args(argv)
    url = os.environ.get("MODEL_URL")
    if not url:
        sys.exit("MODEL_URL is not set")
    model = args.model.removeprefix("client/")
    complete = server(seen_from_the_host(url), os.environ.get("MODEL_API_KEY") or "unused", os.environ.get("CA_CERT"))
    context = int(os.environ.get("MODEL_CONTEXT") or 65536)
    failed = False
    checks = (("tool calls", lambda: tool_call_problem(complete, model)),
              (f"context of {context}", lambda: context_problem(complete, model, context)))
    for name, check in checks:
        try:
            problem = check()
        except urllib.error.HTTPError as error:
            problem = f"HTTP {error.code}: {error.read().decode(errors='replace')[:300]}"
        except (OSError, KeyError, IndexError, ValueError) as error:
            problem = f"{type(error).__name__}: {error}"
        print(f"{'FAIL' if problem else 'ok  '} {name}{': ' + problem if problem else ''}")
        failed = failed or bool(problem)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
