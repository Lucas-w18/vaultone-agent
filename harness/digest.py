"""The daily digest: one phone message with what waits for you, what failed and what got done.

Code builds it from records that already exist (your inbox, pending posts, the run log), not a model, so
nothing that waits for you depends on a model mentioning it. What waits is read live: it stays in every digest
until you deal with it. <home>/digest.json keeps when the last one went out.
"""
from __future__ import annotations

import json
import os
import re
import time

from . import board, inbox, notify
from .gateway import dashboard
from .instructions import read_text
from .learn import NOTHING_NEW
from .scheduler import DAY, QUIET, Job
from .state import _atomic_write

NAME = "digest"
UNFINISHED = ("blocked", "step_cap")       # stop reasons of a run that ended without finishing its task
ITEM = 180                                 # characters of one line; the app has the full text


# ── what happened ────────────────────────────────────────────────────────────
def waiting(home: str) -> list[dict]:
    """Everything that needs you, whatever its age: questions, stuck tasks, posts, then messages."""
    posts = []
    mail = [{"kind": "question" if m.get("question") else "message", "from": m["from"], "text": m["text"]}
            for m in inbox.unread(home, inbox.YOU)]
    drafts = [{"kind": "post", "from": p.get("agent") or "an agent", "text": p["text"]} for p in posts]
    tasks = [{"kind": "task", "from": t["who"] or "the board", "text": f"{t['id']} {(t['notes'] or [t['text']])[-1]}"}
             for t in board.view(home) if t["status"] == "waiting"]
    return sorted(mail + drafts + tasks, key=lambda w: ("question", "task", "post", "message").index(w["kind"]))


def collect(home: str, since: float) -> dict:
    """{waiting, failed, done}. A job with both good and failed runs is in both lists."""
    jobs: dict[str, dict] = {}
    for r in reversed(dashboard.runs(home, None, 500)):                  # oldest first
        if not isinstance(r.get("job"), str) or r["job"] == NAME or "ok" not in r or dashboard.stamp(r.get("ts")) < int(since):
            continue
        j = jobs.setdefault(r["job"], {"job": r["job"], "runs": 0, "failures": 0, "why": "", "said": ""})
        stop, _, text = str(r.get("result", "")).partition(": ")
        j["runs"] += 1
        j["ok"] = r["ok"] and stop not in UNFINISHED
        if not j["ok"]:
            j["failures"] += 1
            j["why"] = r.get("error") or text
        elif not text.upper().startswith(QUIET) and not text.endswith(NOTHING_NEW):
            j["said"] = text
    return {"waiting": waiting(home),
            "failed": [j for j in jobs.values() if j["failures"]],
            "done": [j for j in jobs.values() if j["runs"] > j["failures"]]}


# ── the message ──────────────────────────────────────────────────────────────
def _line(text: str) -> str:
    text = " ".join(re.sub(rf"[*#`]+|{QUIET}", "", text).split())
    return text if len(text) <= ITEM else text[:ITEM - 1].rstrip() + "…"


def _runs(n: int) -> str:
    return f"{n} run{'s' * (n != 1)}"


def render(d: dict, limit: int = notify.MAX) -> str:
    """Plain text within `limit`. What waits for you is cut last, and every cut is counted."""
    quiet = [f"{j['job']} ({_runs(j['runs'] - j['failures'])})" for j in d["done"] if not j["said"]]
    sections = [
        (f"Waiting for you: {len(d['waiting'])}",
         [_line(f"{w['kind']} from {'@' if ' ' not in w['from'] else ''}{w['from']}: {w['text']}") for w in d["waiting"]]),
        (f"Failed: {len(d['failed'])}",
         [_line(f"{j['job']}, {j['failures']} of {_runs(j['runs'])}{', working again' if j['ok'] else ''}: {j['why']}")
          for j in d["failed"]]),
        ("Done",
         [_line(f"{j['job']}, {_runs(j['runs'] - j['failures'])}: {j['said']}") for j in d["done"] if j["said"]]
         + ([_line("nothing to report: " + ", ".join(quiet))] if quiet else [])),
    ]
    sections = [(title, lines, len(lines)) for title, lines in sections if lines]

    def text() -> str:
        return "\n\n".join("\n".join([title, *("- " + x for x in lines),
                                      *([f"- {total - len(lines)} more in the app"] if len(lines) < total else [])])
                           for title, lines, total in sections)
    for _, lines, _ in reversed(sections):
        while lines and len(text()) > limit:
            lines.pop()
    return text()


# ── once a day ───────────────────────────────────────────────────────────────
def job(project, at: str) -> Job:
    path = os.path.join(project.home, "digest.json")

    def fn() -> str:
        now = time.time()
        try:
            since = float(json.loads(read_text(path))["sent"])
        except (OSError, ValueError, KeyError, TypeError):
            since = now - DAY
        d = collect(project.home, since)
        if any(d.values()) and not notify.send(project.home, "Your day", render(d)):
            raise RuntimeError("no phone service accepted the digest")           # retried; `sent` stays where it was
        _atomic_write(path, json.dumps({"sent": now}))
        return f"{len(d['waiting'])} waiting, {len(d['failed'])} failed, {len(d['done'])} done"
    return Job(NAME, DAY, fn, at=at)
