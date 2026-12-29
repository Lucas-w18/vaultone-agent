"""Cuts that land on the beat."""
import json
import subprocess
import wave

import pytest

from harness import beat, crew, film
from harness.paths import find_ffmpeg
from tests.test_studio import BRIEF

np = pytest.importorskip("numpy")


def _clicks(path, bpm, first, seconds=14):
    sr = 22050
    x = np.random.default_rng(1).normal(0, .01, sr * seconds)
    for t in np.arange(first, seconds - .2, 60 / bpm):
        k = np.arange(int(.12 * sr)) / sr
        x[int(t * sr):int(t * sr) + len(k)] += .7 * np.sin(2 * np.pi * 70 * k) * np.exp(-k * 30)
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, sr, 0, "NONE", ""))
        w.writeframes((np.clip(x, -1, 1) * 32000).astype(np.int16).tobytes())


@pytest.mark.parametrize("bpm,first", [(84, .31), (120, .05), (97, .5)])
def test_it_hears_the_tempo_and_the_first_beat(tmp_path, bpm, first):
    _clicks(tmp_path / "m.wav", bpm, first)
    got, at = beat.listen(find_ffmpeg({}), str(tmp_path / "m.wav"), bpm * 1.05)
    off = (at - first) % (60 / got)
    assert abs(got - bpm) < 1 and min(off, 60 / got - off) < .04


def test_shots_become_whole_beats():
    assert beat.said("soft piano, 78 bpm") == 78 and beat.said("tender") == 90
    assert beat.grid([5.04, 5.04, 3.2], 60, [False, True, False]) == [4, 6, 3]       # even where cheap, held while somebody speaks
    assert beat.grid([.4], 60, [False]) == [2]


def test_every_cut_of_the_film_is_on_the_beat(tmp_path):
    ff, shot = find_ffmpeg({}), BRIEF["shots"][0]
    b = crew.read(json.dumps({**BRIEF, "music": "drums, 100 bpm", "shots": [shot, shot, shot]}))
    film.Film.begin(str(tmp_path / "f"), b, False)
    f = film.Film(str(tmp_path / "f"), {}, ff)
    f._sound = lambda name, want: None
    for i, c in enumerate(("red", "green", "blue"), 1):
        subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", f"color={c}:s=160x90:r=24:d=4.04", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest", f.path(f"shot{i}.mp4")], check=True)
    _clicks(tmp_path / "f" / "m.wav", 100, .2)
    subprocess.run([ff, "-v", "error", "-i", f.path("m.wav"), f.path("music.mp3")], check=True)
    f.cut()
    assert abs(film.length(ff, f.path("film.mp4")) - 3 * 3.6) < .12               # three times six beats of .6 s
    px = subprocess.run([ff, "-v", "error", "-i", f.path("film.mp4"), "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    cuts = [i / 24 for i in range(1, len(px) // 3) if max(range(3), key=lambda c, i=i: px[3 * i + c]) != max(range(3), key=lambda c, i=i: px[3 * i - 3 + c])]
    assert len(cuts) == 2 and all(abs(c / .6 - round(c / .6)) < .1 for c in cuts), cuts
    assert f.has("film-nomusic.mp4")


def test_tempo_key_and_meter_go_into_their_own_fields(monkeypatch):
    from harness import media
    from harness import workflows as wf
    assert beat.sheet("muted piano, 78 bpm, A minor, 3/4, rain") == ("muted piano, rain", {"bpm": 78, "keyscale": "A minor", "timesignature": "3"})
    assert beat.sheet("a slow waltz at about 84 beats per minute in B flat major, 6/8 time") == ("a slow waltz", {"bpm": 84, "keyscale": "Bb major", "timesignature": "6"})
    assert beat.sheet("sad, in a minor key, 1980s drums") == ("sad, in a minor key, 1980s drums", {})
    assert beat.sheet("120 bpm") == ("120 bpm", {"bpm": 120})
    monkeypatch.setattr(media, "available_models", lambda cfg: {wf.ACE_STEP})
    sent = wf.music({}, "muted piano, 78 bpm, A minor, 3/4", 20)["pos"]["inputs"]
    assert (sent["tags"], sent["bpm"], sent["keyscale"], sent["timesignature"]) == ("muted piano", 78, "A minor", "3")
    plain = wf.music({}, "muted piano", 20, bpm=70)["pos"]["inputs"]
    assert (plain["bpm"], plain["keyscale"], plain["timesignature"]) == (70, "C major", "4")
