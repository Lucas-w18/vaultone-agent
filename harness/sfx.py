"""Real sounds from plain words, on the CPU: footsteps, doors, crowds, weather, clicks, whooshes.

The sounds come from Earshot (MIT, github.com/Leonxlnx/earshot), a separate program in its own environment: it renders them in
code from models of public-domain recordings, and what it renders may be used and sold without credit. Install it once with
    python -m venv C:/ai/earshot/venv
    C:/ai/earshot/venv/Scripts/pip install git+https://github.com/Leonxlnx/earshot
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile

from .paths import AI_DIR

DIR = os.path.join(AI_DIR, "earshot")


def program(cfg: dict | None) -> str | None:
    base = (cfg or {}).get("earshot_dir", DIR)
    exe = os.path.join(base, "venv", *(("Scripts", "earshot.exe") if os.name == "nt" else ("bin", "earshot")))
    return exe if os.path.isfile(exe) else None


def make(exe: str, ffmpeg: str, want: str, timeout: int = 120) -> tuple[bytes, str]:
    """(a 16-bit wav, what was made and what was not understood). ValueError when there is no such sound."""
    with tempfile.TemporaryDirectory() as d:
        raw, out = os.path.join(d, "raw.wav"), os.path.join(d, "out.wav")
        # after "--" nothing is read as an option, whatever the words are
        p = subprocess.run([exe, "make", "-o", raw, "--", want], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=timeout, cwd=d)
        said = p.stdout.strip()
        if p.returncode or not os.path.isfile(raw):
            raise ValueError(f"no sound for '{want}': {(said or p.stderr.strip())[-300:]}")
        q = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", raw, "-ar", "48000", "-c:a", "pcm_s16le", out], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=timeout)
        if q.returncode:
            raise ValueError(f"ffmpeg failed: {q.stderr.strip()[-200:]}")
        with open(out, "rb") as f:
            data = f.read()
    first = re.sub(r"^\S+: ", "", said.splitlines()[0]) if said else ""
    missed = next((x for x in said.splitlines() if x.startswith("not understood")), "")
    return data, first + (f"; {missed}, so listen for whether it fits or ask in simpler words" if missed else "")
