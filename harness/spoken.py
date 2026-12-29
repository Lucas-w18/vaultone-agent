"""A line somebody says in the picture, with a voice recorded first (the recipe the owner chose for Table Nine, 12-26).

The video model's own voice sounds made, and in a medium shot its mouths are too few pixels: teeth blend into one white bar. So the shot is filmed once for its
room and for the moment of the line; the recorded voice takes that moment, over the quiet of the same room; the picture is made again for that voice, whole and
with the head filling the frame; the large head is laid back where it was cut out. Nothing here needs a GPU: the filming is Film._voiced in film.py.
"""
from __future__ import annotations

import io
import subprocess

import numpy as np

RATE, SEEDS = 48000, (5, 77, 12)
FITS = 3.5                # SyncNet over a voice held fixed; the shot the owner chose has 4.0
MEETS = 2.5               # the least SyncNet gives lips that a viewer takes for the words
APART = 22.0              # how far the large head and the shot may differ along the seam (0 to 255) before the seam is seen


def pcm(ffmpeg: str, path: str) -> np.ndarray:
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64)


def save(ffmpeg: str, path: str, x: np.ndarray, rate: int = RATE) -> None:
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-", "-ar", str(rate), path], input=np.clip(x, -.98, .98).astype(np.float32).tobytes(),
                   check=True, timeout=120)


def _loud(x: np.ndarray, step: int) -> np.ndarray:
    return np.sqrt((x[:len(x) // step * step].reshape(-1, step) ** 2).mean(1) + 1e-12)


def _words(x: np.ndarray, part: float) -> tuple[int, int]:
    e = _loud(x, 480)
    on = np.flatnonzero(e > e.max() * part)
    return int(on[0]) * 480, int(on[-1] + 1) * 480


def lay(shot: np.ndarray, line: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The recorded line where the shot's own voice was, as loud as it was: alone, and with the shot's room and breath around it."""
    a, b = _words(shot, .12)
    s, e = _words(line, .05)
    x = line[max(0, s - 1200):e + 4800].copy()
    x[:480] *= np.linspace(0, 1, 480)
    x[-2400:] *= np.linspace(1, 0, 2400)
    x *= np.sqrt((shot[a:b] ** 2).mean()) / max(1e-9, np.sqrt((x ** 2).mean()))
    at = max(0, min(a - 1200, len(shot) - len(x)))                       # a longer line starts earlier rather than lose its last word
    voice = np.zeros(len(shot))
    n = min(len(x), len(shot) - at)
    voice[at:at + n] = x[:n]
    # the room under the words: the quietest 0.3 s of the same recording, to and fro
    e = _loud(shot, 2400)
    e[a // 2400:-(-b // 2400)] = np.inf
    k = int(np.argmin(np.convolve(e, np.ones(6), "valid"))) * 2400 if len(e) > 6 else 0
    quiet = shot[k:k + 14400] if np.isfinite(e[k // 2400:k // 2400 + 6]).all() else np.zeros(14400)
    lo, hi = max(0, min(a - 1920, at)), min(len(shot), max(b + 7200, at + n))
    fill, g, f = np.resize(np.concatenate([quiet, quiet[::-1]]), hi - lo), np.ones(hi - lo), 960
    g[:f] = np.linspace(0, 1, f)
    if hi < len(shot):
        g[-f:] = np.linspace(1, 0, f)
    bed = shot.copy()
    bed[lo:hi] = bed[lo:hi] * (1 - g) + fill * g
    return voice, bed + voice


def moved(x: np.ndarray, frames: int, fps: int = 25) -> np.ndarray:
    """The sound where SyncNet hears it belong: `frames` below 0 means it lies late."""
    k = round(-frames / fps * RATE)
    if not k:
        return x
    return np.concatenate([x[k:], x[-k:][::-1]]) if k > 0 else np.concatenate([x[:-k][::-1], x[:k]])


def back(ffmpeg: str, near: str, far: str, box: tuple[int, int, int, int], size: tuple[int, int], out: str) -> float:
    """The head that was filmed large, laid back into the shot with soft edges. How far both pictures differ along that edge comes back: at the worst moment."""
    from PIL import Image, ImageFilter
    left, top, w, h = box[0], box[1], box[2] - box[0], box[3] - box[1]
    read = lambda p, vf: subprocess.Popen([ffmpeg, "-v", "error", "-i", p, "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)     # noqa: E731
    soft = round(w * .103)
    m = Image.new("L", (w, h), 0)
    m.paste(255, (soft, soft, w - soft, h - soft))
    m = np.asarray(m.filter(ImageFilter.GaussianBlur(soft / 2.5)), np.float32)[..., None] / 255
    edge, worst = (m[..., 0] > .2) & (m[..., 0] < .8), 0.0
    a, b = read(near, f"scale={w}:{h}:flags=lanczos"), read(far, f"scale={size[0]}:{size[1]}")
    p = subprocess.Popen([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", "24", "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", out],
                         stdin=subprocess.PIPE)
    try:
        while True:
            x, y = a.stdout.read(w * h * 3), b.stdout.read(size[0] * size[1] * 3)
            if len(x) < w * h * 3 or len(y) < size[0] * size[1] * 3:
                break
            x, y = np.frombuffer(x, np.uint8).reshape(h, w, 3).astype(np.float32), np.frombuffer(y, np.uint8).reshape(size[1], size[0], 3).copy()
            was = y[top:top + h, left:left + w].astype(np.float32)
            worst = max(worst, float(np.abs(x - was)[edge].mean()))
            y[top:top + h, left:left + w] = (was * (1 - m) + x * m).clip(0, 255).astype(np.uint8)
            p.stdin.write(y.tobytes())
    finally:
        for r in (a, b):
            r.stdout.close()
            r.wait()
        p.stdin.close()
        p.wait()
    return round(worst, 1)


def large(png: bytes, box: tuple[int, int, int, int], size: tuple[int, int]) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    with Image.open(io.BytesIO(png)) as im:
        im.convert("RGB").crop(box).resize(size, Image.LANCZOS).save(out, "PNG")
    return out.getvalue()
