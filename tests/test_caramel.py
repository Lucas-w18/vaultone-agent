import subprocess
from pathlib import Path

import pytest

from harness import caramel, hear
from harness.paths import find_ffmpeg

FF = find_ffmpeg({})


def test_films_in_the_suite_do_not_discover_an_installed_narrator(monkeypatch):
    monkeypatch.setattr(caramel, "_shell", lambda *args: subprocess.CompletedProcess([], 0))
    assert not caramel.there()


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_the_take_with_the_right_words_wins_and_a_line_never_said_right_stops(tmp_path, monkeypatch):
    def say(text, voice, tone, seed, out):
        subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=300:d=1.2", out], check=True)
    monkeypatch.setattr(caramel, "_say", say)
    monkeypatch.setattr(hear, "heard", lambda cfg, path: "this cat stole a present" if "-41." in path else "this hat sold")
    told, out = [], str(tmp_path / "voice.wav")
    spans = caramel.speak({}, FF, ["This cat stole a present."], out, say=told.append)
    assert "take 41" in told[0] and spans[0][0] == .2 and 1.1 < spans[0][1] - spans[0][0] < 1.5 and (tmp_path / "voice.wav").stat().st_size > 50000
    with pytest.raises(RuntimeError, match="never said"):
        caramel.speak({}, FF, ["Four kittens."], str(tmp_path / "b.wav"))


def test_a_statement_ends_with_the_voice_coming_down(tmp_path, monkeypatch):
    import numpy as np
    t = np.arange(int(1.2 * caramel.RATE)) / caramel.RATE
    voice = lambda up: sum(np.sin(2 * np.pi * k * (120 * t + up * np.maximum(0, t - .8) ** 2)) / k for k in (1, 2, 3)) * .2  # noqa: E731
    assert caramel.lands(voice(-60)) < -2 and caramel.lands(voice(80)) > 2 and abs(caramel.lands(voice(0))) < .3
    takes = {697: voice(80), 41: voice(-60), 7: voice(80)}
    monkeypatch.setattr(caramel, "_say", lambda text, voice, tone, seed, out: Path(out).write_text(str(seed)))
    monkeypatch.setattr(caramel, "_pcm", lambda ff, path: takes[int(Path(path).read_text())].astype(np.float32))
    monkeypatch.setattr(hear, "heard", lambda cfg, path: "So now there are two.")
    told = []
    caramel.speak({}, FF, ["So now there are two."], str(tmp_path / "v.wav"), say=told.append)
    assert "take 41" in told[0]
