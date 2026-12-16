from types import SimpleNamespace

import pytest

from harness.gateway.studio import Studio, review_notes
from scripts import recut


def test_recut_has_no_cloned_frames_and_captions_follow_the_reveal():
    lengths = recut.plan([36, 45, 69], [2.875, 2.041667, 4.375], 2.78)
    assert sum(lengths) == 6.25
    subs = recut.subtitles("Stop giving bouquets. Get this instead.", 3, "Rose {bear}", lengths, 2.78)
    assert "0:00:01.50,0:00:02.78" in subs and "Rose (bear)" in subs
    assert "AI-generated" not in subs and "Get this instead." in subs
    with pytest.raises(ValueError):
        recut.plan([36, 50, 69], [2.875, 2.041667, 4.375], 2.78)
    with pytest.raises(ValueError):
        recut.plan([36, 45, 69], [2.875, 2.041667, 4.375], 4)


@pytest.mark.parametrize("frames,split", [([114], 1.5), ([36, 114], None)])
def test_single_product_reveal(frames, split):
    durations = [5] * len(frames)
    lengths = recut.plan(frames, durations, 2.78, split)
    subs = recut.subtitles("Stop giving bouquets. Get this instead.", 3, "Rose bear", lengths, 2.78, split)
    assert "0:00:01.50,0:00:02.78" in subs
    assert f"0:00:02.78,{recut.ads._ts(sum(lengths))}" in subs
    assert ("1340" in subs.split("Dialogue:")[1]) == (split is None)
    assert "AI-generated" not in subs
    with pytest.raises(ValueError):
        recut.plan(frames, durations, sum(lengths) - 0.1, split)
    with pytest.raises(ValueError):
        recut.plan(frames, durations, 1.4, split)


def test_sync_review_is_per_hook_and_uses_the_best_attempt():
    result = {"qa": [{"of": "sync", "shot": 2, "variant": v, "ok": ok}
                     for v, ok in [(1, False), (2, False), (1, True)]]}
    assert not review_notes(result, 1)
    assert "0/1" in review_notes(result, 2)[0]


def test_flagged_ad_gets_a_review_instead_of_a_post_kit(tmp_path):
    notes = review_notes({"unresolved": [{"shot": 3, "of": "still", "problem": "floating"}],
                          "qa": [{"shot": 4, "held_still": True}]}, 1)
    assert len(notes) == 2
    studio = SimpleNamespace(workspace_of=lambda _: str(tmp_path))
    Studio._post_kit(studio, {"to": "test", "hashtags": [], "videos": [{"file": "bear.mp4", "review": notes}]})
    posts = tmp_path / "drafts/posts"
    assert not (posts / "bear.md").exists()
    assert "floating" in (posts / "bear-review.md").read_text(encoding="utf8")
