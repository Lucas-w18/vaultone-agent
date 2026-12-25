"""Where the beat falls in a piece of music, and how long shots must be for every cut to land on one."""
from __future__ import annotations

import re
import subprocess

RATE, HOP = 22050, 256


def said(text: str, default: int = 90) -> int:
    """The tempo named in "warm lo-fi, 78 bpm"."""
    m = re.search(r"(\d{2,3})\s*(?:bpm|beats)", str(text or ""), re.I)
    return max(50, min(int(m[1]), 190)) if m else default


def listen(ffmpeg: str, path: str, near: float) -> tuple[float, float]:
    """(beats a minute, second of the first beat). `near` is the tempo that was asked for: half and double of a tempo look alike to a
    machine, so it only looks around it."""
    import numpy as np
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120).stdout
    x = np.frombuffer(raw, np.float32)
    if len(x) < RATE * 4:
        raise ValueError("too short to hear a beat")
    frames = np.lib.stride_tricks.sliding_window_view(x, 1024)[::HOP] * np.hanning(1024)
    loud = np.log1p(50 * np.abs(np.fft.rfft(frames, axis=1)))
    rise = np.maximum(np.diff(loud, axis=0), 0)
    hits = rise.sum(1) + 1.5 * rise[:, :12].sum(1)       # the kick and the bass count double: they are where people nod
    hits = np.maximum(hits - np.convolve(hits, np.ones(43) / 43, "same"), 0)
    second, best = RATE / HOP, (-1.0, near, 0.0)
    at = np.arange(len(hits))
    for bpm in np.arange(near * .88, near * 1.12, .25):
        step = 60 / bpm * second
        for k in range(24):
            beats = np.arange(k * step / 24, len(hits) - 1, step)
            score = float(np.interp(beats, at, hits).mean())
            if score > best[0]:
                best = (score, float(bpm), k * step / 24 / second)
    return best[1], float(best[2] + 512 / RATE)


def grid(lengths: list[float], bpm: float, keep: list[bool]) -> list[float]:
    """Each shot's length as whole beats, an even number where that costs little. A shot gives up its tail; one that must be kept whole
    (`keep`: somebody is still speaking) is held to the next beat instead."""
    beat, out = 60 / bpm, []
    for long, whole in zip(lengths, keep, strict=True):
        n = int(long / beat + 1e-3)
        if whole:
            n += long - n * beat > .04
        elif n >= 5 and n % 2:
            n -= 1
        out.append(round(max(2, n) * beat, 4))
    return out
