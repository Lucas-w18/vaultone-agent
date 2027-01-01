"""One persistent CLI chat turn, translated into the loop's messages and events."""
import base64
import contextlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path

from . import helper, wall
from .checkpoints import checkpoint
from .helper_apps import APPS, PNG, Unchecked, _plain
from .models.types import ToolCall

UNKNOWN = re.compile(r"(?:no (?:saved |previous )?(?:conversation|session|thread) (?:found|with)|"
                     r"(?:unknown|cannot find|could not find|failed to find) (?:conversation|session|thread)|"
                     r"(?:thread|session|conversation).{0,100}(?:not found|does not exist|unknown))", re.I)
LIMIT = re.compile(r"limit|quota|too many requests", re.I)
RESTARTED = "The app no longer knows this conversation. Starting a new one."
NAMES = {"powershell": "bash", "command_execution": "bash", "edit": "edit_file", "file_change": "edit_file",
         "apply_patch": "edit_file", "read": "read_file", "write": "write_file",
         "websearch": "web_search", "webfetch": "web_fetch"}


def call(tool, given, ident=None):
    name = NAMES.get(tool.lower(), tool.lower())
    args = dict(given)
    if "file_path" in args:
        args["path"] = args.pop("file_path")
    return ToolCall(name, args, ident).as_dict() if ident else ToolCall(name, args).as_dict()


_saving = threading.Lock()


def save(session, **changes):
    with _saving:                               # a switch and a running turn both write: neither may lose the other's
        chat = dict(session.cloud, **changes)
        session._write({"type": "cloud", "cloud": chat})
        session.cloud = chat


def claude_limits(info):
    windows = info.get("unifiedWindows") or {}
    return [dict(name=name, used=windows[key]["utilization"], resets=windows[key]["resetsAt"])
            for key, name in (("five_hour", "5 hours"), ("seven_day", "Week")) if {"utilization", "resetsAt"} <= set(windows.get(key) or {})]


def codex_limits(ident):
    """`codex exec` keeps its limits out of what it prints, and writes them into its own record of this chat."""
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    for path in sorted(root.glob(f"*/*/*/rollout-*{ident}.jsonl"), reverse=True)[:1]:
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 200_000))
            lines = [x for x in f.read().splitlines() if b'"rate_limits":{' in x]
        if lines:
            with contextlib.suppress(ValueError, KeyError, TypeError):
                rows = json.loads(lines[-1])["payload"]["rate_limits"]
                return [dict(name="5 hours" if r["window_minutes"] <= 300 else "Week", used=r["used_percent"] / 100, resets=r["resets_at"])
                        for r in (rows["primary"], rows["secondary"]) if r]
    return []


