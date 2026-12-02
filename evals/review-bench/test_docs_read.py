import json

from docs_read import coverage, seen_text

DOC = "\n".join(f"Rule number {i} says something specific." for i in range(1, 11))


def claude_result(text):
    return json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}})


def opencode_result(text):
    return json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "read", "state": {"output": text}}})


def test_a_document_cut_by_head_is_only_partly_read():
    transcript = claude_result("\n".join(DOC.splitlines()[:3]))

    assert coverage(DOC, seen_text([transcript])) == 0.3


def test_line_numbers_added_by_a_read_tool_do_not_hide_the_lines():
    numbered = "\n".join(f"{n}\t{line}" for n, line in enumerate(DOC.splitlines(), 1))

    assert coverage(DOC, seen_text([claude_result(numbered)])) == 1.0


def test_two_partial_reads_add_up():
    lines = DOC.splitlines()
    transcript = [claude_result("\n".join(lines[:5])), claude_result("\n".join(lines[5:]))]

    assert coverage(DOC, seen_text(transcript)) == 1.0


def test_opencode_transcripts_are_read_too():
    assert coverage(DOC, seen_text([opencode_result(DOC)])) == 1.0


def test_what_the_model_writes_does_not_count_as_read():
    written = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": DOC}]}})

    assert coverage(DOC, seen_text([written])) == 0.0
