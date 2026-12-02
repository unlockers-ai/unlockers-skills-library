import json
import tarfile

import pytest

from calibrate import agree, check, prepare
from export_findings import Refused, export

PR = {"repo": "https://github.com/o/r", "pr_number": 1, "base": "b" * 40, "head": "h" * 40}


def expected(message, producer, tp_fp):
    return {"file": "a.py", "start_line": 1, "end_line": 2, "message": message, "producer": producer, "tp_fp": tp_fp}


GOLDENS = {"o_r_1-hhhhhhhh": {"pr": PR, "findings": [
    expected("kept as reference", "llm_review:x", "tp"),
    expected("really a bug", "ccr:y", "tp"),
    expected("not a bug", "ccr:y", "fp"),
]}}


def a_run(tmp_path):
    run = tmp_path / "opencode-review-pr-acme-model"
    (run / "findings").mkdir(parents=True)
    (run / "raw").mkdir()
    (run / "raw" / "transcript.jsonl").write_text("internal")
    (run / "egress.log").write_text("internal")
    (run / "config.txt").write_text("backend=opencode skill=review-pr model=client/acme-model version=abc\n")
    document = {"pr": PR | {"internal_url": "x"}, "agent": "try-agent", "usage": {"host": "x"}, "findings": [
        {"file": "a.py", "start_line": 1, "end_line": 1, "message": "m", "producer": "p", "trace": "x"}]}
    (run / "findings" / "o_r_1.json").write_text(json.dumps(document))
    return run


def test_only_the_judged_fields_leave_the_site(tmp_path):
    archive, review = export(a_run(tmp_path), alias="model-a")

    with tarfile.open(archive) as tar:
        content = {m.name: tar.extractfile(m).read().decode() for m in tar.getmembers()}
    assert archive.name == "model-a.tar.gz"
    assert sorted(content) == ["config.txt", "findings/o_r_1.json"]
    assert content["config.txt"] == "backend=opencode skill=review-pr model=model-a version=abc\n"
    assert json.loads(content["findings/o_r_1.json"]) == {"pr": PR, "agent": "try-agent", "findings": [
        {"file": "a.py", "start_line": 1, "end_line": 1, "message": "m", "producer": "p"}]}
    assert "  m\n" in review.read_text()


def test_forbidden_text_stops_the_export(tmp_path):
    with pytest.raises(Refused, match="config.txt"):
        export(a_run(tmp_path), forbidden="acme")


def test_one_producers_findings_become_the_candidate(tmp_path):
    assert prepare(GOLDENS, list(GOLDENS), "ccr:", tmp_path) == 2

    written = json.loads((tmp_path / "o_r_1-hhhhhhhh.json").read_text())
    assert [f["message"] for f in written["findings"]] == ["really a bug", "not a bug"]
    assert all("tp_fp" not in f for f in written["findings"])


def judged(message, covered=(), label=None):
    finding = expected(message, "calibration", "tp") | {
        "matched_to_ground_truth": bool(covered), "covered_golden_indices": list(covered)}
    return finding | ({"classifier_tp_fp": label} if label else {})


def test_the_judge_is_compared_with_the_published_labels():
    details = [{"pr_key": "o_r_1-hhhhhhhh", "candidate_findings": [
        judged("really a bug", covered=[0]), judged("not a bug", label="tp")]}]

    assert check(GOLDENS, details, "ccr:") == {"suspected_false_matches": 1, "labels": {("fp", "tp"): 1}}


def test_two_scorings_are_compared_finding_by_finding():
    first = [{"pr_key": "k", "candidate_findings": [judged("x", covered=[0]), judged("y", label="tp")]}]
    second = [{"pr_key": "k", "candidate_findings": [judged("x", label="fp"), judged("y", label="tp")]}]

    assert agree(first, second) == {"findings": 2, "same_matches": 1, "matched_by_first_only": 1,
                                    "matched_by_second_only": 0, "classified_by_both": 1, "same_tp_fp": 1}
