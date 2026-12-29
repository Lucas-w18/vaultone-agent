"""A new model on trial against the one in use, or a skill against working without it: same tasks, hidden tests, one verdict. What is better comes in, by proof and not by name."""
from __future__ import annotations

import hashlib
import json
import os
import time
from math import comb
from pathlib import Path

from ..skills import TRIALS
from . import Result, Task, load_tasks, run_suite

RESULTS = "results.jsonl"       # in the skill's trials folder: whoever gets the skill sees on which model it helped, and by how much
SURE = .1                      # how likely luck alone may explain the difference, before it counts as one


def luck(won: int, lost: int) -> float:
    """How often a coin would give a split at least this uneven (two-sided sign test over the tasks only one of the two solved)."""
    n = won + lost
    return min(1.0, 2 * sum(comb(n, k) for k in range(max(won, lost), n + 1)) / 2 ** n) if n else 1.0


def verdict(new: list[Result], old: list[Result]) -> dict:
    """What the two runs say. Without a clear difference in what they solve, the time decides, and only a clear one: a quarter less."""
    was = {r.task: r for r in old}
    pairs = [(r, was[r.task]) for r in new if r.task in was]
    won = [a.task for a, b in pairs if a.passed and not b.passed]
    lost = [a.task for a, b in pairs if b.passed and not a.passed]
    chance, took, before = luck(len(won), len(lost)), sum(a.seconds for a, _ in pairs), sum(b.seconds for _, b in pairs)
    if chance <= SURE:
        take, why = len(won) > len(lost), "it solves more" if len(won) > len(lost) else "it solves less"
    elif len(lost) <= len(won) and took < .75 * before:
        take, why = True, "it solves as much in less time"
    else:
        take, why = False, "no clear difference: more tasks (--suite all) can tell, else keep what works"
    return {"take": take, "why": why, "won": won, "lost": lost, "luck": round(chance, 3), "seconds": round(took), "seconds_before": round(before)}


def run(new: str, old: str, models_path: str, tasks: list[Task], record: str | None = None, on_result=None) -> dict:
    """One model after the other, not task by task: on one graphics card every change of model is a load."""
    runs = [run_suite(m, models_path, tasks, record=record, label=f"trial {new} against {old}", on_result=on_result)["results"] for m in (new, old)]
    return verdict(*runs)


def skill(folder: str, model: str, models_path: str, record: str | None = None, on_result=None) -> dict:
    """The same model with the skill and without it, on the tasks the skill brings. A skill sounds useful by its text; in 17,820 runs
    code tools gave 19.5 points, documents 5.6 and skills a model wrote on the spot nothing (arXiv 2610.03564), so it is measured."""
    root = os.path.join(folder, TRIALS)
    if not os.path.isdir(root):
        raise ValueError(f"{os.path.basename(folder)} brings no tasks to try it on ({TRIALS}/<task>/task.yaml, the form of harness/evals/tasks)")
    tasks, name = load_tasks(root=root), os.path.basename(folder)
    runs = [run_suite(model, models_path, tasks, record=record, label=f"skill {name}: {'with' if s else 'without'}", on_result=on_result, skill=s)["results"] for s in (folder, "")]
    return {**verdict(*runs), "with": sum(r.passed for r in runs[0]), "without": sum(r.passed for r in runs[1]), "tasks": len(tasks)}


def _mark(folder: str) -> str:
    """One mark for all a score depends on: the text, its scripts and the tasks with their hidden tests. An exam made easier must not keep the old score."""
    h, root = hashlib.sha256(), Path(folder)
    for p in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and rel != f"{TRIALS}/{RESULTS}" and "__pycache__" not in p.parts:
            body = p.read_bytes().replace(b"\r\n", b"\n")
            h.update(f"{rel}\0{len(body)}\0".encode() + body)
    return h.hexdigest()[:12]


def keep(folder: str, model: str, out: dict) -> None:
    """Puts what a trial said into the skill's own folder. Its mark goes with it: a result says nothing about a skill or an exam that was rewritten since."""
    row = {"date": time.strftime("%Y-%m-%d"), "model": model, "mark": _mark(folder), **{k: out[k] for k in ("tasks", "with", "without", "seconds", "seconds_before", "take")}}
    with open(os.path.join(folder, TRIALS, RESULTS), "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def proof(folder: str) -> str:
    """The last trial of this very skill on this very exam in a few words; empty without one. The file of a downloaded skill is its author's claim, so only numbers and a plain model name are taken from it."""
    try:
        rows = [json.loads(x) for x in Path(folder, TRIALS, RESULTS).read_text(encoding="utf-8").splitlines()[-50:] if x.strip()]
        mark = _mark(folder)
        r = next(r for r in reversed(rows) if r.get("mark") == mark)
        model = "".join(c for c in str(r["model"]) if c.isalnum() or c in "-_.:/")[:40]
        return f"{int(r['with'])} of {int(r['tasks'])} tasks with it, {int(r['without'])} without ({model})"
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return ""
