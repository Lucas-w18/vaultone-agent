"""The terminal chat: `vaultone [folder]`. A line that starts with / is a command; anything else is a task."""
from __future__ import annotations

import contextlib
import functools
import os
import queue
import threading
import time
from dataclasses import dataclass, replace

from rich.console import Console
from rich.markup import escape

from .app import Project
from .checkpoints import Checkpoints, checkpoint
from .gpu import LongTurn, in_use
from .loop import MODES, RunResult, spec_tokens
from .models import ModelClient, ModelError, Registry
from .screen import Screen
from .sessions import Session
from .skills import SkillSet

HELP = """/goal [task|stop]  work until checked, show progress, or stop
/mode [chat|agent]  show or switch: chat = no tools at all, agent = tools through the gate
/model [name]   list models, or switch
/new            start a new chat
/compact        summarize the chat so far to free context
/skills         list discovered skills (trusted / untrusted) and skipped ones
/delegation     show the active DELEGATION.md rules and the built-in Nevers
/resume [id]    list saved sessions, or resume one
/diff           what the last turn changed
/undo           put the workspace back as it was before the last turn that changed it
/help           this text
/exit           quit"""


@dataclass
class State:
    project: Project
    registry: Registry
    model: str
    client: ModelClient
    skills: SkillSet
    session: Session | None
    step_cap: int = 100
    dispatcher: object = None
    screen: Screen | None = None
    last: RunResult | None = None
    replaced: ModelClient | None = None         # the model /model switched away from, until the next turn unloads it


def _new_session(st: State, mode: str) -> Session:
    return Session.create(st.project.sessions_dir, st.model, st.project.system_prompt(st.skills, mode), mode,
                          workspace=st.project.workspace)


def _cmd_mode(st: State, arg: str) -> str:
    if not arg:
        return f"mode: {st.session.mode}  (chat = no tools at all; agent = every tool call through the gate)"
    if arg not in MODES:
        return f"unknown mode {arg!r}; use one of: {', '.join(MODES)}"
    st.session.set_mode(arg, st.project.system_prompt(st.skills, arg))
    return f"mode -> {arg}" + (" (no tools: nothing can run)" if arg == "chat" else " (tools pass the delegation gate)")


def _cmd_model(st: State, arg: str) -> str:
    if not arg:
        return "\n".join(f"{'*' if n == st.model else ' '} {n:<22} {m.provider:<9} {m.model}"
                         + ("" if m.enabled else "  (disabled)") for n, m in st.registry.models.items())
    try:
        new = st.registry.client(arg)
    except (KeyError, ModelError) as e:
        return f"cannot switch: {e}"
    st.replaced = st.replaced or st.client          # another agent may be using it now: unloaded at the next turn
    st.client, st.model = new, arg
    st.session.set_model(arg)
    return f"model -> {arg} ({new.cfg.model})"


def _cmd_skills(st: State, _arg: str) -> str:
    rows = [f"{s.name:<28} {'trusted  ' if s.trusted else 'untrusted'} {s.description[:70]}"
            for s in sorted(st.skills.skills.values(), key=lambda s: s.name)]
    if st.skills.warnings:
        rows += ["", f"skipped ({len(st.skills.warnings)}):"] + [f"  {w}" for w in st.skills.warnings]
    return "\n".join(rows) or "(no skills found)"


def _cmd_delegation(st: State, _arg: str) -> str:
    g = st.project.gate()
    out = [f"rules: {g.rules_path}"]
    for dec in ("do", "ask", "never"):
        out.append(f"\n{dec.upper()}")
        out += [f"  {r.tool}: {r.glob}" for r in g.rules() if r.decision == dec] or ["  (none)"]
    out.append("\nBUILT-IN NEVER (not editable): writes to DELEGATION.md, SOUL.md, AGENTS.md anywhere, "
               "writes outside the workspace, and writes to:")
    out += [f"  {p}" for p in g._protected]
    out.append(f"\nworkspace: {g.workspace}\nunmatched calls: ASK")
    return "\n".join(out)


