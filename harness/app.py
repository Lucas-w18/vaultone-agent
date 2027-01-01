"""Assemble a working agent from the private home directory.

Everything personal lives in the home (VAULTONE_HOME, default ~/.vaultone):
DELEGATION.md, SOUL.md, USER.md, MEMORY.md, AGENTS.md, state.md, skills/,
sessions/, HANDOFF.md. The engine repo
ships only templates (see `python -m harness init`).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from delegation import DEFAULT_READONLY, Gate

from . import DEFAULTS_DIR, HARNESS_DIR, receipt
from .ads import setup as ads_setup
from .agents import load_agents, role_block
from .board import FILE as BOARD_FILE
from .board import Board
from .browser import available as browser_available
from .hooks import load as load_hooks
from .inbox import DIR as INBOX_DIR
from .inbox import Mailbox
from .instructions import Loaded, find_repo_root, load_identity, load_instructions, read_text, vaultone_home
from .media import config as media_config
from .models import ConfigError, ModelClient, Registry
from .notes import DIR as NOTES_DIR
from .notes import index as notes_index
from .prompt import build_chat_prompt, build_system_prompt, listing
from .room import Room
from .sandbox import load as load_sandbox
from .skills import SkillSet, discover, search_dirs
from .state import _atomic_write, prompt_block
from .tools import Dispatcher

_HUBS: dict = {}
PATH_TOOLS = ("read_file", "write_file", "edit_file", "list_dir", "glob", "grep", "view_image")
# An isolated agent's DELEGATION.md: its own folder and the web, nothing else.
MIND_RULES = """# Rules for an isolated agent (harness/agents.py ISOLATED_TOOLS)
## Do
- read_file: **
- write_file: **
- edit_file: **
- list_dir: **
- glob: **
- grep: **
- view_image: **
- todo_write: *
- web_search: *
- web_fetch: *
- room_read: *
- room_post: *
- room_next: *
"""


def auto_approver(workspace: str, full: bool = False):
    """permissions: auto approves every Ask except a file tool aimed outside the
    agent's own folder (that still needs a human, so unattended it is a no).
    Commands, web, connectors and delegation are approved; with the OS sandbox
    on, commands are confined by Windows instead. permissions: full approves all."""
    from delegation import paths as P

    def approve(call, _reason) -> bool:
        if full or call.name not in PATH_TOOLS:
            return True
        p = (call.arguments or {}).get("path") or "."
        return P.is_within(P.resolve(p, workspace), workspace)
    return approve


def mcp_hub(home: str):
    """One MCP hub per home per process (servers start on first use)."""
    if home not in _HUBS:
        import atexit

        from .mcp import Hub
        _HUBS[home] = hub = Hub(os.path.join(home, "mcp.json"))
        atexit.register(hub.stop)
    return _HUBS[home]


@dataclass
class Project:
    home: str                 # private: personal config + harness-written state
    workspace: str            # the agent's sandbox (default: <home>/workspace)
    models_path: str          # <home>/models.yaml if present, else the engine default

    @classmethod
    def at(cls, home: str | None = None, workspace: str | None = None,
           models_path: str | None = None) -> Project:
        home = os.path.realpath(os.path.expanduser(home or vaultone_home()))
        os.makedirs(home, exist_ok=True)
        from .setup import load_keys, workspace_for  # noqa: PLC0415
        load_keys(home)                                # <home>/.env from `harness setup`
        ws = os.path.expanduser(workspace or workspace_for(home) or os.path.join(home, "workspace"))
        try:
            ws = os.path.realpath(ws)
            os.makedirs(ws, exist_ok=True)
        except (OSError, ValueError):                  # ValueError: a name no folder can have
            raise ConfigError(f"The work folder {ws} can't be opened. Connect its drive, or name another folder: workspace.txt in {home}, or `workspace:` in the agent's file.") from None
        if not models_path:
            personal = os.path.join(home, "models.yaml")
            models_path = personal if os.path.isfile(personal) else os.path.join(DEFAULTS_DIR, "models.yaml")
        return cls(home, ws, os.path.realpath(models_path))

    @property
    def root(self) -> str:           # back-compat name: personal files live in the home
        return self.home

    def _h(self, *p: str) -> str:
        return os.path.join(self.home, *p)

    # ── files in the home ────────────────────────────────────────────────────
    rules_path = property(lambda self: self._h("DELEGATION.md"))
    sessions_dir = property(lambda self: self._h("sessions"))
    handoff_path = property(lambda self: self._h("HANDOFF.md"))
    state_path = property(lambda self: self._h("state.md"))
    gateway_token_path = property(lambda self: self._h("gateway_token"))

    def protected_paths(self) -> tuple[str, ...]:
        """Host-protected (write-Never): the engine, model config and every
        harness-written file. SOUL.md / AGENTS.md / DELEGATION.md are built-in
        Nevers in the gate; USER.md / MEMORY.md / state.md change only through
        their gated tools."""
        return (HARNESS_DIR, self.models_path)

    def own_data(self) -> tuple[str, ...]:
        """As protected as those, but their names are everyday words: "fix memory leak" is no attempt on <home>/memory."""
        return (self.handoff_path, self.sessions_dir, self.state_path,
                self._h("USER.md"), self._h("USER.md.bak"), self._h("MEMORY.md"), self._h(NOTES_DIR), self._h("check_patterns.txt"),
                self.gateway_token_path, self._h("schedule.yaml"), self._h("schedule_state.json"), self._h("running"),
                self._h("agents"), self._h("mcp.json"), self._h("notify.json"), self._h("digest.json"),
                self._h("posting.json"), self._h("posts"),
                self._h("HEARTBEAT.md"), self._h("sessions.db"), self._h("checkpoints"), self._h("model.lock"),
                self._h("model.lock.waiting"),
                self._h("learned-skills"), self._h("learn_state.json"), self._h("lessons.jsonl"), self._h("hooks.json"),
                self._h("sandbox.json"), self._h("terminal.json"), self._h("full_access.json"), self._h("ops"), self._h(INBOX_DIR),
                self._h(BOARD_FILE), self._h(BOARD_FILE + ".lock"), self._h(BOARD_FILE + ".tmp"))

    def private_paths(self) -> tuple[str, ...]:
        """Keep isolated homes and the phone invitation out of tool reads too."""
        return (self._h("minds"), self._h("gateway_token.pair"))

    def full_access(self) -> bool:
        """Has the owner given the main chat full access? Only the main chat: an agent has its own `permissions`."""
        try:
            return json.loads(read_text(self._h("full_access.json"))).get("enabled") is True
        except (OSError, ValueError, AttributeError):
            return False

    def gate(self, everywhere: bool = False) -> Gate:
        # full access opens VaultOne's own code too: the owner wanted it to build its own app (12-30). The gate itself and the rule files stay shut
        prot = tuple(p for p in self.protected_paths() if not (everywhere and p == HARNESS_DIR))
        return Gate(everywhere=everywhere, rules_path=self.rules_path, workspace=self.workspace, protected=prot, everyday=self.own_data(),
                    readable=(self._h("agents"),), private=self.private_paths(),
                    readonly_tools=DEFAULT_READONLY | {"memory_read", "search_sessions", "todo_write", "repo_map",
                                                    "find_tools", "take_role", "studio_jobs"})

    def _repo_root(self) -> str | None:
        """The code repo the workspace sits in, if any — for AGENTS.md walks and
        project skill dirs. The home itself is not treated as a project."""
        root = find_repo_root(self.workspace)
        return None if os.path.normcase(root) == os.path.normcase(self.home) else root

    def skills(self) -> SkillSet:
        root = self._repo_root()
        dirs = search_dirs(root or self.workspace, self.home)
        if root is None:                         # no project: personal + user-level dirs only
            dirs = dirs[3:]
        from .learn import learned_dir  # self-written skills: last, and never trusted
        return discover(dirs + [(learned_dir(self.home), False)])

    def instructions(self) -> Loaded:
        return load_instructions(self.workspace, repo_root=self._repo_root() or self.workspace, home=self.home)

    def identity(self) -> Loaded:
        return load_identity(self.home)

    def system_prompt(self, skills: SkillSet, mode: str = "agent", agent=None,
                      context_tokens: int | None = None) -> str:
        role = role_block(agent, self.workspace, context_tokens) if agent else ""
        if mode == "chat":                   # identity + role + state; no tool rules, no skill index
            return build_chat_prompt("\n\n".join(x for x in (self.identity().text, role,
                                                               prompt_block(self.state_path)) if x))
        instr = "\n\n".join(x for x in (self.identity().text, role, prompt_block(self.state_path),
                                         self.instructions().text, self._agent_index(agent)) if x)
        if agent is None or agent.tools is None or "memory_read" in agent.tools:
            instr = "\n\n".join(x for x in (instr, notes_index(self.home)) if x)
        # the list is only for who can open a skill: six agents without load_skill read it at every start
        listed = skills.index() if agent is None or agent.tools is None or "load_skill" in agent.tools else ""
        return build_system_prompt(self.workspace, instr, listed, mind=bool(agent and agent.isolated))

    def _agent_index(self, agent=None) -> str:
        """Lists the other agents, for the delegate and send tools."""
        if agent is not None and agent.tools is not None and not {"delegate", "send"} & set(agent.tools):
            return ""
        agents, _ = self.agents()
        lines = []
        for a in agents.values():
            if a.isolated or (agent is not None and a.name == agent.name):
                continue
            about = " ".join((a.description or a.role or a.model or "").split())
            about = about if len(about) <= 200 else about[:200].rsplit(" ", 1)[0] + " …"
            lines.append(f"- @{a.name}{f' (runs every {a.every})' if a.every else ''}: {about}")
        if not lines:
            return ""
        if agent is None:
            # said as the first step, with the reason: as a list of what the tools do, three of nine plain sentences reached the right one (12-30)
            return ("## Roles you can take\n\nEach of these has its own instructions, notes and files, which you can't see from here. When a message is about the work of "
                    "one of them, also a question how it stands, your first step is take_role: it shows where everything is. Then do the work, with your own "
                    "permissions. Small talk, a quick fact or one small file needs no role. `delegate` hands over a job that needs no conversation, `send` leaves "
                    "a message for its next run.\n\n" + "\n".join(lines))
        return ("## Other agents (delegate: an answer now; send: a message for a scheduled one)\n\n"
                + "\n".join(lines))

    def dispatcher(self, skills: SkillSet, approve=lambda _call, _reason: False, agent=None, cls=Dispatcher,
                   depth: int = 0, as_owner: bool = False, everywhere: bool = False,
                   checks_only: bool = False) -> Dispatcher:
        """agent: its tool list limits what is offered; permissions: auto approves
        every Ask (Nevers, the built-in ones included, still refuse). A delegated
        agent (depth 1) cannot delegate again, send messages or use the board: its answer goes to its caller.
        as_owner: commands run as you and not as the sandbox account: for a chat you sit at. everywhere: its files may be anywhere (full access)."""
        if agent is not None and agent.auto:
            approve = auto_approver(self.workspace, full=agent.permissions == "full")
        if checks_only:  # A folder look must not load Playwright or start connectors.
            return cls(self.workspace, self.gate(everywhere), approve=approve, web=True,
                       allowed_tools=agent.tools if agent is not None else None)
        return cls(self.workspace, self.gate(everywhere), approve=approve, skills=skills,
                   memory_dir=self.home, state_path=self.state_path,
                   allowed_tools=agent.tools if agent is not None else None,
                   web=True, sessions_home=self.home, mcp=mcp_hub(self.home), skill_home=self.home,
                   posts_home=None if agent is not None and agent.isolated else self.home,
                   agent_name=agent.name if agent is not None else "",
                   hooks=load_hooks(self.home), sandbox=None if as_owner else load_sandbox(self.home), browser=browser_available(),
                   media=(m := media_config(self.home)), ads=ads_setup(m),
                   delegate_fn=self._delegate(approve) if depth == 0 else None,
                   role_fn=self.role if depth == 0 and agent is None else None,
                   mail=self._mailbox(agent) if depth == 0 else None,
                   board=self._board(agent) if depth == 0 else None,
                   room=Room(os.path.dirname(os.path.dirname(self.home)), agent.room, agent.name) if agent is not None and agent.room else None)

    def _board(self, agent=None) -> Board | None:
        if agent is not None and agent.isolated:
            return None
        return Board(self.home, agent.name if agent is not None else "")

    def _mailbox(self, agent=None) -> Mailbox | None:
        if agent is not None and agent.isolated:
            return None
        return Mailbox(self.home, agent.name if agent is not None else "", lambda: self.agents()[0])

    def role(self, name: str) -> str:
        """An agent's instructions and notes for the session that asks: one conversation in many roles. It gets no tools and no
        permissions with it, and a sealed agent can't be played."""
        agents, _ = self.agents()
        open_to = [n for n, a in agents.items() if not a.isolated]
        if name not in open_to:
            raise LookupError(f"no role {name!r}; there are: {', '.join(open_to) or 'none'}")
        a = agents[name]
        proj = self.for_agent(a)
        out = [f"You now work as {name}, in this conversation and with your own permissions. What it says about a schedule or a run of its own is not for you.",
               role_block(a, proj.workspace) or "(it has no instructions of its own)"]
        if a.workspace:
            out.append(f"## Its files\n\n{proj.workspace}: {listing(proj.workspace)}\nOpen what this job needs, by full path.")
        return "\n\n".join(out)

    def _delegate(self, approve):
        """delegate(agent, task): run @agent on the task in a fresh session and
        return its final answer. Its own tools and permissions apply; an Ask it
        meets goes to the caller's approver (auto agents approve their own)."""
        def run(name: str, task: str) -> str:
            from .sessions import Session
            agents, _ = self.agents()
            a = agents.get(name)
            if a is not None and a.isolated:
                raise PermissionError(f"@{name} is isolated: no other agent can talk to it")
            if a is None:
                raise LookupError(f"no agent @{name}; agents: {', '.join('@' + n for n in agents) or 'none'}")
            proj = self.for_agent(a)
            skills = proj.skills()
            client = proj.client(a.model)
            if hasattr(client, "activate"):
                client.activate()
            d = None if a.mode == "chat" else proj.dispatcher(skills, approve=approve, agent=a, depth=1)
            s = Session.create(proj.sessions_dir, f"@{a.name}",
                               proj.system_prompt(skills, a.mode, a, client.cfg.context_length), mode=a.mode)
            from .gpu import between_steps

            def on_event(kind, data):
                if kind == "thinking" and data.get("step", 1) > 1:
                    between_steps(client)
            res = s.run_turn(client, d, task, on_event=on_event)
            said = f"@{a.name} finished ({res.stop_reason}):\n{res.text.strip()}"
            if d is None:
                return said
            return (f"{said}\n\n[What the harness saw @{a.name} do; written by code, not by @{a.name}. Where the words above say more than this, it is not shown "
                    f"to be done: check it or say so.]\n{receipt.of(d.log, proj.workspace)}")
        return run

    # ── agents (<home>/agents/*.md) ──────────────────────────────────────────
    def agents(self):
        return load_agents(self.home)

    def for_agent(self, agent) -> Project:
        """The same home with the agent's own workspace, if it names one."""
        if agent is None or not agent.workspace:
            return self
        if agent.isolated:
            from .agents import mind_home
            p = Project.at(mind_home(self.home, agent.name), agent.workspace, self.models_path)
            if not os.path.isfile(p.rules_path):
                _atomic_write(p.rules_path, MIND_RULES)
            return p
        return Project.at(self.home, agent.workspace, self.models_path)

    def registry(self) -> Registry:
        return Registry.load(self.models_path)

    def client(self, model: str | None = None) -> ModelClient:
        return self.registry().client(model)
