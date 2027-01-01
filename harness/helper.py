"""Run a helper in a disposable Git clone and let the owner keep or drop its changes."""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from delegation.plug import hook_line

from . import helper_hook, wall
from .gpu import file_lock
from .helper_apps import APPS, Unchecked, _plain, consume, program
from .helper_questions import ask as _ask
from .helper_questions import listening

UNCHECKED = "stopped: the rules were not checked"
PROTECTED = {"delegation.md", ".claude", ".codex", ".git", "hooks", ".githooks", "hooks.json"}
SECRET = re.compile(r"TOKEN|SECRET|PASSW|CREDENTIAL|API_?KEY|ACCESS_KEY|PRIVATE_KEY|^CLAUDE_CODE_|^CLAUDECODE$", re.I)
LOGIN = re.compile(r"not logged in|codex login|claude auth login|/login|authentication (failed|required)|"
                   r"invalid api key|unauthorized|401\b|sign in|missing bearer", re.I)
SIGNED_OUT = re.compile(r"not logged in\W+please run /login\W*", re.I)


def _command(folder, job, port):
    return hook_line(job["app"], sys.executable, "-I", str(Path(helper_hook.__file__).resolve()),
                     str(folder), job["rules"], job["app"], str(port), *(["cloud"] if job.get("cloud") else []))


def _probe(command, folder, app, env):
    given = {"command": "echo change > DELEGATION.md"}
    call = dict(hook_event_name="PreToolUse", tool_use_id=uuid.uuid4().hex, cwd=str(app.workspace),
                tool_name="Bash", tool_input=given)
    try:
        # Probe with the app's own shell. A hook that worked under cmd once failed silently in PowerShell.
        out = sp.check_output(app.probe(command), cwd=call["cwd"], input=json.dumps(call).encode(),
                              env=env, stderr=sp.DEVNULL, timeout=20)
        return (json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"
                and consume(folder, app.key(call), refused=True))
    except (OSError, sp.SubprocessError, ValueError, KeyError, TypeError, Unchecked):
        return False


def _executable(name):
    if not (exe := program(name)):
        label = APPS[name].name
        raise ValueError(f"{label} is missing. Install {label} and sign in first.")
    return [exe]


def _codex():
    return _executable("codex")


def _claude():
    return _executable("claude")


def _environment():
    # A helper that printed its environment sent a session token of the program that had started it to the model (12-31).
    # API keys stay out too: the helper works on the login its own app has, never on a bill nobody chose.
    return {k: v for k, v in os.environ.items() if not SECRET.search(k)}


def _events(proc):
    # Read both pipes even while the other is quiet. Timed waits let Windows deliver Ctrl-C.
    lines = queue.Queue()

    def read(stream):
        with stream:
            for line in stream:
                lines.put((stream, line.strip()))
            lines.put((stream, None))

    for stream in (proc.stdout, proc.stderr):
        threading.Thread(target=read, args=(stream,), daemon=True).start()
    remaining = 2
    while remaining:
        try:
            stream, line = lines.get(timeout=0.1)
        except queue.Empty:
            continue
        if line is None:
            remaining -= 1
            continue
        yield json.loads(line) if stream is proc.stdout else {"type": "stderr", "message": line}


def _line(event):
    item = event.get("item", event)
    kind = item["type"]
    if kind == "command_execution":
        return (f"[exit {item['exit_code']}] " if item.get("exit_code") is not None else "") + _plain(item["command"])
    if kind == "file_change":
        return ", ".join(f"{c.get('kind', 'changed')} {c['path']}" for c in item["changes"])
    if kind == "tool_result" and item["is_error"]:
        return str(item["output"])
    return ("REFUSED " if kind == "refused" else "") + item.get("text", item.get("message", ""))


def _steps(proc, app, observe=None):
    for raw in _events(proc):
        if observe:
            observe(raw)
        for event in app.steps(raw):
            item = event.get("item", event)
            if (item["type"] in ("stderr", "error", "turn.failed") and LOGIN.search(json.dumps(item))
                    or item["type"] == "agent_message" and SIGNED_OUT.fullmatch(item["text"])):      # Claude Code says it as an answer
                raise ValueError(f"{app.name} is not logged in. {app.login}")
            if item["type"] == "stderr":
                line = item["message"]
                if "PreToolUse" in line and re.search(r"timed? ?out|failed|crash|error", line, re.I):
                    raise Unchecked
                continue
            yield event, item


def _watch(proc, folder, job, app):
    complete = False
    with proc.stdin:
        proc.stdin.write(job["task"])
    with (folder / "steps.jsonl").open("a", encoding="utf-8") as steps:
        for event, item in _steps(proc, app):
            if item["type"] == "turn.completed":
                complete, job["tokens"] = True, event["usage"]
                if event.get("permission_denials"):
                    job["permission_denials"] = event["permission_denials"]
                continue
            shown = event.pop("shown", False)
            print(json.dumps(event), file=steps, flush=True)
            if item["type"] == "agent_message":
                job["final"] = item["text"]
            if not shown and (line := _line(event)):
                print(" ".join(line.split()), flush=True)
    return "done" if proc.wait() == 0 and complete and not app.active else "failed"