def _cmd_resume(st: State, arg: str) -> str:
    if not arg:
        rows = Session.list(st.project.sessions_dir)
        return "\n".join(f"{r['id']}  {r['model']:<20} {r['messages']:>4} msgs  {r['first']}" for r in rows[:20]) \
            or "(no saved sessions)"
    try:
        session = Session.resume(st.project.sessions_dir, arg, "")
    except FileNotFoundError as e:
        return str(e)
    if not st.session or st.session.id != session.id:
        st.last = None
    st.session = session
    st.session.messages[0]["content"] = st.project.system_prompt(st.skills, st.session.mode)
    if st.screen:
        st.screen.allowed.clear()                          # "always in this chat" was said in another one
    return f"resumed {arg} ({st.session.mode} mode): {len(st.session.messages) - 1} messages"


def _cmd_new(st: State, _arg: str) -> str:
    st.session.close(st.project.state_path, st.last)
    st.session, st.last = _new_session(st, st.session.mode), None
    if st.screen:
        st.screen.allowed.clear()
    return f"new chat {st.session.id}"


def _cmd_compact(st: State, _arg: str) -> str:
    with _model(st):
        specs = st.dispatcher.specs() if st.session.mode != "chat" else None
        return st.session.maybe_compact(st.client, spec_tokens(specs) if specs else 0, force=True, specs=specs)


def _cmd_diff(st: State, _arg: str) -> str:
    return Checkpoints(st.dispatcher.workspace, st.project.home).diff() or "nothing changed"


def _cmd_undo(st: State, _arg: str) -> str:
    return Checkpoints(st.dispatcher.workspace, st.project.home).undo()


class TerminalScreen(Screen):
    """During a goal the prompt stays open. Only it reads the keyboard, even for approvals."""
    answer = None

    def _ask(self, always):
        if threading.current_thread() is threading.main_thread():
            return super()._ask(always)
        answer = self.answer = queue.Queue()
        self.con.print(f"y = yes / n = no{always} / or type what you want instead", markup=False)
        try:
            return answer.get(timeout=max(0, self.goal.p.deadline - time.time()))
        except queue.Empty:
            return "n"
        finally:
            self.answer = None


def _go_on(st, say) -> None:
    """Go on with the goal the last run left unfinished, in the folder it was given for: elsewhere its files landed in the wrong project (12-31)."""
    there, goal = st.session.workspace, st.session.goal
    if there and os.path.realpath(there) != os.path.realpath(st.project.workspace):
        if (p := goal.read(goal.path)) and p.state == "running":
            say(f"its goal belongs to {there}: start vaultone there to go on with it")
    elif goal.resume("terminal"):
        _start_goal(st)


def _start_goal(st):
    st = replace(st)  # /new can open another session while this one works
    goal, screen = st.session.goal, st.screen

    @contextlib.contextmanager
    def model():
        with _model(st, owner=False) as turn:
            screen.turn = turn
            screen.goal = goal
            screen.begin()
            try:
                yield turn, st.client
            finally:
                screen.turn = None
                screen.end(st.client.cfg.context_length)

    def event(kind, data):
        if kind == "goal":
            screen.con.print(f"Working on your goal, round {data['round']}")
        elif kind == "tool":
            screen.on_event(kind, data)

    def finish(text):
        screen.con.print(text, markup=False, highlight=False)

    threading.Thread(target=goal.work, args=(model, st, st.project.home, st.project.handoff_path,
                                             event, finish), kwargs={"steps": st.step_cap}, daemon=True).start()


def _cmd_goal(st, arg, correction=False):
    goal = st.session.goal
    with goal.lock:
        start, reply = goal.request(arg, "terminal", correction=correction)
        if start:
            _start_goal(st)
        elif not correction and arg == "stop" and getattr(st.screen, "answer", None):
            st.screen.answer.put("n")
        return reply or goal.status()


COMMANDS = {"/goal": _cmd_goal, "/mode": _cmd_mode, "/model": _cmd_model, "/skills": _cmd_skills,
            "/delegation": _cmd_delegation, "/resume": _cmd_resume, "/undo": _cmd_undo,
            "/new": _cmd_new, "/compact": _cmd_compact, "/diff": _cmd_diff}


def handle_command(st: State, line: str) -> str:
    """Slash commands. Returns text to print. Raises SystemExit on /exit."""
    cmd, _, arg = line.strip().partition(" ")
    if cmd in ("/exit", "/quit"):
        raise SystemExit(0)
    if cmd == "/help":
        return HELP
    run = COMMANDS.get(cmd)
    return run(st, arg.strip()) if run else f"unknown command {cmd}; /help"


