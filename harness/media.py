"""Images and video on this PC, through ComfyUI (the standard local engine
for diffusion models). The harness starts ComfyUI on demand, sends it a
workflow over its HTTP API, saves the result into the agent's folder and frees
the GPU again.

    <home>/media.json   {"comfy_dir": "C:/ai/ComfyUI_windows_portable"}   (optional; that is the default)

One GPU: the caller already holds the model lock (gateway turn or scheduled
job), so this only has to move the language model out of VRAM first. Ollama
reloads it by itself on the next model call.
"""
from __future__ import annotations

import atexit
import io
import json
import os
import re
import subprocess
import threading
import time
import uuid

import httpx

DEFAULT_DIR = (os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai"))) + (
    "/ComfyUI_windows_portable" if os.name == "nt" else "/ComfyUI")
URL = "http://127.0.0.1:8188"
OLLAMA = "http://localhost:11434"
LLAMA = os.environ.get("VAULTONE_LLAMA_URL", "http://localhost:8080")   # llama.cpp router (no Ollama)
START_TIMEOUT = 180
RUN_TIMEOUT = 1800
LOST_AFTER = 60             # a submitted job in neither /queue nor /history this long is gone
# A job can also hang inside ComfyUI (a Wan load after LTX froze twice on 2026-12-12, GPU idle, /interrupt ignored):
# its log, which every sampler and loader writes to, stops growing. That long without a line means it is wedged.
STALL_AFTER = 600
IDLE_STOP = 600             # an idle ComfyUI we started still holds ~0.5 GB of VRAM: stop it after this
_proc: subprocess.Popen | None = None
_timer: threading.Timer | None = None


def _stop() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        _proc.kill()
    _proc = None


def _stop_later() -> None:
    global _timer
    if _timer:
        _timer.cancel()
    if _proc:
        _timer = threading.Timer(IDLE_STOP, _stop)
        _timer.daemon = True
        _timer.start()


atexit.register(_stop)


def config(home: str) -> dict | None:
    """The ComfyUI setup, or None when it is not installed (tools not offered)."""
    cfg = {"comfy_dir": DEFAULT_DIR, "url": URL}
    p = os.path.join(home, "media.json")
    if os.path.isfile(p):
        try:
            cfg.update(json.load(open(p, encoding="utf-8")))
        except (OSError, ValueError):
            return None
    return cfg if os.path.isfile(os.path.join(cfg["comfy_dir"], "ComfyUI", "main.py")) else None


def available_models(cfg: dict) -> set[str]:
    root = os.path.join(cfg["comfy_dir"], "ComfyUI", "models")
    out = set()
    for sub in ("diffusion_models", "text_encoders", "vae", "loras", "frame_interpolation", "checkpoints",
                "model_patches", "audio_encoders", "latent_upscale_models", "background_removal"):
        d = os.path.join(root, sub)
        out |= set(os.listdir(d)) if os.path.isdir(d) else set()
    return out


def _kill_port(url: str) -> bool:
    """Kill whatever process listens on the ComfyUI port, ours or not (a wedged one ignores /interrupt and /free)."""
    port = url.rsplit(":", 1)[-1].strip("/")
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    pids = {ln.split()[-1] for ln in out.splitlines()
            if "LISTENING" in ln and len(ln.split()) >= 5 and ln.split()[1].endswith(":" + port)}
    for pid in pids - {"0"}:
        subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True, timeout=30)
    return bool(pids)


