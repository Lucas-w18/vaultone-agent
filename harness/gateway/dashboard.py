"""What the phone's Agents, Media and System tabs show: each agent's runs,
memory, files and media, and the state of this PC.

Everything here is read-only except two things the user does on purpose:
editing an agent's memory files and "Run now". Paths stay inside the agent's
own workspace; .env files are never shown.
"""
from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from ..media import llama_servers
from ..state import _atomic_write

MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
               ".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm",
               ".glb": "model/gltf-binary", ".flac": "audio/flac", ".mp3": "audio/mpeg", ".wav": "audio/wav"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "ad-work"}
MAX_TEXT = 200_000
LOG_TAIL = 2_000_000          # bytes of schedule_log.jsonl read from the end


class NotFound(LookupError):
    pass


def _safe(ws: str, rel: str) -> str:
    """An existing file inside the workspace, never a .env file."""
    path = os.path.realpath(os.path.join(ws, rel))
    root = os.path.realpath(ws)
    if os.path.commonpath([root, path]) != root or not os.path.isfile(path):
        raise NotFound("no such file")
    if os.path.basename(path).lower().startswith(".env"):
        raise PermissionError("secrets files are not shown")
    return path


# ── runs ─────────────────────────────────────────────────────────────────────
def stamp(ts: str | None) -> float:
    """A log line's local time as seconds; 0 when there is none."""
    try:
        return time.mktime(time.strptime(ts or "", "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0.0


def runs(home: str, job: str | None = None, n: int = 30) -> list[dict]:
    """Newest-first scheduled runs from schedule_log.jsonl (optionally one job)."""
    p = os.path.join(home, "schedule_log.jsonl")
    try:
        with open(p, "rb") as f:
            f.seek(max(0, os.path.getsize(p) - LOG_TAIL))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and (job is None or r.get("job") == job):
            r.pop("trace", None)
            out.append(r)
            if len(out) >= n:
                break
    return out


# ── media ────────────────────────────────────────────────────────────────────
def media_items(ws: str, limit: int = 120) -> list[dict]:
    """Newest-first images/videos in <ws>/media with what made them (sidecar .json)."""
    d = os.path.join(ws, "media")
    files = []
    try:
        with os.scandir(d) as entries:
            for entry in entries:
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in MEDIA_TYPES:
                    with contextlib.suppress(OSError):
                        if entry.is_file():
                            st = entry.stat()
                            files.append((st.st_mtime, entry.name, ext, st.st_size))
    except OSError:
        return []
    files.sort(reverse=True)
    videos = {os.path.splitext(n)[0] for _, n, e, _ in files if e in (".mp4", ".webm", ".glb")}
    out = []
    for ts, n, ext, size in files:
        base = os.path.splitext(n)[0]
        if ext == ".jpg" and base in videos:              # an ad's poster: shown with its video
            continue
        kind = ("model" if ext == ".glb" else "video" if ext in (".mp4", ".webm")
                else "audio" if ext in (".flac", ".mp3", ".wav") else "image")
        out.append({"file": n, "kind": kind, "ts": ts, "size": size, "meta": {}})
    return _group_versions(out, d, limit)


def _group_versions(items: list[dict], folder: str, limit: int) -> list[dict]:
    """An ad's hook variants (<name>-hook2.mp4 ...) become one card: the main
    video, with every version under "versions" (the first hook first)."""
    def key(i):
        return re.sub(r"-hook\d+$", "", os.path.splitext(i["file"])[0]) if i["kind"] == "video" else i["file"]

    def order(i):
        m = re.search(r"-hook(\d+)$", os.path.splitext(i["file"])[0])
        return int(m.group(1)) if m else 1
    groups: dict[str, list[dict]] = {}
    for i in items:
        groups.setdefault(key(i), []).append(i)
    out = []
    # The newest variant puts its whole group on the page, even if the main video is old.
    for g in list(groups.values())[:limit]:
        for item in g:
            base = os.path.splitext(item["file"])[0]
            with contextlib.suppress(OSError, ValueError):
                item["meta"] = json.loads(Path(folder, base + ".json").read_text(encoding="utf-8"))
            if item["kind"] == "video" or item["kind"] != "image" and os.path.isfile(os.path.join(folder, base + ".jpg")):      # a video's is made when asked for
                item["poster"] = base + ".jpg"
        g.sort(key=order)
        main = dict(g[0])
        if len(g) > 1:
            main["versions"] = [{"file": v["file"], "poster": v.get("poster"), "hook": (v.get("meta") or {}).get("hook")
                                 or ((v.get("meta") or {}).get("lines") or [""])[0],
                                 "lipsync": (v.get("meta") or {}).get("lipsync")} for v in g]
            main["ts"] = max(v["ts"] for v in g)
        out.append(main)
    return out


def cover(ws: str, name: str, ffmpeg: str | None) -> None:
    """The cover <name>.jpg of a video that has none, from its first seconds: an iPhone shows a black tile until the video is played (12-30)."""
    root = os.path.join(ws, "media")
    base, ext = os.path.splitext(os.path.basename(name))
    video = next((v for x in (".mp4", ".webm") if os.path.isfile(v := os.path.join(root, base + x))), None)
    if ext != ".jpg" or not video or not ffmpeg or os.path.exists(os.path.join(root, base + ".jpg")):
        return
    fd, new = tempfile.mkstemp(suffix=".jpg", dir=root)              # two tiles may ask at once
    os.close(fd)
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-t", "4", "-i", video, "-vf", "thumbnail=96,scale='min(720,iw)':-2", "-frames:v", "1", "-q:v", "4", new],
                   capture_output=True, stdin=subprocess.DEVNULL, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if os.path.getsize(new):
        os.replace(new, os.path.join(root, base + ".jpg"))
    else:
        os.remove(new)


def media_path(ws: str, name: str) -> tuple[str, str]:
    """(path, content type) of a file directly in <ws>/media; nothing else."""
    root = os.path.realpath(os.path.join(ws, "media"))
    path = os.path.realpath(os.path.join(root, name))
    ctype = MEDIA_TYPES.get(os.path.splitext(path)[1].lower())
    if not ctype or os.path.dirname(path) != root or not os.path.isfile(path):
        raise NotFound("no such media file")
    return path, ctype


# ── files ────────────────────────────────────────────────────────────────────
def recent_files(ws: str, limit: int = 60, scan: int = 5000) -> list[dict]:
    out, seen = [], 0
    for root, dirs, names in os.walk(ws):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
        for n in names:
            seen += 1
            if n.lower().startswith(".env") or os.path.splitext(n)[1].lower() in MEDIA_TYPES:
                continue
            p = os.path.join(root, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out.append({"path": os.path.relpath(p, ws).replace("\\", "/"), "ts": st.st_mtime, "size": st.st_size})
        if seen > scan:
            break
    out.sort(key=lambda f: f["ts"], reverse=True)
    return out[:limit]


def read_text(ws: str, rel: str) -> dict:
    p = _safe(ws, rel)
    size = os.path.getsize(p)
    with open(p, "rb") as f:
        raw = f.read(MAX_TEXT)
    if b"\0" in raw[:4096]:
        raise PermissionError("not a text file")
    return {"path": rel, "text": raw.decode("utf-8", "replace"), "truncated": size > MAX_TEXT, "ts": os.path.getmtime(p)}


def write_text(ws: str, rel: str, text: str) -> dict:
    p = os.path.realpath(os.path.join(ws, rel))
    root = os.path.realpath(ws)
    if os.path.commonpath([root, p]) != root:
        raise NotFound("outside the workspace")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _atomic_write(p, text)
    return {"ok": True, "path": rel, "ts": os.path.getmtime(p)}


# ── this PC ──────────────────────────────────────────────────────────────────
def _gpu() -> dict | None:
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,temperature.gpu,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        name, used, total, temp, util = [x.strip() for x in p.stdout.splitlines()[0].split(",")]
        return {"name": name, "vram_used_mb": int(float(used)), "vram_total_mb": int(float(total)),
                "temp_c": round(float(temp)), "util_pct": round(float(util))}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


# Whoever listens on this PC takes the call at once. A port nobody listens on costs 2 s on Windows, and the System page waited that long whenever ComfyUI was off.
@functools.cache
def _http() -> httpx.Client:                          # one for all: each new one loads the certificates of the web, 0.2 s, to ask this PC
    return httpx.Client(timeout=httpx.Timeout(3, connect=.4))


def _ollama(url: str) -> list | None:
    try:
        return [{"name": m["name"], "vram_gb": round(m.get("size_vram", 0) / 1e9, 1), "until": m.get("expires_at", "")}
                for m in _http().get(url + "/api/ps").json().get("models", [])]
    except (httpx.HTTPError, ValueError):
        return None


def _llama(url: str) -> list | None:
    """The models a llama.cpp router has loaded. Asking for the list never loads one."""
    try:
        return [{"name": m["id"]} for m in _http().get(url + "/v1/models").json().get("data", [])
                if (m.get("status") or {}).get("value") == "loaded"]
    except (httpx.HTTPError, ValueError, KeyError, AttributeError):
        return None


def _comfy(url: str) -> bool:
    try:
        return _http().get(url + "/system_stats").status_code == 200
    except httpx.HTTPError:
        return False


def system(home: str, ollama: str = "http://127.0.0.1:11434", comfy: str = "http://127.0.0.1:8188",
           llama: list[str] | None = None) -> dict:
    with ThreadPoolExecutor(4) as ex:                 # ask all at once
        gpu, up = ex.submit(_gpu), ex.submit(_comfy, comfy)
        models = [*(ex.submit(_llama, url) for url in (llama_servers(home) if llama is None else llama)), ex.submit(_ollama, ollama)]
        out: dict = {"gpu": gpu.result(), "time": time.time(), "comfyui": up.result()}
        found = [m.result() for m in models]
        out["engine"], out["loaded_models"] = any(m is not None for m in found), [x for m in found for x in m or []]
    du = shutil.disk_usage(home)
    out["disk"] = {"free_gb": round(du.free / 1e9), "total_gb": round(du.total / 1e9)}
    return out
