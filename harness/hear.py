"""What is really said in a recording. A video model that speaks by itself can look right and say something else: of two takes of "That's Dad's song."
one said "And why is there land?" (12-23), and nobody notices who only looks at pictures. Whisper small.en on the CPU, in the environment of the voices."""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys


def _paths(cfg: dict) -> tuple[str, str] | None:
    from . import ads
    root = cfg.get("ming_tts_dir", ads.MING_TTS_DIR)
    py = os.path.join(root, ".venv", *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
    model = cfg.get("whisper_dir", ads.WHISPER_DIR)
    return (py, model) if os.path.isfile(py) and os.path.isdir(model) else None


def available(cfg: dict) -> bool:
    return _paths(cfg) is not None


def heard(cfg: dict, wav: str) -> str:
    """The words in a recording; "" when nobody speaks."""
    paths = _paths(cfg)
    if not paths:
        raise RuntimeError("no speech recognition installed")
    p = subprocess.run([paths[0], os.path.abspath(__file__), paths[1], wav], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
    if p.returncode:
        raise RuntimeError(f"speech recognition failed: {p.stderr.strip()[-200:]}")
    return p.stdout.strip()


def match(line: str, said: str) -> float:
    """How much of the line was said, 0 to 1. By letters, so "Dad's" and "dads" are the same word and one misheard word does not sink a line."""
    a, b = (re.sub(r"[^a-z0-9 ]", "", x.lower().replace("-", " ")) for x in (line, said))
    return difflib.SequenceMatcher(None, " ".join(a.split()), " ".join(b.split()), autojunk=False).ratio() if a.strip() and b.strip() else 0.0


ENOUGH = .85


if __name__ == "__main__":
    from faster_whisper import WhisperModel
    sys.stdout.reconfigure(encoding="utf-8")
    segments, _ = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=sys.argv[1], local_files_only=True).transcribe(sys.argv[2], beam_size=5, language="en")
    print(" ".join(s.text.strip() for s in segments))
