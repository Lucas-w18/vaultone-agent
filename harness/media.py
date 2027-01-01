"""Images and video on this PC, through ComfyUI (the standard local engine
for diffusion models). The harness starts ComfyUI on demand, sends it a
workflow over its HTTP API, saves the result into the agent's folder and frees
the GPU again.

    <home>/media.json   {"comfy_dir": "D:/ComfyUI_windows_portable"}   (optional)

Without comfy_dir, ComfyUI is looked for in VAULTONE_COMFY_DIR, then the usual
places (comfy_dirs()): a folder holding ComfyUI/main.py, as the portable build has it.

One GPU: the caller already holds the model lock (gateway turn or scheduled
job), so this only has to move the language model out of VRAM first. Ollama
reloads it by itself on the next model call.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
import re
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path

import httpx

from .gpu import StepAside, ahead, breakable, chat_waits, give_way, model_turn
from .paths import AI_DIR

DEFAULT_DIR = AI_DIR + (
    "/ComfyUI_windows_portable" if os.name == "nt" else "/ComfyUI")
URL = "http://127.0.0.1:8188"
OLLAMA = "http://localhost:11434"
LLAMA = os.environ.get("VAULTONE_LLAMA_URL", "http://localhost:8080")   # llama.cpp router (no Ollama)
START_TIMEOUT = 180
RUN_TIMEOUT = 1800
LOST_AFTER = 60             # a submitted job in neither /queue nor /history this long is gone
# A job can also hang inside ComfyUI (a Wan load right after LTX can freeze with the GPU idle and /interrupt ignored):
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


def _stop_if_idle() -> None:
    """Another process may be rendering on the ComfyUI this one started: the model lock says so."""
    try:
        with model_turn(timeout=0):
            _stop()
    except TimeoutError:
        _stop_later()


def _stop_later() -> None:
    global _timer
    if _timer:
        _timer.cancel()
    if _proc:
        _timer = threading.Timer(IDLE_STOP, _stop_if_idle)
        _timer.daemon = True
        _timer.start()


atexit.register(_stop)


def comfy_dirs() -> list[str]:
    """Where ComfyUI is looked for when media.json names no comfy_dir, first match wins."""
    home = os.path.expanduser("~")
    names = ("ComfyUI_windows_portable", "ComfyUI")
    roots = [home, os.path.join(home, "Desktop"), os.path.join(home, "Downloads")]
    if os.name == "nt":
        roots += [f"{d}:/" for d in "CDE"] + [f"{d}:/ai" for d in "DE"]
    found = [os.environ.get("VAULTONE_COMFY_DIR", ""), DEFAULT_DIR]
    return [d for d in found if d] + [os.path.join(r, n) for r in roots for n in names]


def python_of(d: str) -> str:
    """Its own Python: inside the Windows build, or beside it where setup made one."""
    return os.path.join(d, "python_embeded", "python.exe") if os.name == "nt" else os.path.join(d, "venv", "bin", "python")


def _has_comfy(d: str) -> bool:
    return os.path.isfile(os.path.join(d, "ComfyUI", "main.py"))


def config(home: str) -> dict | None:
    """The ComfyUI setup, or None when it is not installed (tools not offered)."""
    cfg = {"url": URL}
    p = os.path.join(home, "media.json")
    if os.path.isfile(p):
        try:
            cfg.update(json.loads(Path(p).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None
    if "comfy_dir" not in cfg:
        cfg["comfy_dir"] = next((d for d in comfy_dirs() if _has_comfy(d)), DEFAULT_DIR)
    return cfg if _has_comfy(cfg["comfy_dir"]) else None


def available_models(cfg: dict) -> set[str]:
    root = os.path.join(cfg["comfy_dir"], "ComfyUI", "models")
    out = set()
    for sub in ("diffusion_models", "text_encoders", "vae", "loras", "frame_interpolation", "checkpoints",
                "model_patches", "audio_encoders", "latent_upscale_models", "background_removal"):
        d = os.path.join(root, sub)
        out |= set(os.listdir(d)) if os.path.isdir(d) else set()
    return out


def has_nodes(cfg: dict, pack: str) -> bool:
    """Whether a pack of ComfyUI nodes is installed."""
    return os.path.isdir(os.path.join(cfg.get("comfy_dir") or "", "ComfyUI", "custom_nodes", pack))


def _args(url: str) -> list[str]:
    """What the harness starts ComfyUI with; also how it knows its own again."""
    return ["--listen", "127.0.0.1", "--port", url.rsplit(":", 1)[-1], "--disable-auto-launch"]


def _kill_port(url: str) -> bool:
    """Kill whatever process listens on the ComfyUI port, ours or not (a wedged one ignores /interrupt and /free).
    True if something was killed."""
    port = url.rsplit(":", 1)[-1].strip("/")
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    pids = {ln.split()[-1] for ln in out.splitlines()
            if "LISTENING" in ln and len(ln.split()) >= 5 and ln.split()[1].endswith(":" + port)}
    killed = [subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True, timeout=30).returncode == 0
              for pid in pids - {"0"}]
    return any(killed)                        # False too when it belongs to an elevated process and we are not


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
            if _proc and _proc.poll() is not None:     # ours was shut in between and this one is another film's: its first job counted as "ComfyUI stopped" (12-29)
                _proc = None
            return
        d = self.cfg["comfy_dir"]
        with open(os.path.join(d, "vaultone-comfy.log"), "ab") as log:     # the child keeps its own handle
            _proc = subprocess.Popen([python_of(d), "-s",
                                      os.path.join("ComfyUI", "main.py"), *_args(self.url)],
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

    def _submit(self, graph: dict) -> str:
        r = self.http.post(self.url + "/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex}, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"ComfyUI refused the workflow: {r.text[:500]}")
        bad = r.json().get("node_errors") or {}
        if bad:            # ComfyUI drops the outputs these feed and runs the rest, which would "succeed" empty
            first = next(iter(bad.values()))
            raise RuntimeError(f"ComfyUI rejected {len(bad)} node(s): {first.get('class_type')}: "
                               + "; ".join(e.get("details") or e.get("message", "") for e in first.get("errors", []))[:400])
        return r.json()["prompt_id"]

    def _stop_job(self, pid: str, *, wait: bool = True) -> None:
        with contextlib.suppress(httpx.HTTPError):
            self.http.post(self.url + "/queue", json={"delete": [pid]}, timeout=15)
            self.http.post(self.url + "/interrupt", json={"prompt_id": pid}, timeout=15)
        if not wait:
            return
        end = time.monotonic() + 60                # it stops at its next step
        while self._known(pid) is True and time.monotonic() < end:
            time.sleep(0.3)

    def run(self, graph: dict, timeout: float = RUN_TIMEOUT) -> list[dict]:
        if give_way(self.free):                    # paused between two renders of a longer job
            unload_llms()
            self.start()
        start = time.monotonic()
        deadline = start + timeout
        pid = self._submit(graph)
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
                    return [f for out in h.get("outputs", {}).values()
                            for key in ("images", "gifs", "videos", "audio", "3d")
                            for f in out.get(key, []) if f.get("type") == "output"]
            elif h is True and now - start > STALL_AFTER and self._log_age() > STALL_AFTER:
                self.restart()                     # frozen in ComfyUI: the caller keeps its earlier take
                raise RuntimeError(f"ComfyUI froze on {pid}: nothing logged for {STALL_AFTER}s; restarted it")
            elif _proc is not None and _proc.poll() is not None:
                raise RuntimeError("ComfyUI stopped while the generation was running (see vaultone-comfy.log)")
            elif ahead():                          # the owner opened a chat, or their video waits for an agent's: a video shot takes minutes, so it stops here and is drawn again after
                self._stop_job(pid)
                return self.run(graph, timeout)
            elif now - seen > LOST_AFTER:
                raise RuntimeError(f"ComfyUI lost the job: {pid} is in neither its queue nor its history "
                                   f"after {now - seen:.0f}s (it was probably restarted)")
            time.sleep(1.5)
        self._stop_job(pid, wait=False)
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

    def _left_behind(self) -> bool:
        """Is this an idle ComfyUI that an earlier harness process started and left running? It has our own launch
        arguments. One the user opened has others, and one with work queued is in use: neither is ours to close."""
        try:
            argv = self.http.get(self.url + "/system_stats", timeout=10).json()["system"]["argv"]
            q = self.http.get(self.url + "/queue", timeout=10).json()
            return argv[1:] == _args(self.url) and q["queue_running"] == [] and q["queue_pending"] == []
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False

    def stop(self) -> None:
        """Give back all its memory: after /free the process still holds ~1.5 GB of the GPU
        and ~17 GB of models in RAM, and a 15 GB judge beside it spills to the CPU (2.5 tok/s, not 46).
        A ComfyUI the harness started is shut down (start() brings it back), also one left behind by an
        earlier process; one started by someone else only gets /free."""
        if _proc and _proc.poll() is None:
            _stop()
        elif not (self._left_behind() and _kill_port(self.url)):
            self.free()
            return
        end = time.monotonic() + 60
        while self.up():
            if time.monotonic() > end:               # it would not go: at least empty it
                self.free()
                return
            time.sleep(0.5)

    def free(self) -> None:
        with contextlib.suppress(httpx.HTTPError):
            self.http.post(self.url + "/free", json={"unload_models": True, "free_memory": True}, timeout=30)


GAP = 2.0               # seconds without a render before ComfyUI counts as idle


def _rendering(cfg: dict) -> bool | None:
    """Is this PC's ComfyUI working on something? None: none is running."""
    where = httpx.URL(cfg.get("url", URL))
    try:
        socket.create_connection((where.host, where.port or 80), timeout=0.2).close()   # a closed port is slow to say so
        c = Comfy(cfg)
        q = c.http.get(c.url + "/queue", timeout=5).json()
    except (OSError, httpx.HTTPError, ValueError):
        return None
    return bool(q.get("queue_running") or q.get("queue_pending"))


