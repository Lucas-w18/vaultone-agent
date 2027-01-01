"""Phone controls, per-chat queue and project worktrees for installed coding apps."""
import contextlib
import json
import os
import subprocess
import threading
import uuid
from pathlib import Path

from .. import acp_client, cloud, helper, notify, wall
from ..agents import clock_time
from ..checkpoints import Checkpoints
from ..helper_apps import APPS, program
from ..instructions import read_text
from ..models.types import ToolCall
from ..scheduler import DAY, Job
from ..sessions import Session
from ..state import _atomic_write
from . import core, ship

DIFF_BYTES = 256_000
FIELDS = ("folder", "copy", "see", "hide", "permission", "talk", "brain", "pair")
LABELS = {"claude": "Claude", "codex": "Codex"}


def installed():
    return {name: exe for name in APPS if (exe := program(name))}


def apps(gw, form=None):
    """Other coding agents this computer has. With {"id"} one joins the chats, with "remove" it leaves them; nothing is installed or deleted."""
    if form:
        key = form.get("id")
        if not isinstance(key, str) or key in APPS or form.get("remove") and not gw.apps.get(key):
            raise core.GatewayError("no such agent", 404)
        with gw._lock, errors():
            home = Path(gw.project.home)
            acp_client.change(home, gw.apps, gw.registry.models, key, bool(form.get("remove")))
            fresh = {name: app for name, app in gw.apps.items() if name in APPS}
            gw.acp_warnings = acp_client.register(home, fresh, gw.registry.models)
            gw.apps = fresh                      # a new one: others may be going through the old one right now
    return {"found": [dict(id=key, name=entry["name"]) for key, entry in acp_client.found(gw.apps, gw.registry.models).items()]}


def label(apps, name):
    return LABELS[name] if name in APPS else apps.get(name, {}).get("name", name)


