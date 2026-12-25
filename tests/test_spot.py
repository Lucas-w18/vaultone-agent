import pytest

from scripts import spot


def test_caption_styles_are_opt_in_and_do_not_change_timing():
    plan = dict(lines=["Rose bear", "One tiny black bow"], spans=[(0, 1), (2, 4)],
                shots=[{}], title="Bear")
    original = spot.captions(plan, [360])
    assert original == spot.captions(dict(plan, style="classic"), [360])
    for style in ("editorial", "note", "minimal"):
        styled = spot.captions(dict(plan, style=style), [360])
        assert spot.STYLES[style] in styled
        assert styled.replace(spot.STYLES[style], "") == original
    bold = spot.captions(dict(plan, style="bold"), [360])
    assert "}ONE TINY\n" in bold and "}BLACK BOW\n" in bold
    with pytest.raises(ValueError, match="caption style"):
        spot.captions(dict(plan, style="unknown"), [360])


def test_line_cues_track_speech_delay_without_retiming_presenter():
    plan = dict(lines=["Hook", "Bowl", "Texture"], spans=[(0, 1.3), (2.1, 4), (5.1, 8)],
                shots=[{"frames": 40}, {}, {"on_line": 3}, {}], title="Feeder", delay=6)
    lengths = spot.timeline(plan, [50, 100, 116, 116])
    assert lengths == [40, 88, 116, 116]
    assert "0:00:05.33" in spot.captions(plan, lengths)
    with pytest.raises(ValueError, match="shots 1 to 2"):
        spot.timeline(plan, [100, 87, 200, 200])
    plan["shots"][2] = {}
    counts = [50, 100, 116, 116]
    assert spot.timeline(plan, counts) == spot.allocate(plan["shots"], counts)


@pytest.mark.parametrize("line", [1, True, -1, 2.5, 4, 2])
def test_invalid_or_repeated_cue_is_rejected(line):
    plan = dict(spans=[(0, 1), (3, 5), (6, 7)],
                shots=[{}, {"on_line": 2}, {"on_line": line}])
    with pytest.raises(ValueError, match="shot 3"):
        spot.timeline(plan, [120, 120, 240])


def test_spot_fills_short_shots_first_and_locks_intro():
    shots = [{"frames": 40}, {"limit": 60}, {"start": 10}, {}, {}]
    assert spot.allocate(shots, [52, 90, 80, 110, 120]) == [40, 60, 70, 95, 95]
    assert spot.allocate([{}, {}, {}], [120, 120, 120]) == [120] * 3


@pytest.mark.parametrize("shots,counts", [
    ([{}, {}], [180, 179]),
    ([{"start": 1}], [360]),
    ([{"frames": 361}], [400]),
    ([{"start": -1}], [360]),
    ([{"limit": 300, "frames": 360}], [400]),
    ([{"frames": 360}, {}], [360, 10]),
    ([{"frames": 0}, {}], [2, 360]),
    ([{"frames": 360.0}], [360]),
])
def test_spot_rejects_missing_or_invalid_frames(shots, counts):
    with pytest.raises(ValueError):
        spot.allocate(shots, counts)


def test_spot_captions_move_at_cut_and_track_delay():
    plan = dict(lines=["Look here", "Red petals"], spans=[[0, 2], [2.2, 4]], delay=6,
                shots=[{"y": 1300}, {}], title="Rose {bear}")
    subs = spot.captions(plan, [40, 320])
    assert "0:00:00.25,0:00:01.66" in subs
    assert "0:00:01.66,0:00:02.25" in subs
    assert "pos(510,1300)" in subs and "pos(510,315)" in subs
    assert "Rose (bear)" in subs and "AI-generated" not in subs
    for last in ([1, 3], [3, 14.8], [5, 4]):
        plan["spans"][-1] = last
        with pytest.raises(ValueError):
            spot.captions(plan, [40, 320])


def test_decode_reports_a_freeze_and_rejects_short_exports(monkeypatch):
    from types import SimpleNamespace

    def decode(args, **kwargs):
        assert "0:a:0" in args
        return SimpleNamespace(stdout="frame=24\nframe=360\n",
                               stderr="lavfi.freezedetect.freeze_start: 1.75\n")

    monkeypatch.setattr(spot.subprocess, "run", decode)
    assert spot.verify("ffmpeg", "review.mp4", 360) == [1.75]
    with pytest.raises(ValueError, match="360"):
        spot.verify("ffmpeg", "review.mp4", 361)


def test_clean_export_requires_disclosure_and_complete_audio():
    info = {"streams": [{"codec_type": "video", "width": 1080, "height": 1920, "duration": "15"},
                        {"codec_type": "audio", "duration": "15"}],
            "format": {"tags": {"comment": spot.ads.AI_TAG[1].split("=", 1)[1]}}}
    spot.check_export(info)
    info["streams"][1]["duration"] = "14.9"
    with pytest.raises(ValueError, match="audio"):
        spot.check_export(info)
    info["streams"][1]["duration"] = "15"
    info["format"].clear()
    with pytest.raises(ValueError, match="disclosure"):
        spot.check_export(info)

def test_gallery_exports_only_completed_drafts(tmp_path):
    import json

    from harness.gateway import dashboard

    out = tmp_path / "review"
    out.mkdir()
    (out / "review.mp4").write_bytes(b"movie")
    (out / "cover.jpg").write_bytes(b"poster")
    review = dict(frames=360, seconds=15, ai_generated=True, freeze_starts={"clip": [0]}, private="hidden")
    report = out / "review.json"
    report.write_text(json.dumps(review))
    with pytest.raises(ValueError, match="review"):
        spot.gallery(out, tmp_path, "Bear")
    assert dashboard.media_items(str(tmp_path)) == []
    report.write_text(json.dumps(dict(review, freeze_starts={})))
    video = spot.gallery(out, tmp_path, "Bear")
    assert spot.gallery(out, tmp_path, "Duplicate") == video
    item, = dashboard.media_items(str(tmp_path))
    assert item["file"] == video.name
    assert item["poster"] == video.with_suffix(".jpg").name
    assert item["meta"] == dict(title="Bear", tool="spot", ai_generated=True, draft=True)
    video.write_bytes(b"unrelated")
    with pytest.raises(FileExistsError):
        spot.gallery(out, tmp_path, "Bear")
    assert video.read_bytes() == b"unrelated"