def close_idle(cfg: dict) -> bool:
    """Shut a ComfyUI that has nothing to do, or empty one that isn't ours to shut. A script an agent ran can leave one behind: its last 1.5 GB pushed
    part of the language model out of the GPU, which then read 300 tokens a second instead of 2,100."""
    if _rendering(cfg) is not False:
        return False
    time.sleep(GAP)                           # a script that renders one picture after another has a gap between them
    if _rendering(cfg) is not False:
        return False
    Comfy(cfg).stop()
    return True


def after_render(cfg: dict, timeout: float = 1800.0) -> bool:
    """Wait for a render an agent left running in the background, then clear it away. A language model loaded beside
    one lands partly outside the GPU: it read 20 tokens a second, timed out, and the render timed out with it."""
    if not _rendering(cfg):
        return False
    end = time.monotonic() + timeout
    while time.monotonic() < end and not close_idle(cfg) and _rendering(cfg) is not None:
        time.sleep(GAP)
    return True


def unload_llms(http: httpx.Client | None = None) -> None:
    """Move every local LLM out of VRAM, Ollama's and llama.cpp's (each reloads on the next call)."""
    h = http or httpx.Client(timeout=60)
    try:
        for m in h.get(OLLAMA + "/api/ps", timeout=10).json().get("models", []):
            h.post(OLLAMA + "/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=60)
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    for url in llama_servers():
        def loaded(url=url):
            return [m["id"] for m in h.get(url + "/models", timeout=httpx.Timeout(10, connect=.4)).json().get("data", [])      # a closed port costs ~2 s on Windows
                    if (m.get("status") or {}).get("value") not in ("unloaded", None)]
        try:
            for name in loaded():
                h.post(url + "/models/unload", json={"model": name}, timeout=60)
            for _ in range(60):               # the reply comes before the memory is free
                if not loaded():
                    break
                time.sleep(0.5)
        except (httpx.HTTPError, ValueError, KeyError, AttributeError):
            pass


def llama_servers(home: str | None = None) -> list[str]:
    """The llama.cpp servers of this PC, as models.yaml names them. Only port 8080 was asked, and the one `vaultone setup` makes has another:
    its model stayed on the card beside every render (12-31). The usual home's count too: a second home shares its card."""
    import yaml

    from .instructions import read_text, vaultone_home
    found = {}
    for at in (home or vaultone_home(), os.path.expanduser("~/.vaultone")):
        with contextlib.suppress(OSError, yaml.YAMLError, AttributeError, LookupError, TypeError):
            for m in yaml.safe_load(read_text(os.path.join(at, "models.yaml")))["models"].values():
                if m.get("provider") == "llamacpp" and httpx.URL(url := m.get("base_url") or LLAMA).host in ("127.0.0.1", "localhost"):
                    found[url.rstrip("/").removesuffix("/v1")] = None
    return list(found)


def local_model(alias: str, home: str | None = None) -> dict:
    """Where a role alias (build_model ...) runs, from ~/.vaultone/models.yaml:
    {"provider": "ollama" | "llamacpp" | ..., "base_url", "model", "think"}. Unknown: Ollama.
    EYES without an entry of its own is the model chosen at setup: a new install has no other, and the studio asked a server that wasn't there."""
    import yaml

    from .instructions import read_text, vaultone_home
    path = os.path.join(home or vaultone_home(), "models.yaml")
    try:
        doc = yaml.safe_load(read_text(path)) or {}
        models = doc.get("models") or {}
        m = models.get(alias) or {}
        if not m and alias == EYES and (main := models.get(doc.get("default")) or {}).get("provider") in ("ollama", "llamacpp"):
            m = main
    except (OSError, yaml.YAMLError, AttributeError):
        m = {}
    return {"provider": m.get("provider", "ollama"), "base_url": m.get("base_url") or (LLAMA if m.get("provider") == "llamacpp" else OLLAMA),
            "model": m.get("model", alias), "think": m.get("think"), "sampling": m.get("sampling") or {}}


EYES = "qwen4:35b-a3b-q4_K_M"     # the model that looks at pictures and clips, by its name in models.yaml
NO_EYES = "This needs a model on this PC that can look at pictures, and {model} doesn't answer. `vaultone setup` gets one that fits."
THINK_ROOM = 4000        # tokens a reasoning model may spend before its answer


def see(alias: str, prompt: str, images: list[bytes], side: int = 768, max_tokens: int = 1500,
        temperature: float = 0, json_mode: bool = False, keep: str = "5m", ctx: int = 16384,
        http: httpx.Client | None = None, system: str = "", effort: str = "low") -> str:
    """One vision answer from a local model, on whichever backend models.yaml names
    for it (Ollama or llama.cpp). Thinking is off, except for a llama.cpp model whose `think`
    is a level (low, medium, high): it reasons either way, and told not to it reasons in the answer
    and runs out of tokens there. It gets `effort` and THINK_ROOM on top of max_tokens.
    With `system` (who it is, the job, the limits, the format) the request is laid out as Meta's guide for Muse asks: system first, pictures before the text.
    Raises httpx.HTTPError / KeyError."""
    m, h = local_model(alias), http or httpx.Client(timeout=900)
    pics = [image_b64(i, side) for i in images]
    if m["provider"] == "llamacpp":
        from . import engine
        engine.ensure(m["base_url"])
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + p}} for p in pics]
        body = {**m["sampling"], "model": m["model"], "max_tokens": max_tokens, "temperature": temperature,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content[1:] + content[:1]}] if system else [{"role": "user", "content": content}]}
        if isinstance(m["think"], str):
            body["max_tokens"] += THINK_ROOM * (1 if effort == "low" else 4)
            body["chat_template_kwargs"] = {"enable_thinking": True, "reasoning_effort": effort}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        return _asked(h, m["base_url"].removesuffix("/v1") + "/v1/chat/completions", body)["choices"][0]["message"]["content"]
    body = {"model": m["model"], "stream": False, "think": False, "keep_alive": keep,
            "options": {**m["sampling"], "temperature": temperature, "num_ctx": ctx, "num_predict": max_tokens},
            "messages": [*([{"role": "system", "content": system}] if system else []), {"role": "user", "content": prompt, "images": pics}]}
    if json_mode:
        body["format"] = "json"
    return _asked(h, m["base_url"].removesuffix("/v1") + "/api/chat", body)["message"]["content"]


