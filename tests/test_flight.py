import contextlib
import json
import subprocess

import numpy as np
import pytest

from harness import flight, gpu, media, previz, workflows
from harness.paths import find_ffmpeg

FF = find_ffmpeg(None)
WAY = json.dumps({"door": "the round window", "between": "clouds", "arrive": "A harbour at night."})


def test_a_cut_stands_out_and_a_fast_flight_does_not():
    ramp = np.linspace(0, 1, 40) ** 2 * 200
    fast = np.stack([np.full((16, 9), v) for v in ramp])
    assert flight.jump(fast) < flight.CUT
    assert flight.jump(np.concatenate([fast[:20], 255 - fast[20:]])) > flight.CUT


def test_a_stop_is_skimmed_and_a_flight_keeps_every_frame():
    flown = np.arange(20) * 5.0
    level = np.concatenate([flown, np.full(30, flown[-1]), flown[-1] + flown])
    keep = flight.awake(np.stack([np.full((16, 9), v) for v in level]))
    assert keep[:20] == list(range(20)) and keep[-18:] == list(range(52, 70))
    assert len([k for k in keep if 20 <= k < 50]) < 9


def picture(path, colour):
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s=300x200", "-frames:v", "1", str(path)], check=True)
    return str(path)


def make(tmp_path, monkeypatch, cuts, **more):
    """A flight whose models are played by the test: `cuts` is what each take measures."""
    asked, filmed = [], []

    class Comfy:
        def __init__(self, cfg): pass
        def start(self): pass
        def free(self): pass
        def upload(self, data, name): return name
        def run(self, graph): return [graph]

        def fetch(self, graph):
            filmed.append(graph)
            to = tmp_path / "take.mp4"
            subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=704x1280:r=24:d=1", "-pix_fmt", "yuv420p", str(to)], check=True)
            return to.read_bytes()
    monkeypatch.setattr(media, "config", lambda home: {})
    monkeypatch.setattr(flight, "find_ffmpeg", lambda cfg: FF)
    monkeypatch.setattr(media, "Comfy", Comfy)
    monkeypatch.setattr(media, "_stop_later", lambda: None)
    monkeypatch.setattr(media, "unload_llms", lambda: None)
    monkeypatch.setattr(media, "see", lambda model, text, pictures, **k: asked.append(len(pictures)) or "Here: " + WAY)
    monkeypatch.setattr(gpu, "model_turn", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(workflows, "ltx", lambda cfg, first, prompt, seconds, w, h, last, seed: (first, last, prompt, seed))
    measured = iter(cuts)
    monkeypatch.setattr(flight, "jump", lambda frames: next(measured))
    monkeypatch.setattr(flight, "awake", lambda frames: list(range(len(frames))))
    pictures = [picture(tmp_path / f"{c}.png", c) for c in ("red", "green", "blue")]
    return flight.Flight(str(tmp_path / "out.mp4"), str(tmp_path), pictures, say=lambda x: None, **more), asked, filmed


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_each_flight_ends_on_the_picture_the_next_one_starts_from(tmp_path, monkeypatch):
    f, asked, filmed = make(tmp_path, monkeypatch, [1, 1])
    out = f.make()
    assert asked == [2, 2] and [x[:2] for x in filmed] == [(filmed[0][0], filmed[1][0]), (filmed[1][0], filmed[1][1])]
    assert "forward into the round window" in filmed[0][2] and "A harbour at night. One" in filmed[0][2]
    assert previz.probe(FF, out)[:2] == (704, 1280) and abs(previz.probe(FF, out)[2] - (47 / 24 + flight.STAY)) < .06
    again = flight.Flight(str(tmp_path / "out.mp4"), str(tmp_path), [str(tmp_path / f"{c}.png") for c in ("red", "green", "blue")], say=lambda x: None)
    again.make()
    assert len(filmed) == 2                                # nothing is filmed twice


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_a_loop_flies_home_and_a_take_with_a_cut_is_flown_again(tmp_path, monkeypatch):
    f, _, filmed = make(tmp_path, monkeypatch, [3, 1, 1, 4, 2, 3], loop=True)
    out = f.make()
    assert abs(previz.probe(FF, out)[2] - 69 / 24) < .03          # 3 x 24 frames, without the 2 shared ones and the last, which is the first again
    assert [x[3] for x in filmed] == [1, 2, 1, 1, 2, 3] and filmed[-1][1] == filmed[0][0]


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_the_music_of_a_loop_runs_on_over_its_start(tmp_path, monkeypatch):
    f, _, _ = make(tmp_path, monkeypatch, [1, 1, 1], loop=True)
    out, tone = f.make(), str(tmp_path / "tone.wav")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=6", tone], check=True)
    f.join([f._leg(a, b) + ".mp4" for a, b in f.legs], tone)
    raw = subprocess.run([FF, "-v", "error", "-i", out, "-map", "0:a", "-f", "s16le", "-ac", "1", "-ar", "8000", "-"], check=True, capture_output=True).stdout
    sound = np.abs(np.frombuffer(raw, np.int16).astype(float))
    assert sound[:1200].mean() > .5 * sound[8000:16000].mean() and sound[-1800:-600].mean() > .7 * sound[8000:16000].mean()


def test_one_picture_is_no_flight(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "config", lambda home: {})
    with pytest.raises(ValueError, match="two pictures"):
        flight.Flight(str(tmp_path / "x.mp4"), str(tmp_path), ["a.png"])


def test_music_that_failed_does_not_count_as_made(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(flight.wf, "music", lambda *a: {})

    class Broken:
        def run(self, graph):
            raise RuntimeError("model unavailable")
        fetch = run
    f = flight.Flight.__new__(flight.Flight)
    f.dir, f.music, f.loop, f.cfg = str(tmp_path), "quiet", False, {}
    with pytest.raises(RuntimeError):
        f.tune(Broken(), 4)
    assert not list(tmp_path.iterdir())