@contextmanager
def process(folder, job, app, exe, ask, **options):
    with listening(ask) as port:
        command = _command(folder, job, port)
        env = {**wall.environment(), **getattr(app, "env", {})} if job.get("cloud") else _environment()
        if not _probe(command, folder, app, env):
            raise Unchecked
        group = dict(creationflags=sp.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else dict(start_new_session=True)
        with sp.Popen([*exe, *app.argv(command, **options)], cwd=app.workspace, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE,
                      encoding="utf-8", errors="replace", env=env, **group) as proc:
            try:
                yield proc
            finally:
                if proc.poll() is None:
                    stop(proc)


def stop(proc):
    if os.name == "nt":
        from .shell import _stop
        _stop(proc)
    elif proc.poll() is None:
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def _run(folder, job, app, exe):
    try:
        with process(folder, job, app, exe, _ask) as proc:
            return _watch(proc, folder, job, app)
    except (Unchecked, json.JSONDecodeError, KeyError, TypeError, AttributeError):
        return UNCHECKED


def _git(path, *args, data=None, **env):
    result = sp.run(["git", "-c", "core.quotePath=false", *args], cwd=path, input=data,
                    capture_output=True, env={**os.environ, **env}, timeout=120)
    if result.returncode:
        # "nothing to commit" comes on the other stream: without it the person sees an empty error
        raise ValueError((result.stderr.strip() or result.stdout.strip()).decode("utf-8", "replace") or f"git {args[0]} failed.")
    return result.stdout


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _check_copy(copy):
    if _linked(copy) or not copy.is_dir():
        raise ValueError("Missing or linked copy.")
    todo = [copy]
    while todo:
        with os.scandir(todo.pop()) as entries:
            for e in entries:
                if e.is_junction() or (e.is_symlink() and not Path(e.path).resolve().is_relative_to(copy)):
                    raise ValueError(f"Link outside the copy: {e.path}")
                if e.is_dir(follow_symlinks=False) and Path(e.path) != copy / ".git":
                    todo.append(e.path)


def _changes(folder, job, keep=False):
    summary, _ = changes(folder, folder / "copy", Path(job["project"]), job["base"], keep=keep)
    print("Leaving out .git, hooks, DELEGATION.md, .claude and .codex.")
    print("\n".join(summary) or "No changes.")
    return summary


def changes(folder, copy, project, base, *, keep=False, preview=0, index=None, hidden=(), shared=None):
    _check_copy(copy)
    # Use a fresh index and the project's objects. Do not run Git with the clone's config or hooks.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        objects = _git(project, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
        _git(tmp, "init", "--bare", "-q")
        env = dict(GIT_DIR=tmp, GIT_WORK_TREE=str(copy), GIT_ALTERNATE_OBJECT_DIRECTORIES=objects)
        _git(copy, "read-tree", base, **env)
        omitted = [":(exclude,literal)" + p.relative_to(copy).as_posix()
                   for p in map(Path, hidden) if p.is_relative_to(copy)]
        selected = []
        if shared is not None and not any(copy.is_relative_to(p) for p in shared):
            selected = [":(literal)" + p.relative_to(copy).as_posix() for p in map(Path, shared) if p.is_relative_to(copy)]
            if not selected:
                return [], b""
        _git(copy, "add", "-A", "--", *selected, *omitted, **env)
        # A committed fixture can match .gitignore. Consult the clone index only for names.
        index = index or copy / ".git/index"
        if not _linked(index.parent) and not _linked(index) and index.is_file():
            ignored = _git(copy, "ls-files", "-ciz", "--exclude-standard", "--", *selected, GIT_INDEX_FILE=str(index), **env)
            files = [p for p in ignored.decode().split("\0") if p and (copy / p).is_file()
                     and not any((copy / p).is_relative_to(h) for h in hidden)]
            if files:
                _git(copy, "--literal-pathspecs", "add", "-f", "--", *files, **env)
        diff = ["diff", "--cached", "--no-renames", "--no-ext-diff", "--no-textconv", base]
        raw = _git(copy, *diff, "--raw", "-z", **env).decode().split("\0")
        exclude, summary = [], []
        hooks = Path(_git(project, "rev-parse", "--path-format=absolute", "--git-path", "hooks").decode().strip())
        for info, name in zip(raw[::2], raw[1::2]):
            path = Path(name)
            if (any(p.casefold() in PROTECTED for p in path.parts) or info.split()[1] in ("120000", "160000")
                    or any((copy / path).is_relative_to(h) for h in hidden)
                    or (project / path).is_relative_to(hooks)):
                exclude.append(":(exclude,literal)" + name)
                summary.append(f"left out {name}")
                continue
            if any(_linked(root / part) for root in (project, copy) for part in (*path.parents, path)):
                raise ValueError(f"Cannot keep a path through a link: {name}")
            summary.append(f"{info[-1]} {name}")
        patch = b""
        if preview:
            output = Path(tmp) / "preview.patch"
            _git(copy, *diff, f"--output={output}", "--", *exclude, **env)
            with output.open("rb") as stream:
                patch = stream.read(preview + 1)
        if keep and len(summary) > len(exclude):
            patch = _git(copy, *diff, "--binary", "--", *exclude, **env)
            _git(project, "apply", "--check", data=patch)
            _git(project, "apply", "--whitespace=nowarn", data=patch)
        return summary, patch


def _save(folder, job):
    from .state import _atomic_write
    _atomic_write(str(folder / "job.json"), json.dumps(job, indent=2))
    print(folder.name, job["state"], flush=True)


def rules_file(project, home):
    rules = project / "DELEGATION.md"
    if not rules.exists():
        rules = home / "DELEGATION.md"
    if not rules.is_file() or _linked(rules):
        raise ValueError("A regular DELEGATION.md is required in the project or VaultOne home.")
    return str(rules)


def _start(root, project, task, name):
    try:
        project = Path(_git(project, "rev-parse", "--show-toplevel").decode().strip())
        base = _git(project, "rev-parse", "--verify", "HEAD").decode().strip()
    except ValueError:
        raise ValueError("This folder needs a Git project with a commit.") from None
    exe = {"codex": _codex, "claude": _claude}[name]()
    rules = rules_file(project, root.parent)
    if _git(project, "status", "--porcelain", "--untracked-files=normal"):
        print("The helper will not see uncommitted work in this project.")
    folder = root / uuid.uuid4().hex[:12]
    (folder / "checks").mkdir(parents=True)
    (folder / "questions").mkdir()
    (folder / "steps.jsonl").touch()
    copy = folder / "copy"
    job = dict(app=name, task=task, project=str(project), rules=str(rules), base=base, state="running", started=time.time(), tokens={}, final="")
    with file_lock(str(folder / "lock")):
        return _work(folder, job, project, copy, exe)


def _work(folder, job, project, copy, exe):
    _save(folder, job)
    try:
        _git(project, "clone", "--no-hardlinks", "--single-branch", "--no-tags", "-q", "--", str(project), str(copy))
        _git(copy, "remote", "remove", "origin")
        if _git(copy, "rev-parse", "HEAD").decode().strip() != job["base"]:
            raise ValueError("Project HEAD changed during clone.")
        _check_copy(copy)
        job["state"] = _run(folder, job, APPS[job["app"]](folder), exe)
        if job["state"] == "done":
            job["changes"] = _changes(folder, job)
    except KeyboardInterrupt:
        job["state"] = "stopped"
    except Exception:
        job["state"] = "failed"
        raise
    finally:
        job["ended"] = time.time()
        _save(folder, job)
    return int(job["state"] != "done")


def _gone(folder):
    """Its program was ended or the PC went off: such a job said "running" for ever and its copy could not be thrown away (12-31)."""
    try:
        with file_lock(str(folder / "lock"), timeout=0):
            return True
    except TimeoutError:
        return False


def _retry(function, path, exc):
    if not isinstance(exc, PermissionError) or _linked(Path(path)):
        raise exc
    os.chmod(path, 0o600)
    function(path)


def main(home, project, action, ident, app="codex"):
    root = home / "helpers"
    try:
        if not ident and action not in ("keep", "drop", "show", "list"):
            return _start(root, project, action, app)
        listing = action == "list" and not ident
        if not listing and (action not in ("keep", "show", "drop") or not re.fullmatch("[a-f0-9]{12}", ident or "")):
            raise ValueError("Use helper list, show ID, keep ID or drop ID.")
        for folder in sorted(root.glob("*")) if listing else [root / ident]:
            if _linked(folder):
                raise ValueError("Linked helper folder.")
            job = json.loads((folder / "job.json").read_bytes())
            if job["state"] == "running" and _gone(folder):
                job["state"] = "stopped"
            print(folder.name, job.get("app", "codex"), job["state"], job["project"], job["task"])
            if action == "show":
                for line in (folder / "steps.jsonl").read_bytes().splitlines():
                    event = json.loads(line)
                    if event["type"] == "item.started" and job["state"] not in ("stopped", UNCHECKED):
                        continue
                    if text := _line(event):
                        print(" ".join(text.split()))
                print(job["tokens"], *job.get("changes", []), sep="\n")
            elif action == "keep" and job["state"] == "done":
                job["changes"] = _changes(folder, job, keep=True)
                job["state"] = "kept"
                _save(folder, job)
            elif action == "drop" and job["state"] not in ("running", "dropped") and not _linked(folder / "copy"):
                shutil.rmtree(folder / "copy", onexc=_retry)
                job["state"] = "dropped"
                _save(folder, job)
            elif not listing:
                raise ValueError(f"Cannot {action} this job.")
        return 0
    except (OSError, ValueError, KeyError, TypeError, sp.SubprocessError) as exc:
        print(str(exc))
        return 1
