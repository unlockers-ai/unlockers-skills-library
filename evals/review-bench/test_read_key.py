import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("read-key.sh")


def read(tmp_path, content, name="WANTED"):
    path = tmp_path / ".env"
    path.write_text(content)
    return subprocess.run(["/bin/bash", str(SCRIPT), str(path), name], capture_output=True, text=True)


@pytest.mark.parametrize("line", ["WANTED=abc", 'export WANTED="abc"', "WANTED='abc' # note", "WANTED=abc # note\r"])
def test_only_the_named_variable_is_returned(tmp_path, line):
    result = read(tmp_path, f"OTHER=secret\nWANTED_TOO=nope\n{line}\nLAST=secret\n")

    assert (result.returncode, result.stdout) == (0, "abc")


def test_a_file_that_is_only_a_key_is_the_key(tmp_path):
    assert read(tmp_path, "abc\n").stdout == "abc"


@pytest.mark.parametrize("content", ["OTHER=secret\n", "OTHER=secret\nMORE=secret\n", "first\nsecond\n", "WANTED=\n"])
def test_nothing_else_of_the_file_is_ever_returned(tmp_path, content):
    result = read(tmp_path, content)

    assert result.returncode == 1
    assert result.stdout == ""
    assert "secret" not in result.stderr
