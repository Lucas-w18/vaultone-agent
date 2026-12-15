"""What a scheduled agent is doing right now, step by step, for the phone.

A session's transcript is only written when its turn ends, so an unattended
shift was invisible until it finished. The scheduler records the loop's
events here as they happen (one small file per job, restarted each run), and
make_ad writes the stage it is at into its work folder."""
from __future__ import annotations

import json
import os
import re
import threading
import time

KEEP = 400          # events kept per run (older ones are dropped from the file's head on read)


def path(home: str, job: str) -> str:
    return os.path.join(home, "live", re.sub(r"[^\w-]", "_", job.lstrip("@")) + ".jsonl")


def _clip(v, n: int) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + " …"


class Recorder:
    """The on_event callback for one run: appends compact events to the job's live file."""

    def __init__(self, home: str, job: str):
        self.path = path(home, job)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock = threading.Lock()
        with open(self.path, "w", encoding="utf-8") as f:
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
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"kind": kind, "ts": time.time(), **data}, ensure_ascii=False) + "\n")

    def end(self, stop: str, text: str = "") -> None:
        self("end", {"stop": stop, "text": text})


def read(home: str, job: str) -> list[dict]:
    out = []
    try:
        with open(path(home, job), encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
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
        return {**json.load(open(best, encoding="utf-8")), "ad": os.path.basename(os.path.dirname(best))}
    except (OSError, ValueError):
        return None


def now(events: list[dict], stage_: dict | None) -> str:
    """One line for a dashboard card: what it is doing at this moment."""
    last = next((e for e in reversed(events) if e.get("kind") in ("assistant", "tool", "thinking")), None)
    if last and last["kind"] == "assistant" and last.get("calls"):
        name = last["calls"][-1]["name"]
        if name == "make_ad" and stage_:
            return "Making a video: " + stage_["stage"]
        return f"Using {name}"
    if last and last["kind"] == "tool":
        return f"Read the result of {last.get('name')}, thinking"
    return "Thinking" if events else "Starting"
