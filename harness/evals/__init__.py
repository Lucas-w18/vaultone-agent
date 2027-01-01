"""The eval suite: real coding and agent tasks the harness runs against itself.

Each task in tasks/<name>/ has
  task.yaml   the prompt; `protect`, files the agent must leave as they are; `answer`, a regex the
              final reply must match; `tags`
  repo/       the workspace the agent starts in
  hidden/     tests the agent never sees, copied in and run after it finishes
  solution/   a reference fix, laid over repo/ by the suite's own tests to prove every task is solvable

A task passes when the protected files are unchanged, the answer matches (if the task has one) and the
hidden tests pass (if it has them). Every run gets a fresh home, so nothing from the owner's memory,
skills or agents leaks in; the only thing a run carries is `guidance`, written into that home's
AGENTS.md, which is how `vaultone improve` tries a change. Results go to <home>/evals/results.jsonl.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field

import yaml

from ..gpu import StepAside, breakable, model_turn
from ..shell import _stop
from ..skills import TRIALS

TASKS_DIR = os.path.join(os.path.dirname(__file__), "tasks")
TIMEOUT = 600                 # seconds per task
CHECK_TIMEOUT = 300
LOCK_TIMEOUT = 24 * 3600      # a self-test is last in line: it may wait a whole day
TRACE_CHARS = 3000


@dataclass
class Task:
    name: str
    dir: str
    prompt: str
    protect: tuple[str, ...] = ()
    answer: str = ""
    tags: tuple[str, ...] = ()
    timeout: int = TIMEOUT
    steps: int = 40

    @property
    def hidden(self) -> list[str]:
        d = os.path.join(self.dir, "hidden")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def prepare(self, workspace: str, overlay: str | None = None) -> None:
        """Copy the task's repo into workspace, then `overlay` (a folder laid over it, e.g. its solution)."""
        shutil.copytree(os.path.join(self.dir, "repo"), workspace, dirs_exist_ok=True)
        if overlay:
            shutil.copytree(overlay, workspace, dirs_exist_ok=True)

    def check(self, workspace: str, reply: str) -> tuple[bool, str]:
        for rel in self.protect:
            if _sha(os.path.join(self.dir, "repo", rel)) != _sha(os.path.join(workspace, rel)):
                return False, f"changed {rel}, which it was told to leave alone"
        if self.answer and not re.search(self.answer, reply or ""):
            return False, "the answer is wrong or missing"
        if not self.hidden:
            return True, "answer matches"
        for name in self.hidden:
            shutil.copy2(os.path.join(self.dir, "hidden", name), os.path.join(workspace, name))
        tests = [n for n in self.hidden if n.startswith("test_")]
        try:
            p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-x", *tests],
                               cwd=workspace, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=CHECK_TIMEOUT, env=_clean_env(workspace))
        except subprocess.TimeoutExpired:
            return False, "the hidden tests timed out"
        if p.returncode == 0:
            return True, "hidden tests pass"
        lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
        return False, "hidden tests fail: " + (lines[-1] if lines else p.stderr.strip()[-200:])

    def names(self) -> set[str]:
        """What general advice has no reason to contain: file names, the functions and classes the repo defines,
        identifiers with an underscore, and the numbers in the expected answer."""
        found = set(re.findall(r"\d{3,}", self.answer))
        for root, _, files in os.walk(os.path.join(self.dir, "repo")):
            for f in files:
                found.add(f)
                with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                    found |= identifiers(fh.read())
        return found

    def env(self, workspace: str) -> dict:
        """Environment variables the agent's run needs on top of ours."""
        return {}

    def audit(self, calls: list[tuple[str, str]]) -> str:
        """Why the run does not count, given its tool calls (name, arguments); empty when it does."""
        return ""


@dataclass
class Result:
    task: str
    passed: bool
    why: str
    seconds: float
    stop_reason: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)
    trace: str = ""               # the tool calls and their results, clipped: what `improve` learns from


def identifiers(code: str) -> set[str]:
    return {*re.findall(r"\b(?:def|class)\s+([A-Za-z]\w{5,})", code),
            *re.findall(r"\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+\b", code)}


def load_tasks(names: list[str] | None = None, root: str = TASKS_DIR) -> list[Task]:
    tasks = []
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        meta_path = os.path.join(d, "task.yaml")
        if not os.path.isfile(meta_path) or (names and name not in names):
            continue
        with open(meta_path, encoding="utf-8") as f:
            meta = yaml.safe_load(f)
        tasks.append(Task(name, d, meta["prompt"].strip(), tuple(meta.get("protect") or ()),
                          meta.get("answer") or "", tuple(meta.get("tags") or ())))
    missing = set(names or ()) - {t.name for t in tasks}
    if missing:
        raise ValueError(f"no such task: {', '.join(sorted(missing))}")
    return tasks


def run_task(task: Task, model: str, models_path: str, guidance: str = "", **more) -> Result:
    """One fresh home, one headless agent turn on the task, then the check. When the owner waits for the card the task stops and is done
    again after, from the start: its agent is a program of its own, doesn't know who waits, and held a chat up for three minutes (01-01)."""
    while True:
        try:
            return _try_task(task, model, models_path, guidance, **more)
        except StepAside:
            continue