class Comfy:
    def __init__(self, cfg: dict, http: httpx.Client | None = None):
        self.cfg, self.url = cfg, cfg.get("url", URL)
        self.http = http or httpx.Client(timeout=60)

    def up(self) -> bool:
        try:
            return self.http.get(self.url + "/system_stats", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def _log_age(self) -> float:
        try:
            return time.time() - os.path.getmtime(os.path.join(self.cfg.get("comfy_dir", ""), "vaultone-comfy.log"))
        except OSError:
            return 0.0

    def _wedged(self) -> bool:
        """A job is running but nothing has been logged for STALL_AFTER."""
        try:
            q = self.http.get(self.url + "/queue", timeout=10).json()
        except (httpx.HTTPError, ValueError):
            return False
        return bool(q.get("queue_running")) and self._log_age() > STALL_AFTER

    def restart(self) -> None:
        """Kill a wedged ComfyUI (ours or one an earlier gateway left behind) and start a fresh one."""
        global _proc
        _stop()
        _kill_port(self.url)
        end = time.monotonic() + 30
        while self.up() and time.monotonic() < end:
            time.sleep(1)
        _proc = None
        self.start()

    def start(self) -> None:
        global _proc
        if _timer:
            _timer.cancel()
        if self.up() and self._wedged():
            self.restart()
            return
        if self.up():
            return
        d = self.cfg["comfy_dir"]
        log = open(os.path.join(d, "vaultone-comfy.log"), "ab")
        _proc = subprocess.Popen([os.path.join(d, "python_embeded", "python.exe"), "-s", os.path.join("ComfyUI", "main.py"),
                          "--listen", "127.0.0.1", "--port", self.url.rsplit(":", 1)[-1], "--disable-auto-launch"],
                         cwd=d, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if self.up():
                return
            time.sleep(2)
        raise RuntimeError(f"ComfyUI did not start within {START_TIMEOUT}s (see {d}/vaultone-comfy.log)")

    def _known(self, pid: str) -> dict | bool | None:
        """The finished job's history entry, True while it is running or waiting, None when ComfyUI has
        neither (or cannot be reached)."""
        try:
            h = self.http.get(f"{self.url}/history/{pid}", timeout=15).json().get(pid)
            if h:
                return h
            q = self.http.get(self.url + "/queue", timeout=15).json()
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        rows = (q.get("queue_running") or []) + (q.get("queue_pending") or []) if isinstance(q, dict) else []
        return any(len(r) > 1 and r[1] == pid for r in rows) or None

    def run(self, graph: dict, timeout: float = RUN_TIMEOUT) -> list[dict]:
        start = time.monotonic()
        deadline = start + timeout
        r = self.http.post(self.url + "/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex}, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"ComfyUI refused the workflow: {r.text[:500]}")
        bad = r.json().get("node_errors") or {}
        if bad:            # ComfyUI drops the outputs these feed and runs the rest, which would "succeed" empty
            first = next(iter(bad.values()))
            raise RuntimeError(f"ComfyUI rejected {len(bad)} node(s): {first.get('class_type')}: "
                               + "; ".join(e.get("details") or e.get("message", "") for e in first.get("errors", []))[:400])
        pid = r.json()["prompt_id"]
        seen = time.monotonic()
        while time.monotonic() < deadline:
            h = self._known(pid)
            now = time.monotonic()
            if h:
                seen = now
            if isinstance(h, dict):
                st = h.get("status") or {}
                if st.get("status_str") == "error":
                    msgs = [m for m in st.get("messages", []) if m and m[0] == "execution_error"]
                    raise RuntimeError("generation failed: " + (json.dumps(msgs[-1][1])[:400] if msgs else "unknown"))
                if st.get("completed") or h.get("outputs"):
                    files = []
                    for out in h.get("outputs", {}).values():
                        for key in ("images", "gifs", "videos", "audio", "3d"):
                            files += [f for f in out.get(key, []) if f.get("type") == "output"]
                    return files
            elif h is True and now - start > STALL_AFTER and self._log_age() > STALL_AFTER:
                self.restart()                     # frozen in ComfyUI: the caller keeps its earlier take
                raise RuntimeError(f"ComfyUI froze on {pid}: nothing logged for {STALL_AFTER}s; restarted it")
            elif _proc is not None and _proc.poll() is not None:
                raise RuntimeError("ComfyUI stopped while the generation was running (see vaultone-comfy.log)")
            elif now - seen > LOST_AFTER:
                raise RuntimeError(f"ComfyUI lost the job: {pid} is in neither its queue nor its history "
                                   f"after {now - seen:.0f}s (it was probably restarted)")
            time.sleep(1.5)
        raise RuntimeError(f"generation took longer than {timeout:.0f}s")

    def upload(self, data: bytes, name: str) -> str:
        """Put an input file (image, or a .wav for LoadAudio) in ComfyUI's input folder; returns its name there."""
        kind = {".wav": "audio/wav", ".mp4": "video/mp4"}.get(os.path.splitext(name)[1].lower(), "image/png")
        r = self.http.post(self.url + "/upload/image", files={"image": (name, data, kind)},
                           data={"overwrite": "true"}, timeout=120)
        if r.status_code != 200:
            raise RuntimeError(f"ComfyUI refused the image upload: {r.text[:300]}")
        return r.json()["name"]

    def fetch(self, f: dict) -> bytes:
        r = self.http.get(self.url + "/view", params={"filename": f["filename"], "subfolder": f.get("subfolder", ""),
                                                      "type": f.get("type", "output")}, timeout=120)
        r.raise_for_status()
        return r.content

    def stop(self) -> None:
        """Give back all its memory: /free empties the GPU, but the process keeps
        ~17 GB of models in RAM. A ComfyUI we started is shut down (start() brings
        it back); one started by someone else only gets /free."""
        if _proc and _proc.poll() is None:
            _stop()
            end = time.monotonic() + 60
            while self.up() and time.monotonic() < end:
                time.sleep(0.5)
        else:
            self.free()

    def free(self) -> None:
        try:
            self.http.post(self.url + "/free", json={"unload_models": True, "free_memory": True}, timeout=30)
        except httpx.HTTPError:
            pass


def unload_llms(http: httpx.Client | None = None) -> None:
    """Move every local LLM out of VRAM, Ollama's and llama.cpp's (each reloads on the next call)."""
    h = http or httpx.Client(timeout=60)
    try:
        for m in h.get(OLLAMA + "/api/ps", timeout=10).json().get("models", []):
            h.post(OLLAMA + "/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=60)
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    if not _uses_llamacpp():                  # a closed port costs ~2 s on Windows
        return
    def loaded():
        return [m["id"] for m in h.get(LLAMA + "/models", timeout=10).json().get("data", [])
                if (m.get("status") or {}).get("value") not in ("unloaded", None)]
    try:
        for name in loaded():
            h.post(LLAMA + "/models/unload", json={"model": name}, timeout=60)
        for _ in range(60):                   # the reply comes before the memory is free
            if not loaded():
                break
            time.sleep(0.5)
    except (httpx.HTTPError, ValueError, KeyError, AttributeError):
        pass


def _uses_llamacpp(home: str | None = None) -> bool:
    try:
        text = open(os.path.join(home or os.path.expanduser("~/.vaultone"), "models.yaml"), encoding="utf-8").read()
    except OSError:
        return False
    return "provider: llamacpp" in text


def local_model(alias: str, home: str | None = None) -> dict:
    """Where a role alias (build_model ...) runs, from ~/.vaultone/models.yaml:
    {"provider": "ollama" | "llamacpp" | ..., "base_url", "model"}. Unknown: Ollama."""
    import yaml
    path = os.path.join(home or os.path.expanduser("~/.vaultone"), "models.yaml")
    try:
        m = (yaml.safe_load(open(path, encoding="utf-8")) or {}).get("models", {}).get(alias) or {}
    except (OSError, yaml.YAMLError):
        m = {}
    return {"provider": m.get("provider", "ollama"), "base_url": m.get("base_url", OLLAMA),
            "model": m.get("model", alias)}


def see(alias: str, prompt: str, images: list[bytes], side: int = 768, max_tokens: int = 1500,
        temperature: float = 0, json_mode: bool = False, keep: str = "5m", ctx: int = 16384,
        http: httpx.Client | None = None) -> str:
    """One vision answer from a local model, on whichever backend models.yaml names
    for it (Ollama or llama.cpp), thinking off. Raises httpx.HTTPError / KeyError."""
    m, h = local_model(alias), http or httpx.Client(timeout=900)
    pics = [image_b64(i, side) for i in images]
    if m["provider"] == "llamacpp":
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + p}} for p in pics]
        body = {"model": m["model"], "max_tokens": max_tokens, "temperature": temperature,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "user", "content": content}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = h.post(m["base_url"].removesuffix("/v1") + "/v1/chat/completions", json=body)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    body = {"model": m["model"], "stream": False, "think": False, "keep_alive": keep,
            "options": {"temperature": temperature, "num_ctx": ctx, "num_predict": max_tokens},
            "messages": [{"role": "user", "content": prompt, "images": pics}]}
    if json_mode:
        body["format"] = "json"
    r = h.post(m["base_url"].removesuffix("/v1") + "/api/chat", json=body)
    r.raise_for_status()
    return r.json()["message"]["content"]


def image_b64(data: bytes, side: int = 1280) -> str:
    """An image as base64 for a vision model: shrunk to <= side px as JPEG when
    Pillow is installed (keeps sessions and prompts small), else as it is."""
    import base64
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.thumbnail((side, side))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=85)
        data = buf.getvalue()
    except ImportError:
        if len(data) > 6_000_000:
            raise ValueError("image too large to view without Pillow (pip install pillow)")
    return base64.b64encode(data).decode()


