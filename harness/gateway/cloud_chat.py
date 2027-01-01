"""Phone controls, per-chat queue and project worktrees for installed coding apps."""
import contextlib
import os
import subprocess
import threading
import uuid
from pathlib import Path

from .. import cloud, helper, wall
from ..checkpoints import Checkpoints
from ..helper_apps import APPS, program
from ..models.types import ToolCall
from ..sessions import Session
from . import core

DIFF_BYTES = 256_000
FIELDS = ("folder", "copy", "see", "hide", "permission", "talk", "brain")
LABELS = {"claude": "Claude", "codex": "Codex"}


def installed():
    return {name: exe for name in APPS if (exe := program(name))}


def models(apps):
    return [dict(name=name, model=LABELS[name], provider="cloud", default=False, mode="agent")
            for name in apps]


@contextlib.contextmanager
def errors():
    try:
        yield
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise core.GatewayError(str(exc)[:500]) from None


def projects(gw):
    with errors():
        blocked = wall.private(Path(gw.project.home))
        paths = {}
        for row in Session.list(gw.project.sessions_dir):
            if row.get("folder") and (path := Path(row["folder"])).is_dir() and wall.selectable(path.resolve(), blocked):
                paths[path] = row["updated"]
        recent = sorted(paths, key=paths.get, reverse=True)
        for parent in dict.fromkeys(p.parent for p in recent):
            with contextlib.suppress(OSError):
                for path in parent.iterdir():
                    if (path not in paths and not helper._linked(path) and wall.selectable(path, blocked)
                            and (path / ".git").exists()):
                        recent.append(path)
        return {"projects": [{"name": p.name, "path": str(p)} for p in recent]}


def folders(gw, where):
    """One folder's names, to pick a project or to tick what a chat may see. Private places are left out: they can't be ticked."""
    with errors():
        blocked = wall.private(Path(gw.project.home))
        if not where:
            starts = [Path.home(), *(Path(p) for p in os.listdrives())] if os.name == "nt" else [Path.home()]
            return {"path": "", "up": None, "folders": [dict(name=str(p), path=str(p), git=False) for p in starts], "files": []}
        path = Path(where)
        if not path.is_absolute() or path.resolve() != path or wall._under(path, blocked) or not path.is_dir():
            raise ValueError("That folder can't be opened here.")
        rows = [p for p in sorted(path.iterdir(), key=lambda p: p.name.casefold())
                if not p.name.startswith((".", "$")) and not helper._linked(p) and not wall._under(p, blocked)]
        dirs = [dict(name=p.name, path=str(p), git=(p / ".git").exists()) for p in rows if p.is_dir()]
        return {"path": str(path), "up": str(path.parent) if path.parent != path else "", "folders": dirs[:500],
                "files": [dict(name=p.name, path=str(p)) for p in rows if p.is_file()][:500]}


def _git(project, *args):
    return helper._git(project, *args).decode().strip()


def create(gw, model, form):
    with errors():
        home = Path(gw.project.home)
        folder = form.get("folder")
        if not isinstance(folder, str) or not Path(folder).is_absolute() or type(form.get("copy", False)) is not bool:
            raise ValueError("Choose a full project path and a boolean copy setting.")
        project = Path(folder).resolve()
        chat = dict(folder=str(project), cwd=str(project), copy=form.get("copy", False),
                    see=form.get("see", [str(project)]), hide=form.get("hide", []),
                    permission=form.get("permission", "edits"), talk=form.get("talk", False), brain=form.get("brain", ""))
        wall.validate(home, chat)
        if chat["copy"]:
            if not (project / ".git").exists():
                raise ValueError("A copy needs a Git project root with a commit.")
            ident = uuid.uuid4().hex[:12]
            cwd = home / "worktrees" / ident
            if cwd.resolve() != cwd:
                raise ValueError("Linked worktree location.")
            base = _git(project, "rev-parse", "--verify", "HEAD")
            branch = "vaultone/" + ident
            _git(project, "worktree", "add", "-q", "-b", branch, str(cwd), base)
            index = _git(cwd, "rev-parse", "--path-format=absolute", "--git-path", "index")
            chat.update(cwd=str(cwd), branch=branch, base=base, index=index)
        return Session.create(gw.project.sessions_dir, model, "", cloud=chat)


def _changes(home, session, keep):
    chat = session.cloud
    cwd, project = Path(chat["cwd"]), Path(chat["folder"])
    policy = wall.room(home, chat)
    if chat["copy"]:
        base = chat["base"]
    elif (project / ".git").exists():
        base = _git(project, "rev-parse", "--verify", "HEAD")
    elif session.points and session.points[-1][1]:
        project = Path(Checkpoints(str(cwd), str(home)).store)
        base = session.points[-1][1]
    else:
        return dict(files=[], diff="", truncated=False)
    summary, patch = helper.changes(home, cwd, project, base, keep=keep, preview=0 if keep else DIFF_BYTES,
                                    index=Path(chat["index"]) if chat.get("index") else None,
                                    hidden=policy["hide"])
    if keep:
        cloud.save(session, kept=True)
        return {"ok": True, "files": summary}
    return dict(files=summary, diff=patch[:DIFF_BYTES].decode("utf-8", "replace"), truncated=len(patch) > DIFF_BYTES)