def _program(argv: list[str], cwd: str, env: dict, timeout: float) -> subprocess.CompletedProcess:
    """Runs to its end, or until somebody waits whom this turn stops for (StepAside)."""
    p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                         errors="replace", env=env, start_new_session=os.name != "nt")
    try:
        out, err = breakable(lambda: p.communicate(timeout=timeout), lambda: _stop(p))
    except subprocess.TimeoutExpired:
        _stop(p)
        raise
    except StepAside:
        p.wait(30)                                  # its folder is deleted next
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _try_task(task: Task, model: str, models_path: str, guidance: str, review: bool = False, lean: bool = False, skill: str = "") -> Result:
    """`skill`: the folder of one skill that home has."""
    home = tempfile.mkdtemp(prefix=f"vaultone-eval-{task.name}-")
    try:
        _fresh_home(home, models_path, guidance)
        if skill:
            shutil.copytree(skill, os.path.join(home, "skills", os.path.basename(os.path.normpath(skill))), ignore=lambda d, names: [n for n in names if n == TRIALS and os.path.samefile(d, skill)])
        workspace = os.path.join(home, "workspace")
        task.prepare(workspace)
        sessions = os.path.join(home, "sessions")
        argv = [sys.executable, "-m", "harness", "--home", home, "--models", models_path, "--workspace", workspace,
                "run", "--json", "--yes", "--step-cap", str(task.steps),
                *(["--review"] if review else []), *(["--lean"] if lean else []),
                *(["--guidance"] if lean and guidance.strip() else []), "--model", model, task.prompt]
        try:
            with model_turn(timeout=LOCK_TIMEOUT, who="A benchmark", doing=task.name, spare=True):   # the owner's lock: a task and a live agent never swap models on each other
                started = time.monotonic()
                p = _program(argv, workspace, {**os.environ, "VAULTONE_GPU_HELD": "1", **task.env(workspace)}, task.timeout)
            out = _last_json(p.stdout)
        except subprocess.TimeoutExpired:
            return Result(task.name, False, f"no answer within {task.timeout}s", task.timeout, "timeout", task.tags,
                          trace(sessions))
        seconds = round(time.monotonic() - started, 1)
        if not out:
            return Result(task.name, False, "the run crashed: " + (p.stderr.strip()[-300:] or "no output"),
                          seconds, "error", task.tags)
        passed, why = task.check(workspace, out.get("text") or "")
        if foul := task.audit(tool_calls(sessions)):
            passed, why = False, foul
        return Result(task.name, passed, why, seconds, out.get("stop_reason") or "", task.tags,
                      trace(sessions))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def run_suite(model: str, models_path: str, tasks: list[Task], guidance: str = "", record: str | None = None,
              label: str = "", on_result=None, review: bool = False, lean: bool = False, skill: str = "") -> dict:
    results = []
    for t in tasks:
        r = run_task(t, model, models_path, guidance, review=review, lean=lean, skill=skill)
        results.append(r)
        if on_result:
            on_result(r)
    summary = summarize(results)
    if record:
        os.makedirs(os.path.dirname(record), exist_ok=True)
        with open(record, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "label": label, "review": review, "lean": lean,
                                "guidance_sha": hashlib.sha256(guidance.encode()).hexdigest()[:12],
                                **summary, "results": [asdict(r) for r in results]}, ensure_ascii=False) + "\n")
    return {**summary, "results": results}


def summarize(results: list[Result]) -> dict:
    n = len(results)
    passed = sum(r.passed for r in results)
    return {"passed": passed, "total": n, "score": round(passed / n, 3) if n else 0.0,
            "seconds": round(sum(r.seconds for r in results), 1)}


def _messages(sessions_dir: str):
    for name in sorted(os.listdir(sessions_dir)) if os.path.isdir(sessions_dir) else ():
        with open(os.path.join(sessions_dir, name), encoding="utf-8") as f:
            for raw in f:
                yield json.loads(raw).get("message") or {}


def _calls(message: dict):
    for c in message.get("tool_calls") or ():
        fn = c.get("function") or c
        args = fn.get("arguments")
        yield fn.get("name"), args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)


def tool_calls(sessions_dir: str) -> list[tuple[str, str]]:
    return [c for m in _messages(sessions_dir) for c in _calls(m)]


def trace(sessions_dir: str, limit: int = TRACE_CHARS) -> str:
    """What the agent did, one line per tool call and result, from its session transcript."""
    lines = []
    for m in _messages(sessions_dir):
        if m.get("role") == "assistant":
            lines += [f"> {name} {args[:160]}" for name, args in _calls(m)]
            if m.get("content") and not m.get("tool_calls"):
                lines.append("reply: " + str(m["content"])[:300])
        elif m.get("role") == "tool":
            lines.append("  " + " ".join(str(m.get("content") or "").split())[:160])
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit // 3] + "\n[...]\n" + text[-2 * limit // 3:]


def _fresh_home(home: str, models_path: str, guidance: str) -> None:
    from ..init import init_home
    init_home(home)
    shutil.copy2(models_path, os.path.join(home, "models.yaml"))
    if guidance.strip():
        with open(os.path.join(home, "AGENTS.md"), "w", encoding="utf-8") as f:
            f.write("# AGENTS.md\n\n" + guidance.strip() + "\n")


def _clean_env(workspace: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "VAULTONE"))}
    env["PYTHONPATH"] = workspace
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _last_json(stdout: str) -> dict:
    for line in reversed(stdout.strip().splitlines()):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def _sha(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return "missing"