def write_meta(workspace: str, rel: str, meta: dict) -> None:
    """What made a media file, next to it (<name>.json): the dashboard shows it."""
    with open(os.path.join(workspace, os.path.splitext(rel)[0] + ".json"), "w", encoding="utf-8") as f:
        json.dump({**meta, "made": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False, indent=1)


def as_png(data: bytes) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").save(out, "PNG")
    return out.getvalue()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "media"


def generate(cfg: dict, workspace: str, graph: dict, prompt: str, comfy: Comfy | None = None,
             unload=unload_llms, meta: dict | None = None) -> list[str]:
    """Run a workflow and save what it made under <workspace>/media/. Returns
    the saved paths, relative to the workspace."""
    from .hardlines import check
    check(prompt)
    c = comfy or Comfy(cfg)
    unload()
    c.start()
    try:
        files = c.run(graph(c) if callable(graph) else graph)     # a callable can upload inputs first
        if not files:
            raise RuntimeError("the workflow finished without an output file")
        os.makedirs(os.path.join(workspace, "media"), exist_ok=True)
        saved = []
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for i, f in enumerate(files):
            ext = os.path.splitext(f["filename"])[1].lower() or ".png"
            rel = f"media/{stamp}-{_slug(prompt)}{'-' + str(i + 1) if len(files) > 1 else ''}{ext}"
            with open(os.path.join(workspace, rel), "wb") as out:
                out.write(c.fetch(f))
            write_meta(workspace, rel, {"prompt": prompt, **(meta or {})})
            saved.append(rel)
        return saved
    finally:
        c.free()
        _stop_later()
