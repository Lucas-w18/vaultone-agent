import json
import sys

import pytest

from scripts import review_evidence as evidence

SAMPLES = set(range(1, 13))


def test_evidence_follows_columns_and_preserves_secondary_references():
    text = """| Severity | Fault | Frames |
|---|---|---|
| **Major** | The tail from frame 2 splits again. | **7 → 8** |
| High | **Other paw.** Two toes vanish at frame 8. | 7–8 |

| Frames | Duration | Observation |
|---|---|---|
| 9-12 | 1.3s | **Static shadow** |

| Shot | Frames | Score |
|---|---|---|
| Opening | 1–5 | 7/10 |"""
    assert evidence.extract(text, SAMPLES) == {
        "candidates": [
            {"line": 3, "what": "The tail from frame 2 splits again.", "severity": "major", "spans": [[7, 8]]},
            {"line": 4, "what": "**Other paw.** Two toes vanish at frame 8.", "severity": "high", "spans": [[7, 8]]},
            {"line": 8, "what": "Static shadow", "severity": None, "spans": [[9, 12]]},
        ],
        "flags": [],
    }


def test_quotes_and_disjoint_ranges_in_lists_and_prose():
    text = """- **Frames 1–3 (0–1s):** The paw floats.
1. **4:** Critical: Lost foot.
The tail flickers in frames 5 - 6, 8 and 10 to 11.
**Frozen:** Static throughout all 12 frames.
**Buyer verdict:** 4/10"""
    result = evidence.extract(text, SAMPLES)
    assert not result["flags"]
    a, b, c, d = result["candidates"]
    assert a["what"] == "The paw floats." and a["spans"] == [[1, 3]]
    assert b["severity"] == "critical" and b["spans"] == [[4, 4]]
    assert c["spans"] == [[5, 6], [8, 8], [10, 11]]
    assert c["what"] == text.splitlines()[2]
    assert d["spans"] == [[1, 12]]


def test_mixed_assessments_and_a_new_fault_after_a_positive_section():
    text = """| Frames | Description |
|---|---|
| 2–4 | The motion looks convincing. The foot still floats. |
| 5–9 | The head is stationary. The lighting looks natural. |
| 9–10 | The pan looks natural, but the door handle vanishes. |

### What looks convincing
- **Frames 1–4:** Clear face and normal eyes.

**Editing error:** Frames 1–3 show the wrong color.
The head looks stationary in frames 5–9.
The ribbon melts in frames 5–9."""
    result = evidence.extract(text, SAMPLES)
    assert [c["line"] for c in result["candidates"]] == [3, 4, 5, 10, 12]
    assert [f["line"] for f in result["flags"]] == [11]


@pytest.mark.parametrize("line", [
    "Frames 2–6: Flicker.",
    "Frames 3–1: Flicker.",
    "Frames 0–1: Flicker.",
    "Frame 13: Flicker.",
    "Frames 2 or 6: Flicker.",
    "Frames 2, 7-: Flicker.",
    "Frames 3–: Flicker.",
    "Frames 2 - 3 show no flicker.",
    "Frame 2: No distortion.",
    "A shift around frame 6.",
    "The glass melts in frame 2 and reappears in frame 7.",
    "Static throughout all 11 frames.",
    "| What | Frames |\n|---|---|\n| Tail splits. | 1 to 3 or 6 |",
])
def test_unverified_passages_are_held(line):
    result = evidence.extract(line, SAMPLES - {5})
    assert not result["candidates"]
    assert result["flags"][0]["source"] == line.splitlines()[-1]


def test_cli_uses_numbered_files_without_writing_to_the_inputs(tmp_path, monkeypatch, capsys):
    report = tmp_path / "report.md"
    report.write_text("Frame 1: Split hand.\nFrame 2: Extra toe.", encoding="utf-8")
    (tmp_path / "f001.jpg").touch()
    (tmp_path / "f003.jpg").touch()
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    monkeypatch.setattr(sys, "argv", ["review_evidence", str(report), str(tmp_path)])
    evidence.main()
    result = json.loads(capsys.readouterr().out)
    assert [c["spans"] for c in result["candidates"]] == [[[1, 1]]]
    assert [f["line"] for f in result["flags"]] == [2]
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before
