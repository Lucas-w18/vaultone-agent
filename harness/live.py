"""What a scheduled agent is doing right now, step by step, for the phone.

A session's transcript is only written when its turn ends, so an unattended
shift was invisible until it finished. The scheduler records the loop's
events here as they happen (one small file per job, restarted each run), and
make_ad writes the stage it is at into its work folder."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time

KEEP = 400          # events kept per run (older ones are dropped from the file's head on read)


def path(home: str, job: str) -> str:
    # Keep existing agent histories. A job named "writer" used to replace @writer's last run.
    key = job[1:] if re.fullmatch(r"@[a-z0-9_-]+", job) else "." + hashlib.sha256(job.encode()).hexdigest()
    return os.path.join(home, "live", key + ".jsonl")


def _clip(v, n: int) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + " …"


class Recorder:
    """The on_event callback for one run: appends compact events to the job's live file."""

    def __init__(self, home: str, job: str):
        self.path = path(home, job)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock = threading.Lock()
        with contextlib.suppress(OSError), open(self.path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"kind": "start", "ts": time.time()}) + "\n")

    def __call__(self, kind: str, data: dict) -> None:
        if kind == "delta":
            return
        if kind == "assistant":
            data = {"text": _clip(data.get("text") or "", 1500), "thinking": _clip(data.get("thinking") or "", 600),
                    "calls": [{"name": c.get("name"), "args": _clip(c.get("arguments", c.get("args", {})), 300)}
                              for c in data.get("calls") or []]}
        elif kind == "tool":
            call = data.get("call") or {}
            data = {"name": call.get("name"), "decision": data.get("decision"),
                    "error": bool(data.get("is_error")), "content": _clip(data.get("content") or "", 700)}
        elif kind not in ("thinking", "error", "notice", "end"):
            return
        else:
            data = {k: _clip(v, 700) if isinstance(v, str) else v for k, v in (data or {}).items()}
        with contextlib.suppress(OSError), self._lock, open(self.path, "a", encoding="utf-8") as f:      # a view: it must not end the run it shows
            f.write(json.dumps({"kind": kind, "ts": time.time(), **data}, ensure_ascii=False) + "\n")

    def end(self, stop: str, text: str = "") -> None:
        self("end", {"stop": stop, "text": text})


def read(home: str, job: str) -> list[dict]:
    out = []
    try:
        with open(path(home, job), "rb") as f:
            for line in f:
                try:
                    if isinstance(event := json.loads(line), dict):
                        out.append(event)
                except ValueError:
                    continue
    except OSError:
        return []
    return out[-KEEP:]


# ── make_ad's stage, in its work folder ──────────────────────────────────────
def stage(work: str, text: str) -> None:
    try:
        with open(os.path.join(work, "progress.json"), "w", encoding="utf-8") as f:
            json.dump({"stage": text, "ts": time.time()}, f)
    except OSError:
        pass


def latest_stage(workspace: str, within: float = 4 * 3600) -> dict | None:
    """The newest ad-in-progress in a workspace, if it moved recently."""
    root = os.path.join(workspace, "media", "ad-work")
    best = None
    try:
        for d in os.listdir(root):
            p = os.path.join(root, d, "progress.json")
            if os.path.isfile(p) and (best is None or os.path.getmtime(p) > os.path.getmtime(best)):
                best = p
    except OSError:
        return None
    if best is None or time.time() - os.path.getmtime(best) > within:
        return None
    try:
        with open(best, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("stage"), str):
            return None
        return {**data, "ad": os.path.basename(os.path.dirname(best))}
    except (OSError, ValueError):
        return None


PLAIN = {"generate_image": "Making a picture", "generate_video": "Making a video", "generate_music": "Making music",
         "generate_3d": "Making a 3D model", "make_ad": "Making a video ad", "film_from_3d": "Turning a 3D scene into film", "film_brief": "Planning a film", "generate_voice": "Recording a voice", "generate_sound": "Making sound effects",
         "train_product": "Learning a product",
         "bash": "Running a command", "read_file": "Reading a file", "write_file": "Writing a file",
         "edit_file": "Editing a file", "web_search": "Searching the web", "web_fetch": "Reading a web page",
         "browse": "Reading a web page", "browser_act": "Using a web page", "view_image": "Looking at a picture",
         "delegate": "Working through another agent", "send": "Messaging another agent"}


def now(events: list[dict], stage_: dict | None) -> str:
    """One line for a dashboard card: what it is doing at this moment."""
    last = next((e for e in reversed(events) if e.get("kind") in ("assistant", "tool", "thinking")), None)
    if last and last["kind"] == "assistant" and last.get("calls"):
        name = last["calls"][-1]["name"]
        if name == "make_ad" and stage_:
            return "Making a video: " + stage_["stage"]
        return PLAIN.get(name, f"Using {name}")
    if last and last["kind"] == "tool":
        return "Deciding what to do next"
    return "Deciding what to do next" if events else "Starting"
