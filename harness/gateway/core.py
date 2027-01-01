"""Gateway core: live sessions, an event log per session, and Ask approvals
that wait for the phone. No HTTP here (see server.py), so it is testable.

Agent mode uses the same Project.dispatcher() as the REPL: every tool call
goes through the delegation gate, built-in Nevers included (DELEGATION.md,
SOUL.md, AGENTS.md, the harness source, model config). The only differences:
- Ask -> an `ask` event with the exact action; the phone approves or denies;
  no answer within APPROVAL_TIMEOUT seconds = deny.
- the gateway's own token file is Never for every tool, reads included.
- Never -> a `notice` event, so blocks are visible on the phone.
Chat mode has no dispatcher at all (see loop.run_chat).

Agents (<home>/agents/*.md) appear in the model list as @name: picking one
sets model, mode, role, workspace, tools and permissions. permissions: auto
(or /auto on) approves every Ask without asking; Nevers still refuse.
"""
from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import secrets
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from delegation import paths as P

from .. import HARNESS_DIR, acp_client, board, digest, gpu, inbox, live, notify
from ..app import Project
from ..checkpoints import checkpoint
from ..goals import Goal
from ..gpu import LongTurn, in_use, model_turn
from ..loop import MODES, mend
from ..models.types import ToolCall
from ..room import Room
from ..scheduler import DAY
from ..sessions import Session
from ..setup import NO_MODEL
from ..state import _atomic_write
from ..teach import Teacher
from ..tools import Dispatcher, No, ToolResult
from . import agent_editor, cloud_chat, dashboard, gesture, roster, rules, studio, terminal

APPROVAL_TIMEOUT = 300.0
SID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
TO_AGENT_RE = re.compile(r"@([A-Za-z0-9][\w-]*)[:,]?\s+(\S.*)", re.S)       # "@agent text" typed in any chat
MAX_EVENTS = 5000
TOOL_CONTENT_CHARS = 2000
TERMINAL_WAIT = 20.0         # seconds a request for terminal output waits for some
RESTART = 75                              # the exit code that asks ops/supervise.ps1 for a start at once, with the new code


class GatewayError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


class GuardedDispatcher(Dispatcher):
    """The normal gated dispatcher, plus: the gateway token is untouchable."""
    secret_path: str = ""

    def _execute(self, call: ToolCall) -> ToolResult:
        if self.secret_path and self._mentions_secret(call.arguments):
            why = "built-in Never: the gateway token is not readable or writable by tools"
            return ToolResult(f"BLOCKED: {why}. Do not retry.", True, "never", why)
        return super()._execute(call)

    def _mentions_secret(self, args) -> bool:
        if not isinstance(args, dict):
            return False
        name = os.path.basename(self.secret_path).casefold()
        key = P.key(self.secret_path)
        for v in args.values():
            if not isinstance(v, str):
                continue
            if name in v.casefold().replace("\\", "/"):
                return True
            try:
                if P.key(P.resolve(v, self.workspace)) == key:
                    return True
            except (OSError, ValueError):
                continue
        return False


@dataclass
class Pending:
    id: str
    sid: str
    expires: float
    action: dict = field(default_factory=dict)     # exactly what will run if approved
    event: threading.Event = field(default_factory=threading.Event)
    approved: bool = False
    words: str = ""                                # with a no: what the person wants instead
    rule: tuple[str, str] | None = None            # what "Always" would write into the owner's rules


class Live:
    """One session as the gateway holds it: transcript + event log."""

    def __init__(self, session: Session, dispatcher: Dispatcher | None):
        self.session = session
        self.dispatcher = dispatcher
        self.cloud: cloud_chat.Chat | None = None
        self.events: list[dict] = []
        self.cond = threading.Condition()
        self.base = 0                         # id of events[0] after trimming
        self.auto = False                     # approve every Ask (agent permissions: auto, or /auto on)
        self.voice = False                    # hands-free turns must always ask, even in auto mode
        self.seen = float("-inf")             # last time a phone was waiting for events
        self.card = None
        self.turn: LongTurn | None = None     # the card of an ordinary answer, which also holds the gateway's one turn
        self.refresh_agent = False
        self.working = False                  # a message in this chat is being answered, or stands in line
        self.published = None                 # local replies reach the session before their event is sent
        self.before = None                    # compaction can shorten the chat before the first event
        self.queued: tuple[int, str] | None = None      # that message, and how long the chat was before it: until its turn comes the session has not got it

    def emit(self, kind: str, data: dict) -> None:
        with self.cond:
            self.events.append({"id": self.base + len(self.events), "kind": kind, "data": data, "ts": time.time()})
            if len(self.events) > MAX_EVENTS:
                drop = len(self.events) - MAX_EVENTS
                self.events, self.base = self.events[drop:], self.base + drop
            self.cond.notify_all()

    def next_id(self) -> int:
        with self.cond:
            return self.base + len(self.events)

    def listeners(self) -> bool:
        return time.monotonic() - self.seen < 45

    def wait_events(self, after: int, timeout: float) -> list[dict]:
        self.seen = time.monotonic()
        with self.cond:
            if self.base + len(self.events) <= after:
                self.cond.wait(timeout)
            self.seen = time.monotonic()
            return list(self.events[max(0, after - self.base):])


class _ChatStudio:
    """The studio queue for a chat: the same checks and the same folder as the buttons under Media."""
    def __init__(self, gw: Gateway):
        self.submit_reel, self.submit_quick, self.list = gw.studio_reel, gw.studio_quick, gw.studio_jobs


