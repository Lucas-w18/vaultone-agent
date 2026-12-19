import json
from contextlib import contextmanager

import pytest

from harness import reviews
from scripts import judge_ab as judge


def test_abstentions_are_not_agreement():
    for answer in ({"ok": True, "problem": ""}, {"ok": False, "problem": "uncertain"},
                   {"ok": True, "problem": "changed"}, {"ok": False, "problem": "clear"}):
        assert judge.outcome(answer, True) == judge.outcome(answer, False) == "abstain"
    assert judge.outcome({"ok": True, "problem": "clear"}, True) == "miss"
    assert judge.outcome({"ok": False, "problem": "merged"}, False) == "false_hold"


def test_paired_blind_windows(tmp_path, monkeypatch):
    video = tmp_path / "ad.mp4"
    video.write_bytes(b"video")
    frames = tmp_path / "frames"
    frames.mkdir()
    for i in range(1, 4):
        (frames / f"f{i:03d}.jpg").write_bytes(bytes([i]))
    home = str(tmp_path)
    row = reviews.record(home, str(video), "astra", "| 2-3 | Major | secret label |",
                         frames_dir=str(frames), fps=3)
    case = dict(ad=row["ad"], start=2, end=3, check="legs", fault=True)
    with pytest.raises(ValueError):
        list(judge.windows(home, [case, case]))
    with pytest.raises(ValueError):
        list(judge.windows(home, [dict(case, start=1)]))
    with pytest.raises(FileNotFoundError):
        list(judge.windows(home, [dict(case, end=4, fault=False)]))
    events = []

    @contextmanager
    def turn(home):
        events.append("lock")
        yield
        events.append("unlock")

    def ask(images, prompt):
        assert images == [bytes([2]), bytes([3])]
        assert "secret label" not in prompt and case["ad"] not in prompt
        events.append(prompt)
        return {"ok": False, "problem": "merged"}

    monkeypatch.setattr(judge.gpu, "model_turn", turn)
    monkeypatch.setattr(judge.qa, "ask", ask)
    monkeypatch.setattr(judge.qa, "unload", lambda: events.append("unload"))
    out = tmp_path / "results.jsonl"
    counts = judge.compare(home, [case], out)
    assert events[0] == "lock" and events[-2:] == ["unload", "unlock"]
    assert len(set(events[1:3])) == 2
    assert {json.loads(line)["arm"] for line in out.read_text().splitlines()} == {"base", "guided"}
    assert counts["base", "legs"] == counts["guided", "legs"] == {"hit": 1}
    with pytest.raises(FileExistsError):
        judge.compare(home, [case], out)
