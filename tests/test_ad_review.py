import json
import runpy
import sys
from pathlib import Path

import pytest

scripts = Path(__file__).resolve().parents[1] / "harness/builtin_skills/ad-review/scripts"
sync = runpy.run_path(str(scripts / "audit_sync.py"))
cast = runpy.run_path(str(scripts / "cast_review.py"))


def test_cast_review_orders_stills_and_reports_uncertain_candidates():
    features = {"ref": 1, "dark": .299, "a": .7, "b": .7,
                "two": "multiple faces", "bad": float("nan")}
    result = cast["rank"]("ref", ["dark", "two", "bad", "b", "a"],
                          features.get, lambda a, b: a * b)
    assert [row["path"] for row in result["ranked"]] == ["b", "a", "dark"]
    assert [row["weak"] for row in result["ranked"]] == [False, False, True]
    assert result["skipped"] == [{"path": "two", "reason": "multiple faces"},
                                 {"path": "bad", "reason": "invalid similarity"}]
    json.dumps(result, allow_nan=False)


def test_cast_review_needs_a_clear_reference_and_can_abstain():
    feature = {"ref": 1, "none": "no face"}.get
    with pytest.raises(ValueError, match="Reference none"):
        cast["rank"]("none", ["ref"], feature, None)
    assert not cast["rank"]("ref", ["none"], feature, None)["ranked"]


def test_missing_presenter_inserts_and_successful_retry():
    meta = {"lipsync": [{"shot": 1, "ok": True}], "qa": [
        {"of": "clip", "shot": 2, "ok": True},
        *({"of": "sync", "shot": n, "variant": 1, "ok": False} for n in (2, 2, 2, 3, 3, 3, 4)),
        {"of": "sync", "shot": 4, "variant": 1, "ok": True},
    ]}
    notes = sync["audit"](meta, 1)
    assert len(notes) == 2
    for shot, note in zip((2, 3), notes):
        assert f"Shot {shot} passed 0/3" in note and "absent" in note


def test_each_hook_uses_its_own_attempts(tmp_path):
    path = tmp_path / "coat-ad-hook2.json"
    path.write_text(json.dumps({"tool": "make_ad", "variant_of": "media/coat-ad.mp4", "qa": [
        {"of": "sync", "shot": 1, "variant": 1, "ok": True},
        {"of": "sync", "shot": 1, "variant": 2, "ok": False},
    ]}), encoding="utf-8")
    assert "0/1" in sync["review"](path.with_suffix(".mp4"))[0]
    renamed = tmp_path / "renamed.json"
    renamed.write_bytes(path.read_bytes())
    with pytest.raises(ValueError, match="filename"):
        sync["review"](renamed)


def test_a_quiet_fallback_is_reviewed_even_when_marked_ok():
    assert "quiet" in sync["audit"]({"lipsync": [{"shot": 1, "quiet": True, "ok": True}]}, 1)[0]
    assert "failed" in sync["audit"]({"lipsync": [{"shot": 1, "ok": False}]}, 1)[0]
    assert "No sync data" in sync["audit"]({}, 1)[0]
    assert sync["audit"]({"lipsync": [{"shot": 1, "ok": True}]}, 1) == []


def test_batch_keeps_errors_distinct_from_review_flags(tmp_path, monkeypatch):
    path = tmp_path / "ad.json"
    path.write_text('{"tool":"make_ad","qa":[]}', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["audit_sync.py", str(path)])
    assert sync["main"]() == 1
    monkeypatch.setattr(sys, "argv", ["audit_sync.py", str(tmp_path / "missing.json"), str(path)])
    assert sync["main"]() == 2
