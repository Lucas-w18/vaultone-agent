from harness import reviews

ASTRA = """## AI tells

| Frames | Severity | What looks fake |
|---|---|---|
| 7–11 | Moderate | The glasses shift shape. |
| **23–24** | **Critical** | She resets to the start position. |

| Frames | What looks fake | Severity |
|---|---|---|
| 34 | The house changes completely. | Major |

| Frames | What looks wrong |
|---|---|
| **9 → 10** | The door hardware switches sides. |

A buyer would not believe it was filmed on a phone. Realism: 6/10
"""


def test_a_review_is_kept_with_its_tells_score_and_frames(tmp_path):
    home, video = str(tmp_path / "home"), tmp_path / "ad.mp4"
    video.write_bytes(b"mp4")
    (tmp_path / "ad.json").write_text('{"title": "Rose bear / Friday night"}', encoding="utf-8")
    frames = tmp_path / "f"
    frames.mkdir()
    (frames / "f001.jpg").write_bytes(b"jpg")
    row = reviews.record(home, str(video), "astra", ASTRA, frames_dir=str(frames), fps=3.0, source="test")
    assert row["score"] == 6.0 and row["title"] == "Rose bear / Friday night"
    assert row["tells"] == [
        {"frames": [7, 11], "severity": "moderate", "what": "The glasses shift shape."},
        {"frames": [23, 24], "severity": "critical", "what": "She resets to the start position."},
        {"frames": [34, 34], "severity": "major", "what": "The house changes completely."},
        {"frames": [9, 10], "severity": None, "what": "The door hardware switches sides."}]
    assert (tmp_path / "home" / "reviews" / row["ad"] / "frames-3" / "f001.jpg").read_bytes() == b"jpg"
    eye = reviews.record(home, str(video), "eye", "# Coat | 5/10\n- 0.0 to 3.8 s | clip1-1 | Words cross the glasses.")
    assert eye["tells"] == []
    reviews.record(home, str(video), "ab", "B wins: no repeated take.", score=None, vs="other-ad", winner="this")
    rows = reviews.load(home)
    assert [r["kind"] for r in rows] == ["astra", "eye", "ab"] and {r["ad"] for r in rows} == {row["ad"]}
    assert rows[1]["score"] == 5.0 and rows[2]["winner"] == "this" and rows[2]["score"] is None


def test_unknown_kind_is_refused(tmp_path):
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x")
    try:
        reviews.record(str(tmp_path), str(video), "guess", "")
    except ValueError:
        return
    raise AssertionError("expected ValueError")