class Gateway:
    def __init__(self, project: Project, *, client_factory=None, approval_timeout: float = APPROVAL_TIMEOUT,
                 scheduler=None):
        self.scheduler = scheduler                      # the gateway's own scheduled-agent loop, if running
        self.project = project
        self.registry = project.registry()
        own = self.registry.models.get(self.registry.default)
        self.bare = own is not None and own.model == NO_MODEL      # only the coding apps can answer
        self.apps = cloud_chat.installed().copy()
        self.acp_warnings = acp_client.register(Path(project.home), self.apps, self.registry.models)
        self.skills = project.skills()
        self.agents, self.agent_warnings = project.agents()
        self.approval_timeout = approval_timeout
        self._client_factory = client_factory or (lambda name: self.registry.client(name))
        self._client = None                   # one loaded model at a time
        self._model_lock = threading.RLock()
        self._live: dict[str, Live] = {}
        self._pending: dict[str, Pending] = {}
        self._lock = threading.RLock()
        self.teacher = Teacher() if sys.platform == "win32" else None
        self._busy = threading.Lock()         # one turn at a time
        if scheduler and (own := scheduler.reload):
            scheduler.reload = lambda: [*own(), *cloud_chat.jobs(self)]
        self._restart = False                 # asked for by the main chat after it changed VaultOne's code
        self.studio = studio.Studio(project.home, self._ws)
        self.terminal = terminal.Terminal(project.home)
        self.gesture = gesture.Gesture(self)
        self._resume_goals()

    def _resume_goals(self):
        for folder in self._session_dirs():
            for path in Path(folder).glob("*.goal"):
                p = Goal.read(path)
                if not p or p.state != "running" or p.source != "gateway":
                    continue
                with contextlib.suppress(GatewayError, OSError):
                    live = self.get(path.stem)
                    goal = live.session.goal
                    with goal.lock:
                        if goal.resume("gateway"):
                            self._start_goal(live)

    def _start_goal(self, live):
        live.working = True
        live.emit("goal", {"round": max(1, live.session.goal.p.number)})
        thread = threading.Thread(target=self._goal, args=(live,), daemon=True, name=f"goal-{live.session.id}")
        thread.start()
        return thread

    def _goal(self, live):
        s = live.session
        goal = s.goal

        @contextlib.contextmanager
        def model():
            with LongTurn(self.project.home, who=f"Goal with {s.model}", doing=goal.p.target[:100], on_poll=goal.guard) as card:
                live.card = card
                try:
                    goal.guard()
                    client = self._client_for(self._model_of(s.model))
                    if hasattr(client, "activate"):
                        client.activate()
                    yield card, client
                finally:
                    live.card = None

        def event(kind, data):
            if kind == "goal":
                live.voice = goal.p.voice
                if data["round"] == 1:
                    return
            if kind != "assistant" or data.get("calls"):
                self._event(live, kind, data)

        def finish(text):
            live.emit("assistant", {"text": text})
            self._finish(live, {"stop": "done", "text": text, "goal": goal.p.state})
            if self._restart:
                threading.Thread(target=self._start_again, daemon=True).start()

        proj = self._proj(s.model)
        try:
            goal.work(model, live, proj.home, proj.handoff_path, event, finish, notify_home=self.project.home)
        except Exception as e:  # its last save failed: the chat said "working" until a restart
            if live.working:
                live.emit("error", {"error": f"{type(e).__name__}: {e}"})
                self._finish(live, {"stop": "error", "reason": str(e), "text": ""})

    # ── models / sessions ────────────────────────────────────────────────────
    def models(self) -> list[dict]:
        self.agents, self.agent_warnings = self.project.agents()     # new agent files show up without a restart
        agents = [{"name": "@" + n, "model": a.model or self.registry.default, "provider": "agent",
                   "default": False, "about": a.about(), "mode": a.mode, "permissions": a.permissions, "isolated": a.isolated}
                  for n, a in self.agents.items()]
        return agents + cloud_chat.models(self.apps) + [{"name": n, "model": m.model, "provider": m.provider, "default": n == self.registry.default}
                         for n, m in self.registry.models.items() if m.enabled]

    # ── agent editor (the phone's Agents screen) ─────────────────────────────
    def agent_list(self) -> dict:
        self.agents, self.agent_warnings = self.project.agents()
        models = [n for n, m in self.registry.models.items() if m.enabled]
        # An alias missing from the phone's choices became an empty selection on save.
        used = {a.model for a in self.agents.values()}
        return {"agents": [agent_editor.view(a) for a in self.agents.values()],
                "warnings": self.agent_warnings,
                "models": models + [n for n, target in self.registry.aliases.items() if n in used and target in models],
                "default_model": self.registry.default}

    def save_agent(self, form: dict) -> dict:
        try:
            a = agent_editor.save(self.project, self.registry, form)
        except agent_editor.FormError as e:
            raise GatewayError(str(e)) from None
        with self._lock:
            self.agents, self.agent_warnings = self.project.agents()
            for chat in self._live.values():
                if chat.session.model == "@" + a.name:
                    if chat.working:
                        chat.refresh_agent = True
                    else:
                        self._apply_agent(chat, a, chat.session.mode)
        return agent_editor.view(a)

    def delete_agent(self, name: str) -> dict:
        try:
            agent_editor.delete(self.project, name)
        except agent_editor.FormError as e:
            raise GatewayError(str(e), 404) from None
        self.agents, self.agent_warnings = self.project.agents()
        return {"ok": True}

    MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                   ".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm"}

    def media_file(self, sid: str, rel: str) -> tuple[str, str]:
        """(path, content type) of a generated file in this session's media/ folder; nothing else."""
        live = self.get(sid)
        if live.cloud:
            raise GatewayError("no such media file", 404)
        root = os.path.realpath(os.path.join(live.dispatcher.workspace, "media"))
        path = os.path.realpath(os.path.join(live.dispatcher.workspace, rel))
        ctype = self.MEDIA_TYPES.get(os.path.splitext(path)[1].lower())
        if not ctype or os.path.dirname(path) != root or not os.path.isfile(path):
            raise GatewayError("no such media file", 404)
        return path, ctype

    def delete_session(self, sid: str) -> dict:
        """Deletes the conversation file; the search index drops it on its next refresh."""
        if not isinstance(sid, str) or not SID_RE.match(sid):
            raise GatewayError("bad session id", 404)
        with self._lock:
            if sid in self._live and (self._busy.locked() or self._live[sid].working):
                raise GatewayError("a turn is running; wait for it to finish", 409)
            path = self._session_path(sid)
            if not path:
                raise GatewayError("no such session", 404)
            if (chat := self.get(sid).session.cloud) and chat["copy"] and not chat.get("dropped"):
                raise GatewayError("Drop the worktree before deleting its chat.", 409)
            self._live.pop(sid, None)
            os.remove(path)
            Path(path).with_suffix(".goal").unlink(missing_ok=True)
        return {"ok": True}

    def draft_agent(self, text: str) -> dict:
        if not self._busy.acquire(blocking=False):
            raise GatewayError("the model is busy with a chat; try again when it has answered", 409)
        try:
            with model_turn(self.project.home, who="The agent editor", doing="Filling in an agent", owner=True):
                client = self._client_for(self.registry.resolve(self.registry.default))
                return agent_editor.draft(client, self.registry, text)
        except agent_editor.FormError as e:
            raise GatewayError(str(e)) from None
        finally:
            self._busy.release()

    def _agent(self, name: str):
        return self.agents.get(name[1:]) if name.startswith("@") else None

    def _proj(self, name: str):
        """The project a session runs in: an isolated agent has its own home."""
        return self.project.for_agent(self._agent(name))

    def _skills(self, agent):
        return self.project.for_agent(agent).skills() if agent and agent.isolated else self.skills

    def _session_dirs(self) -> list[str]:
        """Shared sessions first, then each isolated agent's own."""
        return [self.project.sessions_dir] + [self.project.for_agent(a).sessions_dir
                                              for a in self.agents.values() if a.isolated]

    def _session_path(self, sid: str) -> str | None:
        for d in self._session_dirs():
            p = os.path.join(d, sid + ".jsonl")
            if os.path.isfile(p):
                return p
        return None

    def _model_of(self, name: str) -> str:
        """The models.yaml entry a session's model name (or @agent) runs on."""
        a = self._agent(name)
        return self.registry.resolve(a.model if a and a.model else (self.registry.default if a else name))

    def _prompt(self, name: str, mode: str) -> str:
        a = self._agent(name)
        try:
            ctx = self.registry.get(self._model_of(name)).context_length
        except (KeyError, ValueError):
            ctx = None
        return self.project.for_agent(a).system_prompt(self._skills(a), mode, a, ctx) + self._model_block(name) + self._own_code(a, mode)

    def _own_code(self, agent, mode: str) -> str:
        """With full access the main chat may change VaultOne itself; it said it could not touch the app, so it was told where it is (12-30)."""
        if agent is not None or mode != "agent" or not self.project.full_access():
            return ""
        repo = os.path.dirname(HARNESS_DIR)
        return (f"\n\n## Your own code\n\nYou are VaultOne, and with full access you may change it like any program: {repo}. Read its AGENTS.md first and "
                f"the code you change. The app on the phone is harness/gateway/static: a change shows at the next reload. A change in Python needs "
                f"restart_vaultone, after its tests pass ({sys.executable} -m pytest tests/<file> -q). Commit with git. If VaultOne does not start "
                f"with a change, it is put away with git stash and the last version that started comes back.")

    def _model_block(self, name: str) -> str:
        """Tells the model what it actually is, so it never has to guess."""
        try:
            cfg = self.registry.get(self._model_of(name))
        except (KeyError, ValueError):
            return ""
        m = re.search(r"source:\s*([^)]+)\)", cfg.notes or "")
        weights = m.group(1).strip() if m else cfg.model
        where = ({"ollama": "locally on the user's PC through Ollama",
                  "llamacpp": "locally on the user's PC through llama.cpp"}.get(cfg.provider)
                 or f"via {cfg.provider}")
        who = f"the agent {name}" if name.startswith("@") else "this chat"
        return (f"\n\n## Your model\n\nYou are {who}, running on the model entry `{cfg.name}` "
                f"(weights: {weights}), served {where}. If asked which model you are, answer with this.")

    def sessions(self) -> list[dict]:
        limit = 200
        rows = sorted((r for d in self._session_dirs() for r in Session.list(d, newest=limit)),
                      key=lambda r: r.get("updated", 0), reverse=True)[:limit]
        for r in rows:
            r["live"] = r["id"] in self._live
        return rows

    def _check_model(self, model: str) -> str:
        if model not in {m["name"] for m in self.models()}:
            raise GatewayError(f"unknown or disabled model {model!r}")
        return model

    def _check_mode(self, mode: str) -> str:
        if mode not in MODES:
            raise GatewayError(f"mode must be one of {', '.join(MODES)}")
        return mode

    def _dispatcher(self, live_ref: list, agent=None) -> GuardedDispatcher:
        full = agent is None and self.project.full_access()
        d = self.project.for_agent(agent).dispatcher(self._skills(agent), agent=agent, cls=GuardedDispatcher, as_owner=full, everywhere=full)
        d.approve = lambda call, reason: self._approve(live_ref[0], call, reason)
        d.secret_path = self.project.gateway_token_path
        if agent is None or agent.name == gesture.AGENT:
            d.studio = _ChatStudio(self)
        if full:
            d.restart = lambda: setattr(self, "_restart", True)
        return d

    def _wrap(self, session: Session) -> Live:
        if session.cloud:
            live = Live(session, None)
            live.cloud = cloud_chat.Chat(self, live)
            self._live[session.id] = live
            return live
        ref: list = [None]
        agent = self._agent(session.model)
        live = Live(session, self._dispatcher(ref, agent))
        live.auto = agent.auto if agent else self.project.full_access()
        ref[0] = live
        self._live[session.id] = live
        return live

    def create(self, model: str | None, mode: str | None, **options) -> Live:
        model = self._check_model(model or self.registry.default)
        if model in self.apps:
            session = cloud_chat.create(self, model, options)
            with self._lock:
                return self._wrap(session)
        a = self._agent(model)
        # what is set before the first message counts; it can only take tools away from an agent, never give it any
        mode = ("chat" if mode == "chat" else a.mode) if a else self._check_mode(mode or "chat")
        with self._lock:
            s = Session.create(self._proj(model).sessions_dir, model, self._prompt(model, mode), mode)
            return self._wrap(s)

    def get(self, sid: str) -> Live:
        if not isinstance(sid, str) or not SID_RE.match(sid):
            raise GatewayError("bad session id", 404)
        with self._lock:
            if sid in self._live:
                return self._live[sid]
            path = self._session_path(sid)
            if not path:
                raise GatewayError("no such session", 404)
            s = Session.resume(os.path.dirname(path), sid, "")
            if s.cloud:
                return self._wrap(s)
            if s.model not in {m["name"] for m in self.models()}:
                s.model = self.registry.default
            s.messages[0]["content"] = self._prompt(s.model, s.mode)
            return self._wrap(s)

    def transcript(self, live: Live) -> list[dict]:
        out = []
        messages = live.before if live.before is not None else live.session.messages
        for m in messages[1:live.published]:
            if "display" in m:
                if m["display"]:
                    out.append({"role": m["role"], "text": m["display"]})
                continue
            if m["role"] == "user":
                out.append({"role": "user", "text": m.get("content") or ""})
            elif m["role"] == "assistant":
                if m.get("content"):
                    out.append({"role": "assistant", "text": m["content"]})
                for c in m.get("tool_calls") or []:
                    out.append({"role": "tool", "text": f"{c['name']} {str(c.get('arguments'))[:200]}"})
            elif m["role"] == "tool":
                paths = re.findall(r"media/[\w.-]+\.(?:png|jpe?g|webp|gif|mp4|webm)", m.get("content") or "", re.I)
                if paths:
                    out.append({"role": "media", "text": " ".join(paths)})
        if live.published is None and (q := live.queued) and len(messages) == q[0]:
            out.append({"role": "user", "text": q[1]})
        return out

    def describe(self, live: Live) -> dict:
        with self._lock:
            s = live.session
            return {"id": s.id, "model": s.model, "mode": "chat" if s.cloud and s.cloud.get("talk") else s.mode, "transcript": self.transcript(live),
                    **(live.cloud.view() if live.cloud else {}),
                    "goal_round": max(1, s.goal.p.number) if s.goal.active else 0,
                    "next_event": live.next_id(), "busy": live.working, "bypass": s.cloud["permission"] == "full" if s.cloud else live.auto,
                    "pending": [self._pending_view(p) for p in self._pending.values() if p.sid == s.id]}

    def set_mode(self, live: Live, mode: str) -> None:
        if live.cloud:
            cloud_chat.switch(live, "mode", {"mode": self._check_mode(mode)}, talk=mode == "chat")
            return
        if live.working or self._busy.locked() or live.session.goal.active:
            raise GatewayError("a turn is running; wait for it to finish", 409)
        live.session.set_mode(self._check_mode(mode), self._prompt(live.session.model, mode))
        live.emit("mode", {"mode": mode})

    def set_bypass(self, live: Live, on: bool) -> None:
        """The switch under the chat. In the main chat it is full access, kept for every main chat from now on: any folder, commands as the
        owner, no questions. In a chat with an agent it answers yes to what that agent would ask, in this chat."""
        if live.cloud:
            cloud_chat.switch(live, "bypass", {"on": on}, permission="full" if on else "edits")
            return
        if live.session.model.startswith("@"):     # also one that was deleted while its chat stood open: its switch gave the main chat full access
            live.auto = on
            live.emit("bypass", {"on": on})
            return
        path = os.path.join(self.project.home, "full_access.json")
        _atomic_write(path, json.dumps({"enabled": on}))
        for chat in list(self._live.values()):
            if not chat.cloud and not chat.session.model.startswith("@"):
                chat.dispatcher, chat.auto = self._dispatcher([chat], None), on
                chat.emit("bypass", {"on": on})
        if on:                                     # the question on the screen is why it was switched on
            for p in [p for p in self._pending.values() if p.sid == live.session.id]:
                self.resolve(p.id, True)

    def _apply_agent(self, live, agent, mode):
        live.dispatcher = self._dispatcher([live], agent)
        live.auto = agent.auto if agent else self.project.full_access()
        if agent and agent.mode == "chat":
            mode = "chat"
        live.session.set_mode(mode, self._prompt(live.session.model, mode))
        live.emit("mode", {"mode": mode})
        live.emit("bypass", {"on": live.auto})

    def set_model(self, live: Live, model: str) -> None:
        if live.cloud or model in self.apps:
            raise GatewayError("Start a new chat to change coding apps.")
        if live.working or self._busy.locked() or live.session.goal.active:
            raise GatewayError("a turn is running; wait for it to finish", 409)
        old = self._agent(live.session.model)
        a = self._agent(self._check_model(model))
        if ((a and a.isolated) or (old and old.isolated)) and a is not old:
            raise GatewayError("an isolated agent keeps its own conversations: start a new chat with it", 409)
        live.session.set_model(model)
        if a or old:                          # switching to/from an agent: role, workspace, tools, permissions
            self._apply_agent(live, a, a.mode if a else live.session.mode)
        else:                                 # same role, new model: refresh "## Your model"
            live.session.set_mode(live.session.mode, self._prompt(model, live.session.mode))
        live.emit("model", {"model": model})
        if a:
            live.emit("info", {"text": f"agent @{a.name}: {self._model_of(model)}, {a.mode}, "
                                       f"permissions {'auto' if live.auto else 'ask'}"})

    # ── turns ────────────────────────────────────────────────────────────────
    def send(self, live: Live, text: str, *, images: list | None = None, wait: bool = False, voice: bool = False) -> dict:
        text = (text or "").strip()
        if images and not text:
            text = "(photo)"
        if not text:
            raise GatewayError("empty message")
        if live.cloud:
            if voice:
                raise GatewayError("Hands-free is for your own models.")
            return live.cloud.send(text, wait, images)
        if self.bare:
            raise GatewayError("VaultOne has no model of its own yet. Type `vaultone setup` in a terminal, then start it again."
                               + (" The coding apps in your list work without one." if self.apps else ""))
        goal = live.session.goal
        command = not voice and text.partition(" ")[0] == "/goal"
        with goal.lock:
            correcting = goal.p and goal.p.state in ("running", "waiting") and (voice or not text.startswith("/"))
            if command or correcting:
                if live.working and not goal.active:
                    raise GatewayError("a turn is already running", 409)
                arg = text.partition(" ")[2].strip() if command else text
                start, reply = goal.request(arg, "gateway", correction=not command, images=images, voice=voice)
                if goal.active and arg and (not command or arg != "stop"):
                    live.emit("user", {"text": text})
                if reply:
                    live.emit("info", {"text": reply})
                if command and arg == "stop":
                    for approval in list(self._pending.values()):
                        if approval.sid == live.session.id:
                            approval.event.set()
                if not start:
                    return {"started": False}
                thread = self._start_goal(live)
            else:
                thread = None
        if thread:
            if wait:
                thread.join()
            return {"started": True}
        if not voice and text.startswith("/") and not images:
            return self._command(live, text)
        to = TO_AGENT_RE.match(text)
        if not voice and to and not images and to.group(1).lower() in self.project.agents()[0]:
            live.emit("info", {"text": self.message_agent(to.group(1), {"text": to.group(2)})["text"]})
            return {"started": False}
        with self._lock:
            if live.working:
                raise GatewayError("a turn is already running", 409)
            live.working = True
            live.queued = len(live.session.messages), text
            live.voice = voice
            t = threading.Thread(target=self._turn, args=(live, text, images or None), daemon=True, name=f"turn-{live.session.id}")
            with live.cond:
                try:
                    t.start()
                except RuntimeError as exc:
                    live.voice, live.working, live.queued = False, False, None
                    raise GatewayError(str(exc)) from None
                live.before = live.session.messages.copy()
                with contextlib.suppress(OSError):           # a full disk is said by the turn itself
                    live.session.waits(text, images)
                live.emit("user", {"text": text, **({"images": len(images)} if images else {})})
        if wait:
            t.join()
        return {"started": True}

    def _command(self, live: Live, text: str) -> dict:
        cmd, _, arg = text.partition(" ")
        arg = arg.strip()
        if cmd == "/mode":
            if arg:
                self.set_mode(live, arg)
            live.emit("info", {"text": f"mode: {live.session.mode}"})
        elif cmd == "/model":
            if arg:
                self.set_model(live, arg)
            live.emit("info", {"text": f"model: {live.session.model}"})
        elif cmd == "/auto":
            if arg in ("on", "off"):
                self.set_bypass(live, arg == "on")
            live.emit("info", {"text": f"auto-approve: {'on (every Ask runs; Nevers still refuse)' if live.auto else 'off'}"})
        elif cmd == "/undo":
            if live.working or not self._busy.acquire(blocking=False):
                raise GatewayError("a turn is running; undo after it finishes", 409)
            try:
                live.emit("info", {"text": self._checkpoints(live).undo()})
            finally:
                self._busy.release()
        else:
            live.emit("info", {"text": "commands here: /goal [task|stop], /mode [chat|agent], /model [name|@agent], /auto [on|off], "
                                       "/undo (put files back as they were before the last turn); "
                                       "@agent text leaves a message for that agent's next run"})
        return {"started": False}

    def rewind(self, live: Live, form: dict) -> dict:
        """Back to before one of the person's messages. form: {text, nth: counted from the end, files: put the files back too}."""
        if live.cloud:
            raise GatewayError("Use /undo for files or /new for a new conversation.")
        text, nth = str(form.get("text") or ""), form.get("nth", 1)
        if type(nth) is not int:
            raise GatewayError("which message?")
        if live.working or not self._busy.acquire(blocking=False):
            raise GatewayError("a turn is running; go back after it finishes", 409)
        try:
            _, sha = live.session.moment(text, nth)
            if form.get("files") is True:
                if not live.dispatcher:
                    raise LookupError("this chat has no files")
                self._checkpoints(live).back_to(sha)
            live.session.rewind(text, nth)
            live.session.goal.forget()
        except LookupError as e:
            raise GatewayError(str(e), 409) from None
        finally:
            self._busy.release()
        live.emit("rewound", {})
        return {"ok": True}

    def _client_for(self, name: str):
        with self._model_lock:                 # loading takes up to a minute; under the big lock no chat opened and no OK arrived meanwhile
            if self._client is not None and getattr(self._client.cfg, "name", None) == name:
                return self._client
            if self._client is not None and hasattr(self._client, "unload"):
                self._client.unload()
            self._client = self._client_factory(name)
            if hasattr(self._client, "activate"):
                self._client.activate()
            return self._client

    def _turn(self, live: Live, text: str, images: list | None = None) -> None:
        with self._lock:                     # send saves the request before the worker can write its turn
            s = live.session
            name, turns, points = s.model, s.turns, len(s.points)
        # one model answers all chats: a message to another agent was refused while one was being answered, now it is next
        if not self._busy.acquire(blocking=False):
            live.emit("info", {"text": "Another chat is being answered. This one is next."})
            self._busy.acquire()
        try:
            with LongTurn(self.project.home, timeout=3600, who=f"Your chat with {name}", doing="Answering your message", owner=True,
                          on_wait=lambda: live.emit("info", {"text": in_use(self.project.home)})) as live.turn:
                done = self._run_turn(live, text, images)
        except Exception as e:  # a turn failure is an event, never a dead server
            if s.turns == turns:       # failed before run_turn took the request
                s.messages.append({"role": "user", "content": text, **({"images": images} if images else {})})
                if len(s.points) == points:
                    s.points.append((text, ""))
                s.turns += 1
                s._recovered = True
                mend(s.messages)
            live.emit("error", {"error": f"{type(e).__name__}: {e}"})
            done = {"stop": "error", "reason": str(e), "text": ""}
        finally:
            live.turn = None
            self._busy.release()
        self._finish(live, done)
        if self._restart:
            threading.Thread(target=self._start_again, daemon=True).start()

    def _finish(self, live, done):
        with self._lock:
            live.before = live.published = None
            live.voice, live.working, live.queued = False, False, None
            try:
                if live.refresh_agent and (agent := self._agent(live.session.model)):
                    self._apply_agent(live, agent, live.session.mode)
                    live.refresh_agent = False
            finally:
                live.emit("done", done)

    def _start_again(self) -> None:
        """Ends this program once no turn and no studio job runs; ops/supervise.ps1 starts it at once with the new code, and puts the
        change away if it doesn't start."""
        while self._busy.locked() or any(x.turn for x in list(self._live.values())) or any(j.get("status") == "running" for j in self.studio_jobs().get("jobs", [])):
            time.sleep(2)
        time.sleep(1)
        os._exit(RESTART)

    def _event(self, live, kind, data):
        if kind == "tool":
            data = dict(data, content=(data.get("content") or "")[:TOOL_CONTENT_CHARS])
            if data.get("decision") == "never":
                live.emit("notice", {"text": f"blocked (Never): {data['call']['name']} — "
                                             f"{(data.get('content') or '')[:300]}",
                                     "call": data["call"]})
        if live.queued and not live.cloud and kind in ("thinking", "assistant", "tool", "compacted"):
            with self._lock:                  # describe() takes the transcript and the next event number together
                live.before = None
                live.published = len(live.session.messages)
                live.emit(kind, data)
        else:
            live.emit(kind, data)

    def _run_turn(self, live: Live, text: str, images: list | None = None) -> dict:
        # another process may have swapped the model since our last turn: make ours the loaded one
        client = self._client_for(self._model_of(live.session.model))
        if hasattr(client, "activate"):
            client.activate()
        chat, files = live.session.mode == "chat", ""
        if not chat:
            files = checkpoint(live.dispatcher.workspace, self._proj(live.session.model).home, text)

        res = live.session.run_turn(client, None if chat else live.dispatcher, text, images=images, on_event=lambda k, d: self._event(live, k, d), stream=True,
                                    handoff_path=self._proj(live.session.model).handoff_path, files=files)
        return {"stop": res.stop_reason, "reason": res.reason, "text": res.text}

    # ── approvals ────────────────────────────────────────────────────────────
    def _pending_view(self, p: Pending) -> dict:
        return dict(p.action, id=p.id, expires_in=max(0, round(p.expires - time.monotonic())))

    def _checkpoints(self, live: Live):
        from ..checkpoints import Checkpoints
        return Checkpoints(live.dispatcher.workspace, self._proj(live.session.model).home)

    def _approve(self, live: Live, call: ToolCall, reason: str) -> bool | No:
        if live.session.goal.active:
            live.session.goal.guard()
        if live.auto and not live.voice:
            from ..app import auto_approver
            a = self._agent(live.session.model)
            full = a.permissions == "full" if a else self.project.full_access()
            if auto_approver(live.dispatcher.workspace, full=full)(call, reason):
                live.emit("info", {"text": f"auto-approved: {call.name}"})
                return True
            reason = f"outside the agent's folder, so it asks even in auto: {reason}"
        if not live.listeners():                  # nobody has the app open: tell the phone
            threading.Thread(target=notify.send, args=(self.project.home, "approval needed",
                             f"{call.name}: {reason}\nOpen the app to approve (expires in "
                             f"{int(self.approval_timeout // 60)} min)."), daemon=True).start()
        return self._ask(live, call, reason)

    def _ask(self, live: Live, call: ToolCall, reason: str) -> bool | No:
        goal = live.session.goal
        timeout = min(self.approval_timeout, max(0, goal.p.deadline - time.time())) if goal.active else self.approval_timeout
        p = Pending(secrets.token_hex(8), live.session.id, time.monotonic() + timeout,
                    {"tool": call.name, "arguments": call.arguments, "reason": reason})
        if live.dispatcher and (rule := rules.always(live.dispatcher.gate, call.name, call.arguments)):
            p.rule, p.action["always"] = rule, rule[1]
        with self._lock:
            if live.cloud and (not live.cloud.turn or live.cloud.turn.stopped.is_set()):
                return No()
            self._pending[p.id] = p
        live.emit("ask", self._pending_view(p))
        card = None if live.cloud else live.card or live.turn
        answered = False
        try:
            if card:                        # an unanswered question kept the card from everything else for five minutes (12-30)
                with card.released():
                    if live.turn:          # nor may it keep the other chats waiting (2027-01-01)
                        self._busy.release()
                    try:
                        answered = p.event.wait(timeout)
                    finally:
                        if live.turn:      # before the card: who holds the turn may be waiting for the card
                            self._busy.acquire()
                self._client_for(self._model_of(live.session.model)).activate()
            else:
                answered = p.event.wait(timeout)
        finally:
            with self._lock:
                self._pending.pop(p.id, None)
            ok = answered and p.approved
            how = "approved" if ok else ("denied" if answered else "expired")
            live.emit("ask_resolved", {"id": p.id, "approved": ok, "how": how, **({"words": p.words} if p.words and not ok else {})})
        if goal.active:
            goal.guard()
        return ok or No(p.words)

    def resolve(self, aid: str, approve: bool, words: str = "", always: bool = False) -> dict:
        with self._lock:
            p = self._pending.get(aid)
            if p is None:
                raise GatewayError("no such pending approval (already answered or expired)", 404)
            if time.monotonic() >= p.expires:
                raise GatewayError("approval expired (counted as deny)", 410)
            if approve and always and p.rule and (live := self._live.get(p.sid)):
                rules.allow(live.dispatcher.gate.rules_path, *p.rule)
            p.approved, p.words = bool(approve), No(words).words
            del self._pending[aid]
            p.event.set()
        return {"ok": True}

    # ── dashboard: agents, media, this PC ────────────────────────────────────
    def _ws(self, name: str) -> str:
        """An agent's workspace ("_" = the main one). An isolated agent's is its own files folder."""
        if name == "_":
            return self.project.workspace
        a = self.agents.get(name)
        if a is None:
            raise GatewayError("no such agent", 404)
        return self.project.for_agent(a).workspace

    def _next(self, job: str) -> float | None:
        s = self.scheduler
        j = next((j for j in s.jobs if j.name == job), None) if s else None
        return s.next_run(j) if j else None

    def _dash(self, fn, *args):
        try:
            return fn(*args)
        except dashboard.NotFound as e:
            raise GatewayError(str(e), 404) from None
        except PermissionError as e:
            raise GatewayError(str(e), 403) from None

    def contacts(self) -> dict:
        return {**roster.contacts(self), "teach": self.teacher.on if self.teacher else None}

    def teach(self, on: bool) -> dict:
        """Watch the owner do a task on this PC; the end gives the message for the chat, which they read before it is sent."""
        if not self.teacher:
            raise GatewayError("teaching by showing works on a Windows PC")
        try:
            if on:
                self.teacher.start()
            return {"on": on, "text": "" if on else self.teacher.stop()}
        except (ValueError, RuntimeError) as e:
            raise GatewayError(str(e), 409) from None

    def agent_detail(self, name: str) -> dict:
        self.agents, self.agent_warnings = self.project.agents()
        ws = self._ws(name)
        a = self.agents[name]
        memory = []
        for rel in a.memory:
            try:
                memory.append(dashboard.read_text(ws, rel))
            except (dashboard.NotFound, PermissionError):
                memory.append({"path": rel, "text": "", "missing": True})
        return {**agent_editor.view(a), "workspace_path": ws, "next": self._next("@" + name),
                "running": bool(self.scheduler and self.scheduler.running == "@" + name),
                "runs": dashboard.runs(self.project.home, "@" + name, 25), "memory": memory,
                "files": dashboard.recent_files(ws), "media_items": dashboard.media_items(ws, 60)}

    def agent_live(self, name: str) -> dict:
        """The current (or last) scheduled run of an agent, step by step."""
        self.agents, self.agent_warnings = self.project.agents()
        ws, job = self._ws(name), "@" + name
        events, stage_ = live.read(self.project.home, job), live.latest_stage(ws)
        running = bool(self.scheduler and self.scheduler.running == job)
        return {"running": running, "events": events, "stage": stage_, "now": live.now(events, stage_) if running else ""}

    def agent_file(self, name: str, rel: str) -> dict:
        return self._dash(dashboard.read_text, self._ws(name), rel)

    def save_agent_file(self, name: str, rel: str, text: str) -> dict:
        if not rel or rel.replace("\\", "/").split("/")[-1].lower().startswith(".env"):
            raise GatewayError("that file can't be edited here", 403)
        return self._dash(dashboard.write_text, self._ws(name), rel, text)

    def agent_media(self, name: str, file: str) -> tuple[str, str]:
        if file.endswith(".jpg"):
            from .. import media
            from ..paths import find_ffmpeg
            dashboard.cover(self._ws(name), file, find_ffmpeg(media.config(self.project.home)))
        return self._dash(dashboard.media_path, self._ws(name), file)

    def all_media(self, limit: int = 200) -> dict:
        self.agents, self.agent_warnings = self.project.agents()
        seen, items = set(), []
        for name in ["_"] + list(self.agents):
            ws = os.path.realpath(self._ws(name))
            if ws in seen:
                continue
            seen.add(ws)
            items += [{**m, "agent": name} for m in dashboard.media_items(ws, limit)]
        items.sort(key=lambda m: m["ts"], reverse=True)
        return {"items": items[:limit]}

    def run_now(self, name: str, *, exact: bool = False) -> dict:
        if self.scheduler is None:
            raise GatewayError("scheduled agents are not running in this gateway", 409)
        job = name if exact or name == "learn" else "@" + name
        try:
            self.scheduler.run_soon(job)
        except KeyError:
            raise GatewayError(f"{name} has no schedule", 404) from None
        return {"ok": True, "job": job, "running": self.scheduler.running}

    def digest(self) -> dict:
        """The last 24 hours, plus the approvals open right now (they expire before any digest is sent)."""
        with self._lock:
            asks = [{**self._pending_view(p), "session": p.sid} for p in self._pending.values()]
        return {**digest.collect(self.project.home, time.time() - DAY), "approvals": asks}

    # ── messages: agents to you, and you to agents ───────────────────────────
    def messages(self) -> dict:
        return {"messages": inbox.unread(self.project.home, inbox.YOU)}

    def _mailed(self, name: str, wake: bool) -> dict:
        scheduled = self.project.agents()[0][name].task
        when = ("as soon as the model is free" if wake or not scheduled else "at its next run")
        if self.scheduler is None:
            when += ", once scheduled agents are running"
        return {"ok": True, "text": f"@{name} reads it {when}"}

    def room(self, name: str, text: str | None = None) -> dict:
        """The group chat of the sealed agents in a room; with `text`, what you say in it."""
        if name not in {a.room for a in self.project.agents()[0].values() if a.room}:
            raise GatewayError("no such group", 404)
        room = Room(self.project.home, name)
        if text is not None:
            if self.scheduler is None:
                raise GatewayError("scheduled agents are not running in this gateway", 409)
            try:
                room.say(text)
            except ValueError as e:
                raise GatewayError(str(e)) from None
            self.scheduler.look()
        return {"notes": room.notes()[-100:]}

    def message_agent(self, name: str, form: dict) -> dict:
        wake = form.get("wake") is True
        try:
            inbox.write(self.project.home, self.project.agents()[0], name, str(form.get("text") or ""), wake=wake)
        except inbox.MailError as e:
            raise GatewayError(str(e)) from None
        return self._mailed(inbox.address(name), wake)

    def answer_message(self, mid: str, form: dict) -> dict:
        """form: {text}, {option: index into the question's options}, or {dismiss: true}."""
        m = next((m for m in self.messages()["messages"] if m["id"] == mid), None)
        if m is None:
            raise GatewayError("that message is gone or already answered", 404)
        if form.get("dismiss") is True:
            inbox.mark_read(self.project.home, inbox.YOU, [mid])
            return {"ok": True, "text": "dismissed"}
        text, n, wake = str(form.get("text") or ""), form.get("option"), form.get("wake") is True
        if n is not None:
            if type(n) is not int or not 0 <= n < len(m.get("options", [])):
                raise GatewayError("no such option")
            text = m["options"][n]
        try:
            to = inbox.answer(self.project.home, self.project.agents()[0], mid, text, wake=wake)["to"]
        except inbox.MailError as e:
            raise GatewayError(str(e)) from None
        return self._mailed(to, wake)

    # ── the board: tasks agents and you share ────────────────────────────────
    def board(self) -> dict:
        return {"tasks": board.view(self.project.home)}

    def board_add(self, form: dict) -> dict:
        return {"ok": True, "text": f"added as {self._boarded(board.add, str(form.get('text') or ''))}"}

    def board_reopen(self, tid: str, form: dict) -> dict:
        """form: {text}, your answer or remark for the next agent; it may be empty."""
        self._boarded(board.reopen, tid, str(form.get("text") or ""))
        return {"ok": True, "text": f"{tid} is open again"}

    def _boarded(self, fn, *args):
        try:
            return fn(self.project.home, *args)
        except board.BoardError as e:
            raise GatewayError(str(e)) from None

    # ── quick brief: earbud presses ─────────────────────────────────────
    def gesture_call(self, form: dict) -> dict:
        try:
            return self.gesture.call(form)
        except ValueError as e:
            raise GatewayError(str(e)) from None

    def gesture_voice(self, key: str) -> tuple[str, str]:
        path = self.gesture.voice.path(key)
        if not re.fullmatch(r"[0-9a-f]{24}", key) or not os.path.isfile(path):
            raise GatewayError("no such line", 404)
        return path, "audio/wav"

    def hear(self, audio: str) -> dict:
        """What the owner said into the app, for the message box or a hands-free turn."""
        from .. import hear, media
        from ..paths import find_ffmpeg
        ffmpeg = find_ffmpeg(media.config(self.project.home))
        if not (ffmpeg and hear.dictation()):
            raise GatewayError("speech is not set up on this computer: see Talking to it in docs/MEDIA.md", 503)
        try:
            return {"text": hear.dictated(base64.b64decode(audio, validate=True), ffmpeg)}
        except ValueError as e:                          # no base64, or no sound in it
            raise GatewayError(str(e)) from None

    # ── the owner's terminal ─────────────────────────────────────────────────
    def terminal_output(self, after: int) -> dict:
        return self._terminal(self.terminal.output, after, TERMINAL_WAIT)

    def terminal_open(self, cols: int, rows: int) -> dict:
        return self._terminal(self.terminal.open, cols, rows)

    def terminal_input(self, text: str) -> dict:
        return self._terminal(self.terminal.write, text)

    def terminal_stop(self) -> dict:
        return self.terminal.close()

    @staticmethod
    def _terminal(fn, *args) -> dict:
        try:
            return fn(*args)
        except terminal.TerminalError as e:
            raise GatewayError(str(e), 409) from None

    # ── Studio: ads made from the phone ──────────────────────────────────────
    def _studio(self, fn, *args):
        try:
            return fn(*args)
        except studio.StudioError as e:
            raise GatewayError(str(e)) from None

    def _studio_target(self, name: str) -> str:
        """Where Studio ads go: the named agent's workspace, else the income agent's, else the main one."""
        self.agents, self.agent_warnings = self.project.agents()
        if name is not None and not isinstance(name, str):
            raise GatewayError("an agent's name is text")
        name = (name or "").lstrip("@")
        if name and name != "_" and name not in self.agents:
            raise GatewayError("no such agent", 404)
        if name in self.agents and self.agents[name].isolated:
            raise GatewayError("a sealed agent's files stay its own", 403)
        return name or ("income" if "income" in self.agents else "_")

    def studio_jobs(self) -> dict:
        self.agents, self.agent_warnings = self.project.agents()
        targets = ["_"] + [a.name for a in self.agents.values() if not getattr(a, "isolated", False)]
        out = {**self.studio.list(), "targets": targets, "default": self._studio_target("")}
        out["rendering"] = []                    # any video being made on this PC, whoever started it
        for name in dict.fromkeys(targets):
            st = live.latest_stage(self._ws(name), within=900)
            if st and st["stage"] != "Done":
                out["rendering"].append({**st, "to": name})
        # an ad writes its progress in its folder; every other job says it itself, and that was wiped here: the phone showed only "making" (12-30)
        out["jobs"] = [j if j["status"] != "running" or j.get("stage") else {**j, "stage": (live.latest_stage(self._ws(j["to"])) or {}).get("stage", "")} for j in out["jobs"]]
        return out

    def studio_draft(self, form: dict) -> dict:
        return self._studio(self.studio.draft, {**form, "to": self._studio_target(form.get("to"))})

    def studio_make(self, form: dict) -> dict:
        return self._studio(self.studio.submit, {**form, "to": self._studio_target(form.get("to"))})

    def studio_make3d(self, form: dict) -> dict:
        return self._studio(self.studio.submit_3d, {**form, "to": self._studio_target(form.get("to"))})

    def studio_train(self, form: dict) -> dict:
        return self._studio(self.studio.submit_train, {**form, "to": self._studio_target(form.get("to"))})

    def studio_film(self, form: dict) -> dict:
        return self._studio(self.studio.film_step, form)

    def studio_again(self, form: dict) -> dict:
        return self._studio(self.studio.again, form)

    def studio_plan(self, form: dict) -> dict:
        return self._studio(self.studio.plan_edit, form)

    def studio_brief(self, form: dict) -> dict:
        return self._studio(self.studio.brief, form)

    @staticmethod
    def words(q: str) -> dict:
        """What's the word for ...? The trade's terms for plain words, with a picture where there is one."""
        from .. import lexicon
        shown = os.path.join(os.path.dirname(__file__), "static", "book")
        rows = []
        whole = lexicon.ALL.get(q[1:]) if q.startswith("#") else None      # "#light": the whole shelf, to look through
        for group, name, see, use in [(q[1:], n, *v) for n, v in whole.items()] if whole else lexicon.find(q[:200], 12):
            pic = f"{group}-{name.replace(' ', '-').replace(chr(39), '')}.jpg"
            rows.append({"group": group, "name": name, "see": see, "use": use, "pic": pic if os.path.isfile(os.path.join(shown, pic)) else ""})
        return {"words": rows}

    @staticmethod
    def word_picture(name: str) -> tuple[str, str]:
        path = os.path.join(os.path.dirname(__file__), "static", "book", name)
        if not re.fullmatch(r"[a-z0-9-]+\.jpg", name) or not os.path.isfile(path):
            raise GatewayError("no such picture", 404)
        return path, "image/jpeg"

    def studio_reel(self, form: dict) -> dict:
        return self._studio(self.studio.submit_reel, {**form, "to": self._studio_target(form.get("to"))})

    def studio_clip(self, form: dict) -> dict:
        return self._studio(self.studio.keep_clip, form)

    def studio_quick(self, form: dict) -> dict:
        return self._studio(self.studio.submit_quick, {**form, "to": self._studio_target(form.get("to"))})


    def game_file(self, job: str, rel: str) -> tuple[str, str]:
        try:
            return self.studio.game_file(job, rel)
        except studio.StudioError as e:
            raise GatewayError(str(e), 404) from None

    def studio_posted(self, form: dict) -> dict:
        return self._studio(self.studio.posted, str(form.get("job") or ""), str(form.get("file") or ""),
                            str(form.get("platform") or ""), str(form.get("url") or ""))


    def system_status(self) -> dict:
        s, now = self.scheduler, gpu.using(self.project.home)
        if now and s and s.running == now["who"]:          # a scheduled agent: the step it is on
            agent = self.project.agents()[0].get(s.running.lstrip("@"))
            now["doing"] = live.now(live.read(self.project.home, s.running),
                                    live.latest_stage(agent.workspace) if agent and agent.workspace else None)
        return {**dashboard.system(self.project.home), "using": now, "paused": gpu.paused(self.project.home), "spent": gpu.spent(self.project.home),
                "huggingface": bool(os.environ.get("HF_TOKEN")),
                "jobs": [{"name": j.name, "every": j.every, "every_raw": f"{j.every / 3600:g}h" if j.every else "",
                          "on": [{k: v} for k, v in j.on], "at": j.at, "next": s.next_run(j), "gpu": j.gpu} for j in s.jobs] if s else [],
                "running": s.running if s else None, "runs": dashboard.runs(self.project.home, None, 40)}

    def connect_huggingface(self, form: dict) -> dict:
        """Save the owner's Hugging Face token, once it answers: models behind an "Agree" page need it."""
        import httpx

        from ..setup import save_key
        token = str(form.get("token") or "").strip()
        if not re.fullmatch(r"hf_[A-Za-z0-9]{20,100}", token):
            raise GatewayError("a Hugging Face token starts with hf_", 400)
        try:
            r = httpx.get("https://huggingface.co/api/whoami-v2", headers={"Authorization": f"Bearer {token}"}, timeout=30)
        except httpx.HTTPError as e:
            raise GatewayError(f"Hugging Face did not answer: {type(e).__name__}", 502) from None
        if r.status_code != 200:
            raise GatewayError("Hugging Face refused this token", 400)
        save_key(self.project.home, "HF_TOKEN", token)
        os.environ["HF_TOKEN"] = token
        return {"connected": r.json().get("name") or "Hugging Face"}

    def rules(self, change: dict | None = None) -> dict:
        """The owner's gates; with `change`, one of them set. Agents have no way to call this: it needs the login."""
        try:
            if change is None:
                return rules.view(self.project.home)
            with self._lock:                   # serialize read-modify-write with other taps and "always" approvals
                if "forget" in change:
                    return rules.forget(self.project.home, str(change["forget"]))
                return rules.change(self.project.home, str(change.get("label")), str(change.get("to")))
        except (OSError, ValueError) as e:
            raise GatewayError(str(e)) from None

    def pause_gpu(self, on: bool) -> dict:
        """Hold agents and scripts back, or let them go on where they stopped."""
        home = self.project.home
        gpu.pause(on, home)
        if on and gpu.using(home) is None:            # nobody is mid-step, so nobody else empties the card
            threading.Thread(target=self._empty_gpu, daemon=True).start()
        elif not on and self.scheduler:
            self.scheduler.wake()
        return {"paused": gpu.paused(home), "using": gpu.using(home)}

    def _empty_gpu(self) -> None:
        from .. import media
        with contextlib.suppress(TimeoutError), model_turn(self.project.home, timeout=0, who="Pause", owner=True):
            media.unload_llms()
            if cfg := media.config(self.project.home):
                media.Comfy(cfg).free()

    def shutdown(self) -> None:
        self.terminal.close()
        self.gesture.voice.rest(now=True)
        for chat in list(self._live.values()):
            if chat.cloud:
                chat.cloud.stop(shutdown=True)
        with self._lock:
            for p in self._pending.values():
                p.event.set()                 # approved stays False -> deny
            if self._client is not None and hasattr(self._client, "unload"):
                self._client.unload()