def _turn(st: State, line: str):
    """One turn: takes the model when it is free, shares it between steps, and stays usable after Ctrl-C."""
    screen, project = st.screen, st.project
    if st.session.mode != "chat":
        checkpoint(st.dispatcher.workspace, project.home, line)
    with _model(st) as turn:
        screen.begin()
        screen.turn = turn

        def on_event(kind, data):
            if kind == "thinking" and data["step"] > 1:
                turn.next_step(st.client)
            screen.on_event(kind, data)
        try:
            return st.session.run_turn(st.client, st.dispatcher, line, step_cap=st.step_cap, on_event=on_event,
                                       handoff_path=project.handoff_path, stream=True)
        finally:
            screen.turn = None
            screen.end(st.client.cfg.context_length)


@contextlib.contextmanager
def _model(st: State, owner=True):
    """The model lock, with this chat's model loaded."""
    with LongTurn(st.project.home, who="The terminal chat", owner=owner, on_poll=None if owner else st.session.goal.guard,
                  on_wait=lambda: st.screen.busy(in_use(st.project.home))) as turn:
        if st.replaced is not None:
            st.replaced.unload()
            st.replaced = None
        st.client.activate()
        yield turn


def main(args) -> int:
    """The chat, with the options cli.py parsed."""
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory

    con = Console()
    project = Project.at(args.home, args.workspace, args.models)
    registry = Registry.load(project.models_path)
    model = args.model or registry.default
    skills, screen = project.skills(), TerminalScreen(con)
    try:
        client = registry.client(model)
    except (KeyError, ModelError) as e:
        con.print(e.args[0], markup=False)
        return 1
    st = State(project, registry, model, client, skills, None, args.step_cap,
               project.dispatcher(skills, approve=screen.approve, as_owner=True), screen)
    resume = args.resume or (Session.latest(project.sessions_dir, project.workspace) if args.last else None)
    st.session = None if resume else _new_session(st, args.mode)
    if resume:
        con.print(_cmd_resume(st, resume), markup=False, highlight=False)
        if st.session is None:
            return 2
    con.print(f"[bold]VaultOne[/] {escape(model)} · {st.session.mode} · {escape(project.workspace)}\n"
              f"[dim]session {st.session.id} · /help · Ctrl-C stops a turn[/]")
    try:
        ask = PromptSession(history=FileHistory(os.path.join(project.home, "repl_history"))).prompt
    except Exception:   # no real console (Git Bash/mintty, a pipe): plain input still works
        ask = input
    say = functools.partial(con.print, markup=False, highlight=False)
    _go_on(st, say)
    first = getattr(args, "first", "")          # chosen at the end of the first setup
    while True:
        try:
            line, first = first or ask(f"{st.session.mode}› ").strip(), ""
        except KeyboardInterrupt:
            if st.session.goal.active:
                _cmd_goal(st, "stop")
            continue
        except EOFError:
            break
        if not line:
            continue
        try:
            goal = st.session.goal
            if (answer := screen.answer) and not line.startswith("/"):
                answer.put(line)
                continue
            if not line.startswith("/") and (goal.active or goal.p and goal.p.state == "waiting"):
                con.print(_cmd_goal(st, line, correction=True), markup=False)
                continue
            if goal.active and line == "/mode chat":
                _cmd_goal(st, "stop")
            if line.startswith("/"):
                con.print(handle_command(st, line), markup=False, highlight=False)
                if line.startswith("/resume "):
                    _go_on(st, say)
                continue
            st.last = _turn(st, line)
        except SystemExit:
            break
        except KeyboardInterrupt:
            con.print("[yellow]stopped[/] [dim]what was done so far is kept; /undo puts the files back[/]")
            continue
        if st.last.stop_reason not in ("done", "error"):
            con.print(f"[yellow]stopped: {st.last.stop_reason}[/] {escape(st.last.reason)}")
    st.session.close(project.state_path, st.last)
    con.print(f"[dim]session {st.session.id} saved · go on with: vaultone --resume {st.session.id}[/]")
    return 0
