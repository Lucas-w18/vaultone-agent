"""Sound effects from words: what an agent is told, and that words never become options."""
import subprocess
from pathlib import Path

from harness import sfx
from harness.models.types import ToolCall
from harness.tools import Dispatcher


def test_a_sound_is_saved_and_a_missing_one_does_not_lose_the_others(tmp_path, monkeypatch):
    ran = []

    def run(cmd, **k):
        ran.append(cmd)
        if cmd[0] == "ear" and "unicorn" in cmd[-1]:
            return subprocess.CompletedProcess(cmd, 1, "", "nothing like it")
        Path(cmd[cmd.index("-o") + 1] if cmd[0] == "ear" else cmd[-1]).write_bytes(b"RIFF")
        return subprocess.CompletedProcess(cmd, 0, "raw.wav: step/concrete (0.96 s, peak at 0.17 s)\nnot understood: asphalt\n", "")
    monkeypatch.setattr(sfx.subprocess, "run", run)
    monkeypatch.setattr(sfx, "program", lambda cfg: "ear")
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1}, ads={"ffmpeg": "f"}, allowed_tools=("generate_sound",))
    r = d.execute(ToolCall("generate_sound", {"sounds": ["--help a step on asphalt", "a unicorn"]}))
    assert "peak at 0.17 s" in r.content and "not understood: asphalt" in r.content and "no sound for 'a unicorn'" in r.content
    assert ran[0][-2:] == ["--", "--help a step on asphalt"] and len(list((tmp_path / "media").glob("*.wav"))) == 1
    assert d.execute(ToolCall("generate_sound", {"sounds": [" "]})).is_error


def test_without_earshot_the_tool_is_not_offered(tmp_path, monkeypatch):
    monkeypatch.setattr(sfx, "program", lambda cfg: None)
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1}, ads={"ffmpeg": "f"})
    assert d.execute(ToolCall("generate_sound", {"sounds": ["a door"]})).is_error
