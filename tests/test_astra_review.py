"""The review that decides what is posted: four marks, the lowest counts, and half a verdict is none."""
import importlib.util
import json
import os
import subprocess

import pytest

from harness import reviews

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("astra_review", os.path.join(HERE, "harness", "builtin_skills", "ad-review", "scripts", "astra_review.py"))
ar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ar)


def test_the_marks_are_read_from_the_end_and_a_missing_one_is_no_verdict():
    good = '| 1 | x {"real": 1} |\n{"real": 6, "watch": 7.5, "edit": 5, "product": 9}'
    assert ar.marks(good) == {"real": 6, "watch": 7.5, "edit": 5, "product": 9}
    assert ar.marks('{"real": 9, "watch": 9, "edit": 9}') == {} and ar.marks('{"real": 0, "watch": 9, "edit": 9, "product": 9}') == {} and ar.marks("fine, 9/10") == {}


@pytest.mark.parametrize("answer, rc", [('ok\n{"real": 9, "watch": 8, "edit": 4, "product": 9}', 0), ("Lovely. 9/10", 1)])
def test_the_weakest_mark_is_the_score_and_the_whole_question_arrives(tmp_path, monkeypatch, answer, rc):
    v, asked = tmp_path / "film.mp4", []
    v.write_bytes(b"film")
    (tmp_path / "film.json").write_text(json.dumps({"said": "Grandpa hates it.", "moments": [1.5, 3]}), encoding="utf-8")

    def run(cmd, **k):
        if "exec" in cmd:
            asked.append((cmd, k["input"]))
            return subprocess.CompletedProcess(cmd, 0, answer, "")
        with open(cmd[-1].replace("%03d", "001"), "wb") as f:
            f.write(b"jpg")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(ar.subprocess, "run", run)
    monkeypatch.setattr(ar.shutil, "which", lambda x: "codex")
    monkeypatch.setattr(ar, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(ar, "vaultone_home", lambda: str(tmp_path))
    monkeypatch.setattr(ar.sys, "argv", ["x", str(v), str(tmp_path / "out.md")])
    assert ar.main() == rc
    cmd, ask = asked[0]
    assert cmd.count("-i") == 3 and cmd[-1] == "-" and "Grandpa hates it." in ask and "The last 2 pictures" in ask and '"product": 0' in ask
    assert reviews.best_score(str(tmp_path), str(v)) == (4 if not rc else None)
