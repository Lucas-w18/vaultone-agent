"""The narrator in Caramel, the voice the owner chose for films (12-26). It is a program of its own, here inside WSL; VAULTONE_CARAMEL says where.

Every line is spoken by itself a few times and read back by the speech recogniser: the take whose words are right and whose pace is that of somebody telling a
story goes in. One line that never comes out right stops the film: a wrong word is worse than none.
"""
from __future__ import annotations

import os
import subprocess

HOME = os.environ.get("VAULTONE_CARAMEL", "~/caramel-2")
SEEDS, RATE, PACE, GAP = (697, 41, 7), 48000, 2.6, .4      # PACE: words a second


def _wsl(path: str) -> str:
    p = os.path.abspath(path).replace("\\", "/")
    return f"/mnt/{p[0].lower()}{p[2:]}" if p[1:2] == ":" else p


def _shell(command: str, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(["wsl", "-e", "bash", "-c", command] if os.name == "nt" else ["bash", "-c", command],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=timeout)


def there() -> bool:
    try:
        return _shell(f"test -f {HOME}/caramel.py", 60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _say(text: str, voice: str, tone: str, seed: int, out: str) -> None:
    with open(out + ".txt", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    r = _shell(f'cd {HOME} && mkdir -p generations && .venv/bin/python caramel.py "$(cat "{_wsl(out)}.txt")" -v caramel-2-{voice} --tone {tone} --seed {seed} --best-of 4 -o film.wav '
               f'&& cp generations/film.wav "{_wsl(out)}"', 900)
    if r.returncode:
        raise RuntimeError("the narrator failed: " + (r.stderr or r.stdout).strip()[-300:])


def _pcm(ffmpeg: str, path: str):
    """The spoken part of a recording, at one loudness."""
    import numpy as np
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120).stdout
    x = np.frombuffer(raw, np.float32)
    on = np.flatnonzero(np.abs(x) > .012)
    if not len(on):
        return x[:0]
    x = x[max(0, on[0] - RATE // 12):on[-1] + RATE // 6]
    return np.clip(x * (.1 / max(1e-4, float(np.sqrt(np.mean(x ** 2))))), -.97, .97)


def lands(x, rate: int = RATE) -> float:
    """How far the voice ends above (+) or below (-) its own middle, in semitones; 0 when too little is voiced to tell. Of 90 takes a third went up at the
    end of a plain statement, and the story sounded unfinished: "it should not sound like awkward ending or cut" (owner, 12-29)."""
    import numpy as np
    n, step, low, high = int(.05 * rate), int(.01 * rate), rate // 400, rate // 65
    if len(x) < n + high + step:
        return 0.0
    w = np.lib.stride_tricks.sliding_window_view(np.asarray(x, np.float32), n)[::step]
    w = w[np.abs(w).max(1) > .06 * np.abs(x).max()]
    size = 2 ** int(np.ceil(np.log2(2 * n)))
    same = np.fft.irfft(np.abs(np.fft.rfft(w, size)) ** 2, size)[:, :high]
    same = same / np.maximum(1e-12, same[:, :1]) / (1 - np.arange(high) / n)
    part = same[:, low:]
    best = part.max(1)
    # the first peak that is nearly the highest: the highest alone is often an octave down
    peak = (part[:, 1:-1] >= .9 * best[:, None]) & (part[:, 1:-1] >= part[:, :-2]) & (part[:, 1:-1] >= part[:, 2:])
    voiced = (best > .6) & peak.any(1)
    tone = rate / (low + 1 + peak[voiced].argmax(1))
    return float(12 * np.log2(np.median(tone[-12:]) / np.median(tone))) if len(tone) > 15 else 0.0


def speak(cfg: dict, ffmpeg: str, lines: list[str], out: str, voice: str = "female", tone: str = "normal", say=lambda _t: None) -> list[tuple[float, float]]:
    """All lines in one recording; back comes where each one lies in it, in seconds."""
    import numpy as np

    from . import hear
    folder = os.path.join(os.path.dirname(os.path.abspath(out)), "voice")
    os.makedirs(folder, exist_ok=True)
    parts, spans, at = [np.zeros(int(.2 * RATE), np.float32)], [], .2
    for i, line in enumerate(lines):
        takes = []
        for seed in SEEDS:
            path = os.path.join(folder, f"{i + 1}-{seed}.wav")
            if not os.path.isfile(path):
                _say(line, voice, tone, seed, path)
            x = _pcm(ffmpeg, path)
            if len(x):
                fit = hear.match(line, hear.heard(cfg, path))
                takes.append((1 if fit > .99 else round(fit, 2), line.rstrip().endswith("?") or lands(x) < 1, -abs(len(line.split()) / (len(x) / RATE) - PACE), seed, x))
        best = max(takes, key=lambda t: t[:3], default=None)
        if best is None or best[0] < .8:
            raise RuntimeError(f"the narrator never said this line right: {line}")
        say(f"Line {i + 1}: take {best[3]}, words {best[0]:.0%} right")
        x = best[4]
        spans.append((round(at, 3), round(at + len(x) / RATE, 3)))
        parts += [x, np.zeros(int(GAP * RATE), np.float32)]
        at += len(x) / RATE + GAP
    raw = (np.concatenate(parts) * 32767).astype("<i2").tobytes()
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-", out], input=raw, check=True, timeout=120)
    return spans
