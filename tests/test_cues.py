import runpy
import shutil
import wave
from pathlib import Path

import pytest

script = Path(__file__).resolve().parents[1] / "harness/builtin_skills/godot-games/scripts/cues.py"
cues = runpy.run_path(str(script))


def test_cues_check_engine_before_running_node(tmp_path, monkeypatch):
    engine = tmp_path / "zzfx/package/ZzFX.js"
    engine.parent.mkdir(parents=True)
    engine.write_bytes(b"wrong version")
    monkeypatch.setenv("VAULTONE_AI_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="1.4.0"):
        cues["synth"](cues["SCORES"]["pickup"])


def test_cue_wav_is_exclusive_and_has_the_right_format(tmp_path, monkeypatch):
    target = tmp_path / "pickup.wav"
    write = cues["write_cue"]
    pcm = b"\x00\x00\x00\x40"
    monkeypatch.setitem(write.__globals__, "synth", lambda notes: pcm)
    with pytest.raises(ValueError, match="wav"):
        write("pickup", target.with_suffix(".mp3"))
    write("pickup", target)
    with pytest.raises(FileExistsError):
        write("miss", target)
    with wave.open(str(target)) as wav:
        assert wav.getparams()[:4] == (1, 2, 44100, 2)
        assert wav.readframes(2) == pcm


@pytest.mark.skipif(not shutil.which("node"), reason="optional Node runtime")
def test_cue_offline_bridge(tmp_path, monkeypatch):
    import hashlib

    engine = tmp_path / "zzfx/package/ZzFX.js"
    engine.parent.mkdir(parents=True)
    engine.write_bytes(b"""
        export const ZZFX = {
            sampleRate: 44100, getNote: x => x,
            buildSamples: () => [0, .5, -.5, .2]
        };
    """)
    monkeypatch.setenv("VAULTONE_AI_DIR", str(tmp_path))
    synth = cues["synth"]
    monkeypatch.setitem(synth.__globals__, "ENGINE_HASH", hashlib.sha256(engine.read_bytes()).hexdigest())
    with cues["model_turn"]():
        pcm = synth(cues["SCORES"]["loop"])
    assert len(pcm) == 4 * 44100 * 2
    assert pcm[:8] == b"\x00\x00\x00\x40\x01\xc0\x00\x00"
