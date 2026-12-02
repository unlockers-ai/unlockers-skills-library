import json

import pytest

from summarize import load, summary


def a_scored_run(tmp_path, name, skill, covered, matched_tp, matched, novel_tp, candidates, prs=("a", "b"), version="v1"):
    run = tmp_path / name
    (run / "scoring" / "judge-x").mkdir(parents=True)
    (run / "config.txt").write_text(f"backend=opencode skill={skill} model=coder version={version}\n")
    per_pr = [{"pr_key": key, "metrics": {"overall": {
        "golden_covered_count": covered, "golden_tp_count": 10, "matched_tp_count": matched_tp,
        "matched_count": matched, "unmatched_tp_count": novel_tp, "candidate_count": candidates}}} for key in prs]
    (run / "scoring" / "judge-x" / "results.json").write_text(json.dumps({"per_pr": per_pr}))
    return run


def test_passes_of_one_variant_are_listed_then_pooled(tmp_path):
    runs = [a_scored_run(tmp_path, "r1", "review-pr", 4, 3, 4, 1, 5),
            a_scored_run(tmp_path, "r2", "review-pr", 6, 5, 5, 0, 5)]

    text = summary([load(run, "judge-x") for run in runs])

    assert "coder / review-pr" in text
    assert "r1    8/20 = 40.0%" in text
    assert "r2   12/20 = 60.0%" in text
    assert "all  20/40 = 50.0%" in text


def test_runs_over_different_pull_requests_are_not_compared(tmp_path):
    runs = [a_scored_run(tmp_path, "r1", "review-pr", 4, 3, 4, 1, 5),
            a_scored_run(tmp_path, "r2", "baseline", 4, 3, 4, 1, 5, prs=("a",))]

    with pytest.raises(ValueError, match="same pull requests"):
        summary([load(run, "judge-x") for run in runs])


def test_two_versions_of_a_skill_are_never_pooled(tmp_path):
    runs = [a_scored_run(tmp_path, "r1", "review-pr", 4, 3, 4, 1, 5, version="old"),
            a_scored_run(tmp_path, "r2", "review-pr", 6, 5, 5, 0, 5, version="new")]

    text = summary([load(run, "judge-x") for run in runs])

    assert "coder / review-pr @ old" in text
    assert "coder / review-pr @ new" in text
    assert "all  20/40" not in text
    assert "review-pr@old 4   review-pr@new 6" in text