class Turn:
    def __init__(self, session, emit, lock=None):
        self.session, self.emit = session, emit
        self.lock = lock or contextlib.nullcontext()
        self.chat = session.cloud                 # save replaces this dict when a switch changes mid-turn
        self.stopped = threading.Event()
        self.proc = None
        self.calls = {}
        self.step = 1
        self.text = self.error = self.pending = ""
        self.usage = {}
        self.complete = False
        self.limits = []
        self.images = []                          # base64, as the phone sent them

    def stop(self):
        self.stopped.set()
        if self.proc and self.proc.poll() is None:
            helper.stop(self.proc)

    def message(self, role, content, **more):
        msg = dict(role=role, content=content, **more)
        self.session._write({"type": "message", "message": msg})
        self.session.messages.append(msg)

    def say(self, text="", calls=None):
        # A reconnect takes the transcript and event cursor together under this lock.
        with self.lock:
            self.message("assistant", text, **({"tool_calls": calls} if calls else {}))
            self.emit("assistant", dict(text=text, thinking="", calls=calls or [], usage=self.usage))

    def flush(self):
        if self.pending:
            self.text, self.pending = self.pending, ""
            self.say(self.text)

    def warn(self, key, text):
        if not self.session.cloud.get(key):
            self.say(text)
            save(self.session, **{key: True})

    def observe(self, raw):
        kind = raw["type"]
        if kind in ("thread.started", "system", "result"):
            ident = raw.get("thread_id") or raw.get("session_id")
            if ident and ident != self.session.cloud.get("resume") and not raw.get("is_error"):
                if not re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,127}", ident):
                    raise Unchecked
                if self.session.cloud.get("resume"):
                    self.say(RESTARTED)
                save(self.session, resume=ident)
        if kind == "stream_event":
            words = raw.get("event", {}).get("delta", {}).get("text")
            if words and not raw.get("parent_tool_use_id"):
                self.pending += words
                self.emit("delta", {"text": words})
            return
        if kind == "rate_limit_event":
            self.limits = claude_limits(raw.get("rate_limit_info") or {}) or self.limits
        if raw.get("usage"):
            self.usage = raw["usage"]
        if kind == "stderr" and (UNKNOWN.search(raw["message"]) or LIMIT.search(raw["message"])):
            self.error = raw["message"]

    def tool(self, event, item):
        kind, check = item["type"], event.get("check", {})
        ident = item.get("id")
        if ident not in self.calls:
            if kind == "tool_use":
                action = call(item["name"], item["input"], ident)
            elif kind == "command_execution":
                action = call(kind, {"command": _plain(item["command"])}, ident)
            elif kind == "file_change":
                action = call(kind, {"path": ", ".join(c["path"] for c in item["changes"])}, ident)
            else:
                action = call(check["tool"], check["input"], ident)
            self.calls[ident] = action, check
            self.say(calls=[action])
        if kind == "tool_use" or event["type"] == "item.started":
            return
        action, start = self.calls.pop(ident)
        decision = (check or start)["decision"]
        failed = bool(item.get("is_error") or item.get("exit_code") or item.get("status") == "failed")
        content = item.get("aggregated_output", item.get("output", item.get("message", "")))
        if kind == "refused":
            failed = True
        data = dict(call=action, decision=decision, content=str(content), is_error=failed)
        self.message("tool", data["content"], name=action["name"], tool_call_id=action["id"],
                     is_error=failed, decision=decision, display=data["content"] if failed else "")
        self.emit("tool", data)
        self.step += 1
        self.emit("thinking", {"step": self.step})

    def photos(self, folder):
        paths = []
        for n, image in enumerate(self.images):
            raw = base64.b64decode(image)
            paths.append(folder / f"photo-{n}{'.png' if raw.startswith(PNG) else '.jpg'}")
            paths[-1].write_bytes(raw)
        return paths

    def watch(self, proc, app, text):
        with proc.stdin:
            proc.stdin.write(app.say(text, self.images))
        for event, item in helper._steps(proc, app, self.observe):
            kind = item["type"]
            if kind == "agent_message":
                self.pending = ""
                self.text = item["text"]
                self.say(self.text)
            elif kind == "turn.completed":
                self.complete = True
                self.usage = event.get("usage", {})
            elif kind in ("turn.failed", "error"):
                error = item.get("error") or item
                self.error = str(error.get("message", error) if isinstance(error, dict) else error)
            elif kind not in ("reasoning", "todo_list"):
                self.tool(event, item)
        if app.active or self.calls:
            raise Unchecked
        if proc.wait() or not self.complete:
            raise ValueError(self.error or self.text or f"{app.name} exited before finishing.")

    def attempt(self, home, apps, text, ask, resume, policy):
        chat, name = self.chat, self.session.model
        if policy["git"]:
            self.warn("git_notice", "This folder has hidden files. Git history is hidden too.")
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            folder = Path(tmp)
            (folder / "checks").mkdir()
            (folder / "questions").mkdir()
            app = APPS[name](folder, Path(chat["cwd"]))
            options = dict(resume=resume, brain=chat.get("brain", ""), photos=self.photos(folder))
            if name == "codex":
                options["settings"] = [*wall.settings(policy, home), *wall.codex_docs(policy)]
            else:
                (folder / "instructions.md").write_text(wall.instructions(policy), encoding="utf-8")
                policy["sandbox"] = wall.sandbox(apps.get("codex"), policy, home, folder)
                if not policy["sandbox"]:
                    self.warn("sandbox_notice", "Command sandbox unavailable. Claude will ask before every command, which can access files outside this folder.")
            (folder / "room.json").write_text(json.dumps(policy), encoding="utf-8")
            job = dict(rules=helper.rules_file(Path(chat["folder"]), home), app=name, cloud=True)
            if self.stopped.is_set():
                return
            with helper.process(folder, job, app, [apps[name]], ask, **options) as proc:
                self.proc = proc
                if not self.stopped.is_set():
                    self.watch(proc, app, text)

    def start(self, home, apps, text, ask):
        policy = wall.room(home, self.chat)
        if self.stopped.is_set():
            return
        if self.session.model not in apps:
            raise ValueError(f"Install {self.session.model} and sign in first.")
        resume = self.session.cloud.get("resume", "")
        try:
            self.attempt(home, apps, text, ask, resume, policy)
        except ValueError:
            # Replaying after a tool ran could perform the same edit twice.
            if (not resume or self.step > 1 or self.text or self.pending or self.stopped.is_set()
                    or not UNKNOWN.search(self.error) or LIMIT.search(self.error)):
                raise
            save(self.session, resume="")
            self.say(RESTARTED)
            self.error = ""
            self.attempt(home, apps, text, ask, "", policy)

    def run(self, home, apps, text, ask):
        self.emit("thinking", {"step": 1})
        cwd = Path(self.session.cloud["cwd"])
        files = checkpoint(str(cwd), str(home), text) if cwd.resolve() == cwd else ""
        self.session.points.append((text, files))
        self.session._write(dict(type="files", sha=files))
        self.message("user", text)
        self.session.turns += 1
        stop, reason = "done", ""
        try:
            self.start(home, apps, text, ask)
        except Exception as exc:
            reason = helper.UNCHECKED if isinstance(exc, (Unchecked, json.JSONDecodeError, KeyError, TypeError)) else str(exc)
            stop = "error"
        self.flush()
        if self.session.model == "codex" and (ident := self.session.cloud.get("resume")):
            with contextlib.suppress(OSError):
                self.limits = codex_limits(ident)
        if self.stopped.is_set():
            stop, reason = "stopped", "Stopped."
        if stop in ("error", "stopped") and reason != self.text:
            self.say(reason)
        return dict(stop=stop, reason=reason, text=self.text, usage=self.usage)