def _asked(h: httpx.Client, url: str, body: dict) -> dict:
    """The model's reply. The owner's message ends a look at pictures too; it is done again when they are through."""
    while True:
        try:
            r = breakable(lambda c=h: c.post(url, json=body), h.close)
        except StepAside:
            give_way(lambda: None if chat_waits() else unload_llms())
            h = httpx.Client(timeout=h.timeout)
            unload_llms()                       # the chat may have left another model in the memory
            continue
        except httpx.ConnectError as e:
            raise httpx.ConnectError(NO_EYES.format(model=body["model"])) from e
        if r.status_code == 404:
            raise httpx.HTTPStatusError(NO_EYES.format(model=body["model"]), request=r.request, response=r)
        r.raise_for_status()
        return r.json()


def _plain(im):
    """A picture the way a person sees it: upright (a phone stores a photo on its side, with a note how to turn it), and what is transparent on white:
    a drawing in black lines reached the model as a black square (12-31)."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
    return im.convert("RGB")


def crop(data: bytes, area: str) -> bytes:
    """The half (top, left, middle...) or quarter (top left...) of a picture that `area` names."""
    import io

    from PIL import Image
    words = area.lower().replace("-", " ").replace("center", "middle").replace("centre", "middle").split()
    if not words or set(words) - {"top", "bottom", "left", "right", "middle"}:
        raise ValueError("area is top, bottom, left, right, middle or a corner such as `top left`")
    im = _plain(Image.open(io.BytesIO(data)))
    w, h = im.size
    x = 0 if "left" in words else w // 2 if "right" in words else w // 4 if "middle" in words else 0
    y = 0 if "top" in words else h // 2 if "bottom" in words else h // 4 if "middle" in words else 0
    wide = w // 2 if {"left", "right", "middle"} & set(words) else w
    high = h // 2 if {"top", "bottom", "middle"} & set(words) else h
    buf = io.BytesIO()
    im.crop((x, y, x + max(wide, 1), y + max(high, 1))).save(buf, "PNG")
    return buf.getvalue()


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
        _plain(im).save(buf, "JPEG", quality=85)
        data = buf.getvalue()
    except ImportError:
        if len(data) > 6_000_000:
            raise ValueError("image too large to view without Pillow (pip install pillow)") from None
    return base64.b64encode(data).decode()


def write_meta(workspace: str, rel: str, meta: dict) -> None:
    """What made a media file, next to it (<name>.json): the dashboard shows it."""
    with open(os.path.join(workspace, os.path.splitext(rel)[0] + ".json"), "w", encoding="utf-8") as f:
        json.dump({**meta, "made": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False, indent=1)


def as_png(data: bytes) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    _plain(Image.open(io.BytesIO(data))).save(out, "PNG")
    return out.getvalue()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "media"


def _free(workspace: str, stem: str, ext: str) -> str:
    """media/<stem><ext>, numbered when taken: two sounds made in one second with the same first words were one file (12-31)."""
    n, rel = 1, f"media/{stem}{ext}"
    while any(os.path.exists(os.path.join(workspace, os.path.splitext(rel)[0] + e)) for e in (ext, ".json")):
        n += 1
        rel = f"media/{stem}-{n}{ext}"
    return rel


def save(workspace: str, data: bytes, name: str, ext: str, meta: dict) -> str:
    """Put a made file, and what made it, under <workspace>/media/; returns its path there."""
    os.makedirs(os.path.join(workspace, "media"), exist_ok=True)
    rel = _free(workspace, f"{time.strftime('%Y%m%d-%H%M%S')}-{_slug(name)}", ext)
    with open(os.path.join(workspace, rel), "wb") as f:
        f.write(data)
    write_meta(workspace, rel, meta)
    return rel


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
            data = c.fetch(f)
            rel = _free(workspace, f"{stamp}-{_slug(prompt)}{'-' + str(i + 1) if len(files) > 1 else ''}", ext)
            with open(os.path.join(workspace, rel), "wb") as out:
                out.write(data)
            write_meta(workspace, rel, {"prompt": prompt, **(meta or {})})
            saved.append(rel)
        return saved
    finally:
        c.free()
        _stop_later()
