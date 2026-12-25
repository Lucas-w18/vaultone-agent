"""Quiet music and room sound under a film, made on the CPU from a few lines of numbers. Nothing to license.

    python bed.py pulse 14 bed.wav [--bpm 100] [--key D] [--stop 9.6 10.4] [--seed 1]

pulse   plucked notes that keep walking over a low bass: explainers, data, maps
clock   dry ticks, a woody knock and a bass note now and then: how it works, machines
wonder  slow warm chords with a felt piano far away: space, nature, history
room    no music: the air of a quiet room, a little traffic behind the window
--stop a b: silence between two seconds, for the moment the film turns. Then: python render.py film.html out.mp4 --audio bed.wav
"""
import argparse
import wave

import numpy as np

SR = 48000
NOTES = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}


def hz(step: float, key: str) -> float:
    return 440 * 2 ** ((NOTES[key] + step - 9) / 12)               # step 0 is the key note in the middle of the piano


def low(x, cut):                                                   # everything above `cut` Hz fades out
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (f / cut) ** 4), len(x))


def tone(f, long, parts, attack=0.003):
    """One struck or blown note: parts are (times the pitch, loudness, seconds until it is gone)."""
    t = np.arange(int(SR * long)) / SR
    x = sum(a * np.sin(2 * np.pi * f * m * t + m) * np.exp(-t * 5 / d) for m, a, d in parts)
    return x * np.minimum(1, t / attack) * np.minimum(1, (long - t) * 20)


def put(out, x, at, pan=0.0, vol=1.0):
    i = int(at * SR)
    x = x[:max(0, len(out) - i)]
    out[i:i + len(x), 0] += x * vol * np.sqrt((1 - pan) / 2)
    out[i:i + len(x), 1] += x * vol * np.sqrt((1 + pan) / 2)


def hall(x, seconds, wet, rng):
    n = int(SR * seconds)
    for c in (0, 1):
        ring = low(rng.normal(size=n) * np.exp(-np.arange(n) / n * 6.5), 3800)
        ring /= np.sqrt((ring ** 2).sum())
        size = len(x) + n
        x[:, c] = x[:, c] * (1 - wet) + wet * np.fft.irfft(np.fft.rfft(x[:, c], size) * np.fft.rfft(ring, size), size)[:len(x)]
    return x


def make(kind: str, seconds: float, bpm: float = 100, key: str = "D", seed: int = 1, stop=None):
    rng = np.random.default_rng(seed)
    out, beat = np.zeros((int(SR * seconds), 2)), 60 / bpm
    pluck, bass = [(1, 1, 0.5), (3.98, 0.22, 0.12), (10, 0.05, 0.03)], [(1, 1, 0.9), (2, 0.35, 0.5), (3, 0.1, 0.2)]
    roots = [0, 0, -4, -2]                                          # the bass under every two bars
    if kind == "pulse":
        walk = [0, 7, 12, 7, 15, 12, 7, 10, 0, 7, 14, 7, 12, 10, 7, 3]
        for i in range(int(seconds / (beat / 2)) + 1):
            at, root = i * beat / 2, roots[i // 16 % 4]
            grow = min(1, 0.55 + at / seconds)
            put(out, tone(hz(root + walk[i % 16], key), 0.7, pluck), at + rng.normal(0, 0.002), rng.uniform(-0.5, 0.5), 0.26 * grow * (1 if i % 4 == 0 else rng.uniform(0.5, 0.75)))
            if i % 8 in (0, 3) and at > beat * 4:
                put(out, tone(hz(root - 24, key), 0.8, bass, 0.006), at, 0, 0.36)
            if at > beat * 8:
                n = int(SR * 0.05)
                hiss = np.diff(rng.normal(size=n + 1)) * np.exp(-np.arange(n) / n * 7)
                put(out, hiss, at, 0.3, 0.030 if i % 2 else 0.012)
        out = hall(out, 1.6, 0.22, rng)
    elif kind == "clock":
        for i in range(int(seconds / (beat / 2)) + 1):
            at = i * beat / 2
            put(out, tone(2900 if i % 2 else 2300, 0.05, [(1, 1, 0.02), (1.7, 0.5, 0.012)], 0.0005), at, -0.25 if i % 2 else 0.25, 0.10)
            if i % 8 == 4:
                put(out, tone(330, 0.2, [(1, 1, 0.09), (2.7, 0.4, 0.04)], 0.001), at, 0.1, 0.22)
            if i % 16 in (0, 6):
                put(out, tone(hz(roots[i // 16 % 4] - 24, key), 1.6, bass, 0.008), at, 0, 0.5)
            if i % 16 in (10, 13):
                put(out, tone(hz(roots[i // 16 % 4] + (7 if i % 16 == 10 else 3), key), 1.2, pluck), at, 0.3, 0.13)
        out = hall(out, 0.9, 0.16, rng)
    elif kind == "wonder":
        chord = beat * 4
        for i in range(int(seconds / chord) + 1):
            root = roots[i % 4]
            for j, step in enumerate((-24, -12, -5, 0, 3, 7, 14)):
                n = int(SR * (chord + 2))
                t = np.arange(n) / SR
                swell = np.minimum(1, t / 1.6) * np.minimum(1, (chord + 2 - t) / 2)
                voice = sum(np.sin(2 * np.pi * hz(root + step, key) * d * t + rng.uniform(0, 6)) for d in (0.997, 1, 1.004))
                put(out, voice * swell, i * chord, (j - 3) / 5, 0.045 / (1 + j * 0.25))
            for q, step in zip((1, 1.5, 2.5, 3), rng.permutation([12, 15, 19, 22])):
                put(out, tone(hz(root + step, key), 2.4, [(1, 1, 1.6), (2, 0.25, 0.8), (3, 0.08, 0.3)], 0.012), i * chord + q * beat, rng.uniform(-0.4, 0.4), 0.10)
        out = hall(out, 3.2, 0.42, rng)
    else:
        n = len(out)
        for c in (0, 1):
            air = np.cumsum(rng.normal(size=n))
            air = low(air - low(air, 40), 700)
            far = low(rng.normal(size=n), 160) * (1 + 0.6 * np.sin(np.arange(n) / SR * 0.5 + c * 0.3))
            out[:, c] = air / air.std() * 0.6 + far / far.std() * 0.5 + rng.normal(size=n) * 0.05
        out *= 0.012
        return out                                                  # as loud as a room really is
    out *= np.minimum(1, (seconds - np.arange(len(out)) / SR) / 0.6)[:, None]
    if stop:
        t = np.arange(len(out)) / SR
        out *= np.interp(t, [stop[0], stop[0] + 0.08, stop[1] - 0.02, stop[1]], [1, 0, 0, 1])[:, None]
    return out / np.abs(out).max() * 0.42


def write(path: str, x) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("kind", choices=("pulse", "clock", "wonder", "room"))
    a.add_argument("seconds", type=float)
    a.add_argument("out")
    a.add_argument("--bpm", type=float, default=100)
    a.add_argument("--key", default="D", choices=list(NOTES))
    a.add_argument("--stop", type=float, nargs=2)
    a.add_argument("--seed", type=int, default=1)
    a = a.parse_args()
    write(a.out, make(a.kind, a.seconds, a.bpm, a.key, a.seed, a.stop))
    print(f"{a.out}: {a.kind}, {a.seconds:g} s")
