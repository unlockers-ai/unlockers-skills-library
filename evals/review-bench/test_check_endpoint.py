from check_endpoint import context_problem, seen_from_the_host, tool_call_problem


def answering(message):
    return lambda payload: {"choices": [{"message": message}]}


def called(name, arguments):
    return {"content": None, "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def test_a_structured_tool_call_passes():
    assert tool_call_problem(answering(called("read_file", '{"path": "README.md"}')), "m") is None


def test_a_tool_call_written_as_text_is_reported_with_the_text():
    problem = tool_call_problem(answering({"content": '{"name": "read_file", "arguments": {}}'}), "m")

    assert "no tool_calls" in problem
    assert '"name": "read_file"' in problem


def test_arguments_that_are_not_json_are_reported():
    assert "arguments" in tool_call_problem(answering(called("read_file", "{path:")), "m")


def remembering(window_chars):
    """A server that silently keeps only the end of a long prompt."""
    def complete(payload):
        seen = payload["messages"][-1]["content"][-window_chars:]
        word = next((w for w in seen.split() if w.startswith("PERIWINKLE-")), "unknown")
        return {"choices": [{"message": {"content": f"It is {word.rstrip('.')}."}}]}
    return complete


def test_a_server_that_reads_the_whole_prompt_passes():
    assert context_problem(remembering(10_000_000), "m", context=32_000) is None


def test_silent_truncation_is_detected():
    assert "context window" in context_problem(remembering(16_000), "m", context=32_000)


def test_the_containers_name_for_the_host_is_translated_when_checking_from_the_host():
    assert seen_from_the_host("http://host.docker.internal:11434/v1") == "http://localhost:11434/v1"
    assert seen_from_the_host("https://llm.example.internal/v1") == "https://llm.example.internal/v1"
