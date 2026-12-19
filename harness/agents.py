"""Agents: one markdown file each in <home>/agents/, like a custom GPT.

    ~/.vaultone/agents/income.md
    ---
    model: test_model               # entry or alias in models.yaml (default: the default model)
    mode: agent                     # agent (tools, gated) | chat (no tools)
    permissions: auto               # ask: Asks go to you | auto: Asks approved, except files outside its folder | full: all Asks approved; Nevers always hold
    tools: [read_file, write_file, edit_file, list_dir, glob, grep]   # optional: only these tools
    workspace: income-work          # optional: its own sandbox (relative = inside the home)
    every: 1d                       # optional, with task: `harness wake` runs it on a schedule
    task: Rank the new products in research/inbox and write the top 5 to drafts/today.md.
    isolated: true                  # optional: a sealed agent (see below)
    ---
    The role, in plain words. Added to the system prompt after SOUL.md.

In the phone gateway an agent shows in the model list as @name. Picking it
sets the model, mode, workspace, tools and permissions in one go.

isolated: true seals an agent off, both ways. It lives in its own home,
<home>/minds/<name>/ (files/, sessions/, state, handoff, rules), so nothing
shared reads it: not other agents (their gate makes minds/ private), not
session search, not the learning pass, not delegation. It sees none of the
shared identity, memory or skills, and it gets only file tools inside its own
folder plus web search/fetch (ISOLATED_TOOLS, a ceiling in code). If it is
poisoned, the only thing it can reach is itself.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import yaml

from .loop import MODES

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
PERMISSIONS = ("ask", "auto", "full")
ISOLATED_TOOLS = ("read_file", "write_file", "edit_file", "list_dir", "glob", "grep", "view_image",
                  "todo_write", "web_search", "web_fetch")


def mind_home(home: str, name: str) -> str:
    """Where an isolated agent lives."""
    return os.path.join(home, "minds", name)
_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)


@dataclass
class Agent:
    name: str
    role: str = ""
    model: str | None = None
    mode: str = "agent"
    permissions: str = "ask"
    tools: tuple | None = None
    workspace: str | None = None
    every: str | None = None
    task: str | None = None
    memory: tuple = ()                 # files in its workspace loaded into every session
    isolated: bool = False             # sealed: own home under <home>/minds/<name>, ISOLATED_TOOLS only
    path: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def auto(self) -> bool:
        return self.permissions in ("auto", "full")


def parse(path: str) -> Agent:
    name = os.path.splitext(os.path.basename(path))[0].lower()
    if not NAME_RE.match(name):
        raise ValueError(f"bad agent name {name!r} (a-z, 0-9, - and _)")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = _FRONT.match(text)
    meta, body = (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, text)
    if not isinstance(meta, dict):
        raise ValueError("front matter must be key: value lines")
    known = {"model", "mode", "permissions", "tools", "workspace", "every", "task", "memory", "isolated"}
    a = Agent(name, body.strip(), path=path, extra={k: v for k, v in meta.items() if k not in known})
    a.model = str(meta["model"]) if meta.get("model") else None
    a.mode = str(meta.get("mode") or "agent")
    a.permissions = str(meta.get("permissions") or "ask")
    if a.mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if a.permissions not in PERMISSIONS:
        raise ValueError(f"permissions must be one of {PERMISSIONS}")
    if meta.get("tools") is not None:
        if not isinstance(meta["tools"], list) or not all(isinstance(t, str) for t in meta["tools"]):
            raise ValueError("tools must be a list of tool names")
        a.tools = tuple(meta["tools"])
    if meta.get("memory") is not None:
        if not isinstance(meta["memory"], list) or not all(isinstance(t, str) for t in meta["memory"]):
            raise ValueError("memory must be a list of file names in the agent's workspace")
        a.memory = tuple(meta["memory"])
    if meta.get("workspace"):
        ws = os.path.expanduser(str(meta["workspace"]))
        home = os.path.dirname(os.path.dirname(os.path.abspath(path)))
        a.workspace = os.path.realpath(ws if os.path.isabs(ws) else os.path.join(home, ws))
    if meta.get("isolated") not in (None, False):
        if meta["isolated"] is not True:
            raise ValueError("isolated must be true or false")
        if meta.get("workspace"):
            raise ValueError("an isolated agent's folder is <home>/minds/<name>/files; remove workspace")
        if a.permissions == "full":
            raise ValueError("an isolated agent cannot have permissions: full")
        extra = set(a.tools or ()) - set(ISOLATED_TOOLS)
        if extra:
            raise ValueError(f"an isolated agent can only have {', '.join(ISOLATED_TOOLS)}; "
                             f"not {', '.join(sorted(extra))}")
        a.tools = a.tools or ISOLATED_TOOLS
        a.isolated = True
        a.workspace = os.path.join(os.path.realpath(mind_home(os.path.dirname(os.path.dirname(
            os.path.abspath(path))), name)), "files")
    if bool(meta.get("every")) != bool(meta.get("task")):
        raise ValueError("every and task go together")
    if meta.get("every"):
        from .scheduler import parse_every
        parse_every(meta["every"])                       # fail at load, not at 3 a.m.
        a.every, a.task = str(meta["every"]), str(meta["task"])
    return a


def load_agents(home: str) -> tuple[dict[str, Agent], list[str]]:
    """Every valid agent in <home>/agents, plus a warning per file skipped."""
    d = os.path.join(home, "agents")
    agents, warnings = {}, []
    if not os.path.isdir(d):
        return agents, warnings
    for f in sorted(os.listdir(d)):
        if not f.endswith(".md") or f.lower() == "readme.md":
            continue
        try:
            a = parse(os.path.join(d, f))
            agents[a.name] = a
        except (OSError, ValueError, yaml.YAMLError) as e:
            warnings.append(f"agents/{f}: {e}")
    return agents, warnings


MEMORY_CHARS = 6000                    # per file; a long journal shows its newest end


def role_block(a: Agent, workspace: str | None = None) -> str:
    out = f"## Your role: {a.name}\n\n{a.role}" if a.role else ""
    root = a.workspace or workspace
    for name in a.memory if root else ():
        p = os.path.join(root, name)
        if not os.path.isfile(p):
            continue
        text = open(p, encoding="utf-8", errors="replace").read().strip()
        if len(text) > MEMORY_CHARS:
            text = "[... older part not shown; read the file for it]\n" + text[-MEMORY_CHARS:]
        out += f"\n\n## Your memory: {name}\n\n{text or '(empty)'}"
    return out