def models(apps):
    return [dict(name=name, model=label(apps, name), provider="cloud", default=False, mode="agent")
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
                paths[path] = max(paths.get(path, 0), row["updated"])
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


def _head(project):
    """The last commit; "" in a project that has none yet."""
    try:
        return _git(project, "rev-parse", "--verify", "HEAD")
    except ValueError:
        return ""


def create(gw, model, form):
    with errors():
        home = Path(gw.project.home)
        folder = form.get("folder")
        if not isinstance(folder, str) or not Path(folder).is_absolute() or type(form.get("copy", False)) is not bool:
            raise ValueError("Choose a full project path and a boolean copy setting.")
        project = Path(folder).resolve()
        chat = dict(folder=str(project), cwd=str(project), copy=form.get("copy", False),
                    see=form.get("see", [str(project)]), hide=form.get("hide", []),
                    permission=form.get("permission", "edits"), talk=form.get("talk", False), brain=form.get("brain", ""), pair=form.get("pair", ""))
        if model not in APPS:
            chat["acp"] = True
        wall.validate(home, chat)
        if chat["copy"]:
            if not (project / ".git").exists() or not (base := _head(project)):
                raise ValueError("A copy needs a Git project root with a commit.")
            ident = uuid.uuid4().hex[:12]
            cwd = home / "worktrees" / ident
            if cwd.resolve() != cwd:
                raise ValueError("Linked worktree location.")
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
        base = _head(project) or helper._git(project, "hash-object", "-t", "tree", "--stdin", data=b"").decode().strip()     # before the first commit: all is new
    elif session.points and session.points[-1][1]:
        project = Path(Checkpoints(str(cwd), str(home)).store)
        base = session.points[-1][1]
    else:
        return dict(files=[], diff="", truncated=False)
    summary, patch = helper.changes(home, cwd, project, base, keep=keep, preview=0 if keep else DIFF_BYTES,
                                    index=Path(chat["index"]) if chat.get("index") else None,
                                    hidden=policy["hide"], shared=policy["see"])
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
    if name == "repeat":
        return repeat(gw, live, form or {})
    if name in ("permission", "brain", "pair"):
        switch(live, None, None, **{name: (form or {}).get(name)})
        return live.cloud.view()
    s, home = live.session, Path(gw.project.home)
    if name == "changes" and not s.cloud.get("dropped"):       # it only reads: you can watch the files change while it works
        with errors():
            return {**_changes(home, s, False), **ship.about(s.cloud["cwd"])}
    with errors(), live.cloud.control():
        if name in ("keep", "drop") and not s.cloud["copy"]:
            raise core.GatewayError("This chat has no copy.")
        if name == "drop":
            return _drop(s)
        if name == "feedback":
            return ship.feedback(s.cloud["cwd"])
        live.cloud.writable()
        if name in ("commit", "pr"):
            if not (Path(s.cloud["cwd"]) / ".git").exists():
                raise core.GatewayError("This folder is not a Git project.")
            allowed = ship.names(_changes(home, s, False)["files"])
            args = s.cloud["cwd"], form.get("message"), form.get("files"), allowed
            return ship.commit(*args) if name == "commit" else ship.pull_request(*args, base=s.cloud.get("base"))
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


def repeats(gw):
    try:
        rows = json.loads(read_text(Path(gw.project.home) / "cloud_repeats.json"))
    except (OSError, ValueError):
        return {}
    good = {}
    if isinstance(rows, dict):
        for sid, row in rows.items():
            if isinstance(row, dict) and isinstance(row.get("text"), str) and row["text"].strip():
                with contextlib.suppress(ValueError):
                    if at := clock_time(row):
                        good[sid] = dict(at=at, text=row["text"])
    return good


def repeat(gw, live, form):
    """One message this chat gets every day at a time; without a time it stops."""
    sid = live.session.id
    if form:
        if not form.get("at"):
            raise core.GatewayError("Choose a time for the daily message.")
        if not gw.scheduler:
            raise core.GatewayError("This needs the schedule of `vaultone serve`.")
        if not isinstance(form.get("text"), str) or not form["text"].strip():
            raise core.GatewayError("Say what it should do.")
        with errors():
            row = dict(at=clock_time({"at": form["at"]}), text=form["text"].strip())
    with gw._lock:
        rows = repeats(gw)
        if form:
            rows[sid] = row
        else:
            rows.pop(sid, None)
        _atomic_write(str(Path(gw.project.home) / "cloud_repeats.json"), json.dumps(rows))
    if sid in rows:
        gw.scheduler.from_now(f"chat {sid}")
    return live.cloud.view()


def jobs(gw):
    """For the gateway's own schedule. A job only hands the message over: an app that works for an hour keeps nobody else waiting."""
    def run(sid, row):
        if repeats(gw).get(sid) != row:            # stopped or edited while another job ran
            return "schedule changed"
        gw.send(gw.get(sid), row["text"])
        return "sent"
    return [Job(f"chat {sid}", DAY, lambda sid=sid, row=row: run(sid, row), at=row["at"], details=row["text"])
            for sid, row in repeats(gw).items() if gw._session_path(sid)]


def tasks(gw, where):
    """Open issues and pull requests of a project, to start a chat from."""
    with errors():
        path = Path(where)
        if not path.is_absolute() or not wall.selectable(path.resolve(), wall.private(Path(gw.project.home))) or not path.is_dir():
            raise ValueError("That folder can't be opened here.")
        return ship.tasks(path)


def limits(gw):
    """What each subscription had left when it was last used: {app: [{name, used, resets}]}. The apps say it; nobody is asked."""
    try:
        rows = json.loads(read_text(Path(gw.project.home) / "cloud_limits.json"))
        return rows if isinstance(rows, dict) else {}
    except (OSError, ValueError):
        return {}


def save_limits(gw, name, rows):
    _atomic_write(str(Path(gw.project.home) / "cloud_limits.json"), json.dumps({**limits(gw), name: rows}))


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
                "queued": [text for text, *_ in self.queue], "repeat": repeats(self.gw).get(self.live.session.id)}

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
                for _, done, _ in self.queue:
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

    def tell(self, title, text):
        if not self.live.listeners():               # nobody has the chat open: the phone hears of it
            name = label(self.gw.apps, self.live.session.model)
            threading.Thread(target=notify.send, args=(self.gw.project.home, f"{name} {title}", text[:300]), daemon=True).start()

    def ask(self, question):
        tool, target = question["tool"], question["target"]
        field = {"bash": "command", "powershell": "command", "webfetch": "url", "websearch": "query"}.get(tool.lower(), "path")
        action = cloud.call(tool, {field: target, **question.get("edit", {})})
        self.tell("needs your OK", f"{question['target']}\n{question['reason']}")
        answer = self.gw._ask(self.live, ToolCall(**action), question["reason"])
        return "y" if answer else "n " + answer.words

    def send(self, text, wait, images=None):
        s = self.live.session
        if text in ("/undo", "/stop"):
            return action(self.gw, s.id, text[1:])
        if text == "/new":
            new = self.gw.create(s.model, "agent", **{k: s.cloud[k] for k in FIELDS if k in s.cloud and k != "pair"})
            return {"started": False, "id": new.session.id}
        if text.startswith("/"):
            raise core.GatewayError("Cloud commands are /undo, /new and /stop.")
        done = threading.Event()
        with self.gw._lock:
            queued = self.live.working
            if queued:
                self.queue.append((text, done, images))
                self.live.emit("queued", {"text": text, "position": len(self.queue)})
            else:
                self.writable()
                if s.cloud.get("dropped") or not self.lock.acquire(blocking=False):
                    raise core.GatewayError("Copy dropped or chat busy.", 409)
                try:
                    threading.Thread(target=self.drain, args=(text, done), daemon=True, name=f"cloud-{s.id}").start()
                except RuntimeError as exc:
                    self.lock.release()
                    raise core.GatewayError(str(exc)) from None
                self.start(text, images)
        if wait:
            done.wait()
        return {"started": not queued, "queued": queued}

    def start(self, text, images=None):
        live = self.live
        turn = acp_client.Turn if live.session.cloud.get("acp") else cloud.Turn
        self.turn = turn(live.session, lambda k, d: self.gw._event(live, k, d), self.gw._lock)
        self.turn.images = images or []
        live.working, live.queued = True, (len(live.session.messages), text)
        live.emit("user", {"text": text, **({"images": len(images)} if images else {})})

    def drain(self, text, done):
        while True:
            with self.gw._lock:                  # send publishes the turn only after the worker starts
                turn = self.turn
            try:
                result = turn.run(Path(self.gw.project.home), self.gw.apps, text, self.ask)
            except Exception as exc:
                result = dict(stop="error", reason=str(exc), text="")
                self.live.emit("error", {"error": str(exc)})
            with self.gw._lock:
                if self.turn.limits:
                    with contextlib.suppress(OSError, ValueError, TypeError):
                        save_limits(self.gw, self.live.session.model, self.turn.limits)
                self.gw._finish(self.live, result)
                if not self.queue:
                    if result["stop"] != "stopped":
                        with contextlib.suppress(OSError, RuntimeError):
                            self.tell("is done" if result["stop"] == "done" else "could not finish", result["text"] or result["reason"])
                    self.turn = None
                    self.lock.release()
                    done.set()
                    return
                done.set()
                text, done, images = self.queue.pop(0)
                self.start(text, images)