def _drop(session):
    chat = session.cloud
    project, cwd = Path(chat["folder"]), Path(chat["cwd"])
    if cwd.resolve() != cwd or project.resolve() != project:
        raise ValueError("Linked project or worktree.")
    _git(project, "worktree", "remove", "--force", str(cwd))
    cloud.save(session, dropped=True)
    _git(project, "branch", "-D", chat["branch"])
    return {"ok": True}


def action(gw, sid, name, form=None):
    live = gw.get(sid)
    if not live.cloud:
        raise core.GatewayError("This is not a cloud chat.")
    if name == "stop":
        return live.cloud.stop()
    if name in ("permission", "brain"):
        switch(live, None, None, **{name: (form or {}).get(name)})
        return live.cloud.view()
    with errors(), live.cloud.control():
        s, home = live.session, Path(gw.project.home)
        if name in ("keep", "drop") and not s.cloud["copy"]:
            raise core.GatewayError("This chat has no copy.")
        if name == "drop":
            return _drop(s)
        if name == "changes":
            return _changes(home, s, False)
        live.cloud.writable()
        if name == "keep":
            return _changes(home, s, True)
        if name == "undo":
            wall.room(home, s.cloud)
            live.emit("info", {"text": Checkpoints(s.cloud["cwd"], str(home)).undo()})
            return {"started": False}
        chat = {**s.cloud, name: form.get(name)}
        wall.validate(home, chat)
        cloud.save(s, **{name: chat[name]})
        return live.cloud.view()


def switch(live, kind, said, **changes):
    """The switches behind a name. What runs started with its own rules, so a switch is never refused and counts from the next message."""
    with errors():
        live.cloud.writable()
        wall.validate(Path(live.cloud.gw.project.home), {**live.session.cloud, **changes})
        cloud.save(live.session, **changes)
    if kind:
        live.emit(kind, said)
    if live.cloud.turn:
        live.emit("info", {"text": "That counts from your next message."})


class Chat:
    def __init__(self, gw, live):
        self.gw, self.live = gw, live
        self.queue = []
        self.turn = None
        self.lock = threading.Lock()

    def view(self):
        chat = self.live.session.cloud
        return {"cloud": {k: chat[k] for k in (*FIELDS, "cwd", "branch", "kept", "dropped") if k in chat},
                "queued": [text for text, _ in self.queue]}

    def writable(self):
        if self.live.session.cloud.get("kept"):
            raise core.GatewayError("Changes already kept. Start a new chat.", 409)

    @contextlib.contextmanager
    def control(self):
        if not self.lock.acquire(blocking=False):
            raise core.GatewayError("This chat is busy.", 409)
        try:
            if self.live.session.cloud.get("dropped"):
                raise core.GatewayError("This copy was dropped.", 409)
            yield
        finally:
            self.lock.release()

    def stop(self, *, shutdown=False):
        with self.gw._lock:
            if shutdown:
                for _, done in self.queue:
                    done.set()
                self.queue.clear()
            turn = self.turn
            if turn:
                turn.stopped.set()
                for p in self.gw._pending.values():
                    if p.sid == self.live.session.id:
                        p.event.set()
        if turn:
            turn.stop()
        return {"ok": True}

    def ask(self, question):
        tool, target = question["tool"], question["target"]
        field = {"bash": "command", "powershell": "command", "webfetch": "url", "websearch": "query"}.get(tool.lower(), "path")
        action = cloud.call(tool, {field: target})
        answer = self.gw._ask(self.live, ToolCall(**action), question["reason"])
        return "y" if answer else "n " + answer.words

    def send(self, text, wait):
        s = self.live.session
        if text in ("/undo", "/stop"):
            return action(self.gw, s.id, text[1:])
        if text == "/new":
            new = self.gw.create(s.model, "agent", **{k: s.cloud[k] for k in FIELDS})
            return {"started": False, "id": new.session.id}
        if text.startswith("/"):
            raise core.GatewayError("Cloud commands are /undo, /new and /stop.")
        done = threading.Event()
        with self.gw._lock:
            queued = self.live.working
            if queued:
                self.queue.append((text, done))
                self.live.emit("queued", {"text": text, "position": len(self.queue)})
            else:
                self.writable()
                if s.cloud.get("dropped") or not self.lock.acquire(blocking=False):
                    raise core.GatewayError("Copy dropped or chat busy.", 409)
                self.start(text)
                threading.Thread(target=self.drain, args=(text, done), daemon=True, name=f"cloud-{s.id}").start()
        if wait:
            done.wait()
        return {"started": not queued, "queued": queued}

    def start(self, text):
        live = self.live
        self.turn = cloud.Turn(live.session, lambda k, d: self.gw._event(live, k, d))
        live.working, live.queued = True, (len(live.session.messages), text)
        live.emit("user", {"text": text})

    def drain(self, text, done):
        while True:
            try:
                result = self.turn.run(Path(self.gw.project.home), self.gw.apps, text, self.ask)
            except Exception as exc:
                result = dict(stop="error", reason=str(exc), text="")
                self.live.emit("error", {"error": str(exc)})
            with self.gw._lock:
                self.gw._finish(self.live, result)
                if not self.queue:
                    self.turn = None
                    self.lock.release()
                    done.set()
                    return
                done.set()
                text, done = self.queue.pop(0)
                self.start(text)
