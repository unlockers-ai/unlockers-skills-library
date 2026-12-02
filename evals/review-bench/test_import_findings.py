import io
import json
import tarfile

import pytest

from export_findings import Refused, export
from import_findings import unpack
from test_export_and_calibrate import a_run


def test_an_exported_run_comes_back_ready_to_be_judged(tmp_path):
    archive, _ = export(a_run(tmp_path), alias="model-a")

    run = unpack(archive, tmp_path / "home")

    assert run == tmp_path / "home" / "model-a"
    assert json.loads((run / "findings" / "o_r_1.json").read_text())["findings"][0]["message"] == "m"
    assert "model=model-a" in (run / "config.txt").read_text()


@pytest.mark.parametrize("member", ["../escape.json", "findings/../../escape.json", "findings/sub/x.json", "notes.txt"])
def test_an_unexpected_entry_refuses_the_whole_archive(tmp_path, member):
    archive = tmp_path / "bad.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        entry = tarfile.TarInfo(member)
        entry.size = 2
        tar.addfile(entry, io.BytesIO(b"{}"))

    with pytest.raises(Refused, match="unexpected entry"):
        unpack(archive, tmp_path / "home")

    assert not (tmp_path / "home" / "bad").exists()


def test_an_existing_run_is_never_overwritten(tmp_path):
    archive, _ = export(a_run(tmp_path), alias="model-a")
    unpack(archive, tmp_path / "home")

    with pytest.raises(Refused, match="already exists"):
        unpack(archive, tmp_path / "home")


def test_the_passes_of_one_model_keep_one_model_name(tmp_path):
    archive, _ = export(a_run(tmp_path), alias="coder-review-pr-r2", model_alias="coder")

    run = unpack(archive, tmp_path / "home")

    assert run.name == "coder-review-pr-r2"
    assert "model=coder version" in (run / "config.txt").read_text()
