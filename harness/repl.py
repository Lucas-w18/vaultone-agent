"""Interactive REPL: `python -m harness [--model NAME] [--home DIR] [--workspace DIR] [--resume ID]`.

Commands: /mode [chat|agent]  /model [name]  /skills  /delegation  /resume [id]  /help  /exit
Anything else is a task for the agent.
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass

from rich.console import Console
from rich.markup import escape

from .app import Project
from .instructions import vaultone_home
from .models import ModelClient, ModelError, Registry
from .loop import MODES
from .sessions import Session
from .skills import SkillSet

HELP = """/mode [chat|agent]  show or switch: chat = no tools at all, agent = tools through the gate
/model [name]   list models, or switch (unloads the current one first)
/skills         list discovered skills (trusted / untrusted) and skipped ones
/delegation     show the active DELEGATION.md rules and the built-in Nevers
/resume [id]    list saved sessions, or resume one
/help           this text
/exit           quit"""

COLORS = {"do": "green", "ask-approved": "yellow", "ask-denied": "red", "never": "bold red",
          "error": "red", "simulated": "magenta"}


@dataclass
class State:
    project: Project
    registry: Registry
    model: str
    client: ModelClient
    skills: SkillSet
    session: Session
    step_cap: int = 25
    dispatcher: object = None


def handle_command(st: State, line: str) -> str:
    """Slash commands. Returns text to print. Raises SystemExit on /exit."""
    cmd, _, arg = line.strip().partition(" ")
    arg = arg.strip()
    if cmd in ("/exit", "/quit"):
        raise SystemExit(0)
    if cmd == "/help":
        return HELP
    if cmd == "/mode":
        if not arg:
            return f"mode: {st.session.mode}  (chat = no tools at all; agent = every tool call through the gate)"
        if arg not in MODES:
            return f"unknown mode {arg!r}; use one of: {', '.join(MODES)}"
        st.session.set_mode(arg, st.project.system_prompt(st.skills, arg))
        return f"mode -> {arg}" + (" (no tools: nothing can run)" if arg == "chat" else " (tools pass the delegation gate)")
    if cmd == "/model":
        if not arg:
            return "\n".join(f"{'*' if n == st.model else ' '} {n:<22} {m.provider:<9} {m.model}"
                             + ("" if m.enabled else "  (disabled)") for n, m in st.registry.models.items())
        try:
            new = st.registry.client(arg)
        except (KeyError, ModelError) as e:
            return f"cannot switch: {e}"
        st.client.unload()
        new.activate()
        st.client, st.model, st.session.model = new, arg, arg
        return f"model -> {arg} ({new.cfg.model})"
    if cmd == "/skills":
        rows = [f"{s.name:<28} {'trusted  ' if s.trusted else 'untrusted'} {s.description[:70]}"
                for s in sorted(st.skills.skills.values(), key=lambda s: s.name)]
        if st.skills.warnings:
            rows += ["", f"skipped ({len(st.skills.warnings)}):"] + [f"  {w}" for w in st.skills.warnings]
        return "\n".join(rows) or "(no skills found)"
    if cmd == "/delegation":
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
    if cmd == "/resume":
        if not arg:
            rows = Session.list(st.project.sessions_dir)
            return "\n".join(f"{r['id']}  {r['model']:<20} {r['messages']:>4} msgs  {r['first']}" for r in rows[:20]) \
                or "(no saved sessions)"
        try:
            st.session = Session.resume(st.project.sessions_dir, arg, st.project.system_prompt(st.skills))
        except FileNotFoundError as e:
            return str(e)
        st.session.messages[0]["content"] = st.project.system_prompt(st.skills, st.session.mode)
        return f"resumed {arg} ({st.session.mode} mode): {len(st.session.messages) - 1} messages"
    return f"unknown command {cmd}; /help"


def render_event(con: Console):
    def on(kind, data):
        if kind == "assistant":
            if data["text"] and data["calls"]:
                con.print(f"[dim]{escape(data['text'])}[/]")
        elif kind == "tool":
            c = data["call"]
            args = json.dumps(c["arguments"], ensure_ascii=False)
            con.print(f"[{COLORS.get(data['decision'], 'white')}]{data['decision']:>12}[/] "
                      f"[bold]{c['name']}[/] {escape(args[:160])}")
            if data["is_error"] or c["name"] == "bash":
                con.print(f"[dim]{escape(data['content'][:600])}[/]")
        elif kind == "error":
            con.print(f"[red]error:[/] {escape(data['error'])}")
    return on


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vaultone")
    ap.add_argument("--model")
    ap.add_argument("--home", help="private home (default: VAULTONE_HOME or ~/.vaultone)")
    ap.add_argument("--workspace")
    ap.add_argument("--models")
    ap.add_argument("--resume")
    ap.add_argument("--mode", choices=MODES, default="agent")
    ap.add_argument("--step-cap", type=int, default=25)
    args, _ = ap.parse_known_args(argv)

    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory

    con = Console()
    project = Project.at(args.home, args.workspace, args.models)
    registry = Registry.load(project.models_path)
    model = args.model or registry.default
    client = registry.client(model)
    skills = project.skills()
    if args.resume:
        session = Session.resume(project.sessions_dir, args.resume, project.system_prompt(skills))
        session.messages[0]["content"] = project.system_prompt(skills, session.mode)
    else:
        session = Session.create(project.sessions_dir, model, project.system_prompt(skills, args.mode), args.mode)
    st = State(project, registry, model, client, skills, session, args.step_cap, project.dispatcher(skills))
    con.print(f"[bold]vaultone-harness[/] model={model} mode={session.mode} workspace={project.workspace}\n"
              f"skills: {len(skills.skills)} loaded, {len(skills.warnings)} skipped · session {session.id} · /help")
    client.activate()
    os.makedirs(vaultone_home(), exist_ok=True)
    try:
        ask = PromptSession(history=FileHistory(os.path.join(vaultone_home(), "repl_history"))).prompt
    except Exception:   # no real console (Git Bash/mintty, a pipe): plain input still works
        ask = input
    last = None
    while True:
        try:
            line = ask(f"{st.session.mode}› ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line.startswith("/"):
            try:
                con.print(handle_command(st, line), markup=False, highlight=False)
            except SystemExit:
                break
            continue
        try:
            res = st.session.run_turn(st.client, st.dispatcher, line, step_cap=st.step_cap,
                                      on_event=render_event(con), handoff_path=project.handoff_path)
        except KeyboardInterrupt:
            con.print("[yellow]interrupted[/]")
            continue
        if res.text:
            con.print(res.text, markup=False, highlight=False)
        if res.stop_reason != "done":
            con.print(f"[yellow]stopped: {res.stop_reason}[/] {escape(res.reason)}")
        last = res
    st.session.close(project.state_path, last)
    con.print(f"[dim]state.md updated · session {st.session.id} saved[/]")
    return 0
