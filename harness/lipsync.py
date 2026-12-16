"""Lip-sync check for talking shots: SyncNet scores how well the lips follow
the voice (harness/syncscore.py, run in its own CPU environment), and a
clip that is a few frames early or late is shifted onto the voice.

Optional: without C:/ai/syncnet (or media.json "syncnet_dir") talking shots
are made once and not scored, as before. Setup: docs/SETUP-MEDIA.md.
"""
from __future__ import annotations

import io
import json
import os
import subprocess

DIR = os.path.join(os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai")), "syncnet")
MIN_CONF = 5.0          # real footage scores ~6-9; under ~3 the lips do not follow the voice at all
MAX_SHIFT = 4           # frames at 25 fps (160 ms) we correct by moving the clip; more = make it again
MIN_FACE = 0.9          # share of frames with the face in view: a speaker who turns away fails
FPS = 25


def _paths(cfg: dict) -> tuple[str, str] | None:
    d = cfg.get("syncnet_dir", DIR)
    py = os.path.join(d, ".venv", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python")
    src = os.path.join(d, "src")
    ok = os.path.isfile(py) and os.path.isfile(os.path.join(src, "data", "syncnet_v2.model"))
    return (py, src) if ok else None


def available(cfg: dict) -> bool:
    return _paths(cfg) is not None


def portrait_box(size, faces):
    """Keep some headroom and both shoulders. Never pick a speaker from a group."""
    if len(faces) != 1:
        return None
    w, h = size
    l, t, r, b = faces[0]
    if not (0 <= l < r <= w and 0 <= t < b <= h):
        return None
    height = int(max((b - t) * 2.4, (r - l) * 3.1, h * 0.55))
    width = round(height * 9 / 16)
    if height > h * 0.90 or width > w or b - t < h * 0.16:
        return None
    x = min(max(0, (l + r - width) // 2), w - width)
    y = min(max(0, round((t + b) / 2 - height * 0.44)), h - height)
    if min(l - x, x + width - r) < width * 0.1 or t - y < height * 0.1 or y + height - b < height * 0.2:
        return None
    return x, y, x + width, y + height


def portrait(cfg: dict, png: bytes):
    """Return a close talking reference and the crop used, or leave it alone."""
    from PIL import Image
    paths = _paths(cfg)
    if not paths or not png.startswith(b"\x89PNG"):
        return png, None
    py, src = paths
    try:
        proc = subprocess.run([py, "-I", os.path.join(os.path.dirname(__file__), "syncscore.py"), src, "--portrait"],
                              input=png, capture_output=True, check=True, timeout=60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        faces = json.loads(proc.stdout.splitlines()[-1])["faces"]
        with Image.open(io.BytesIO(png)) as im:
            box = portrait_box(im.size, faces)
            if box:
                buf = io.BytesIO()
                im.crop(box).save(buf, format="PNG")
                return buf.getvalue(), box
    except (OSError, subprocess.SubprocessError, IndexError, KeyError, ValueError, TypeError):
        pass
    return png, None


def score(cfg: dict, ffmpeg: str, video: str, wav: str) -> dict:
    """{"offset": frames (negative = the voice is late), "conf", "dist", "frames"}."""
    py, src = _paths(cfg)
    p = subprocess.run([py, "-I", os.path.join(os.path.dirname(__file__), "syncscore.py"), src, video, wav],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                       env={**os.environ, "FFMPEG": ffmpeg}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("{")]
    if p.returncode or not lines:
        return {"offset": 0, "conf": 0.0, "error": (p.stderr.strip() or "no result")[-300:]}
    return json.loads(lines[-1])


def good(s: dict) -> bool:
    return (s.get("conf", 0) >= MIN_CONF and abs(s.get("offset", 99)) <= MAX_SHIFT
            and s.get("face", 1) >= MIN_FACE)


def better(a: dict | None, b: dict) -> bool:
    """Is score b better than a? In sync first, then confidence."""
    return a is None or (good(b), b.get("conf", 0)) > (good(a), a.get("conf", 0))


def shift(ffmpeg: str, video: str, offset: int, lead: float = 0.0) -> None:
    """Drop `lead` seconds from the start, and move the picture onto the voice: a
    negative offset (voice late) starts it later, a positive one earlier."""
    drop = lead + offset / FPS
    if abs(drop) < 0.5 / FPS:
        return
    d = abs(drop)
    offset = 1 if drop > 0 else -1
    tmp = video + ".shift.mp4"
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    args += (["-ss", f"{d:.3f}", "-i", video] if offset > 0
             else ["-i", video, "-vf", f"tpad=start_duration={d:.3f}:start_mode=clone"])
    args += ["-an", "-c:v", "libx264", "-preset", "slow", "-crf", "14", tmp]
    p = subprocess.run(args, capture_output=True, text=True, errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed: {p.stderr.strip()[-300:]}")
    os.replace(tmp, video)
