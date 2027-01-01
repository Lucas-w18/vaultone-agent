"""Agents: one markdown file each in <home>/agents/, like a custom GPT.

    ~/.vaultone/agents/income.md
    ---
    model: test_model               # entry or alias in models.yaml (default: the default model)
    mode: agent                     # agent (tools, gated) | chat (no tools)
    permissions: auto               # ask: Asks go to you | auto: Asks approved, except files outside its folder | full: all Asks approved; Nevers always hold
    tools: [read_file, write_file, edit_file, list_dir, glob, grep]   # optional: only these tools
    workspace: income-work          # optional: its own sandbox (relative = inside the home)
    on: {folder: incoming/*.pdf}    # optional, with task: wake when a file settles
    every: 1d                       # optional, with task: `harness wake` runs it on a schedule
    task: Rank the new products in research/inbox and write the top 5 to drafts/today.md.
    isolated: true                  # optional: a sealed agent (see below)
    room: den                       # optional, sealed agents: those with the same word share a board (room.py)
    gpu_hours: 1.5                  # optional: hours of the graphics card in a day for its scheduled runs; a room shares them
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

A Claude Code subagent file (.claude/agents/*.md) works as is: `description` is kept, `tools: Read, Grep, Glob`
becomes the matching harness tools, `model: inherit` (or a Claude model alias) means the default model, and its
other keys (color, permissionMode) are ignored: the gate decides permissions.
"""
from __future__ import annotations

import graphlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .inbox import USER_NAMES
from .instructions import read_text
from .loop import MODES
from .room import TOOLS as ROOM_TOOLS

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
    description: str = ""              # what it is for, shown where agents are listed
    memory: tuple = ()                 # files in its workspace loaded into every session
    isolated: bool = False             # sealed: own home under <home>/minds/<name>, ISOLATED_TOOLS only
    room: str = ""                     # sealed agents with the same one share a board
    gpu_hours: float = 0.0             # of the card in 24 hours for scheduled runs, 0: no limit
    path: str = ""
    extra: dict = field(default_factory=dict)
    on: tuple[tuple[str, str], ...] = ()
    at: str = ""

    @property
    def auto(self) -> bool:
        return self.permissions in ("auto", "full")

    def about(self) -> str:
        """What it does, short enough for a menu: a list of bare names left the owner asking which one to take (12-30)."""
        first = re.split(r"[.:;(]", " ".join((self.description or self.role).split()), maxsplit=1)[0]
        first = re.sub(r"^(You are|You) (an? |the )?", "", first)
        first = first[:1].upper() + first[1:]
        return first if len(first) <= 46 else first[:46].rsplit(" ", 1)[0].rstrip(",") + "…"


# a Claude Code subagent's model: run it on the default model
DEFAULT_MODEL_ALIASES = ("", "inherit", "sonnet", "opus", "haiku", "fable")


def _tools(value) -> tuple:
    """A list of tool names, or Claude Code's comma-separated string with its tool names."""
    from .skills import TOOL_ALIASES
    aliases = {**TOOL_ALIASES, "webfetch": "web_fetch", "websearch": "web_search", "todowrite": "todo_write",
               "task": "delegate"}
    names = [t.strip() for t in value.split(",")] if isinstance(value, str) else value
    if not isinstance(names, list) or not all(isinstance(t, str) for t in names):
        raise ValueError("tools must be a list of tool names")
    return tuple(dict.fromkeys(aliases.get(t.lower(), t) for t in names if t))


def _read_front(text: str) -> tuple[dict, str]:
    m = _FRONT.match(text)
    meta, body = (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, text)
    if not isinstance(meta, dict):
        raise ValueError("front matter must be key: value lines")
    return meta, body


def _apply_basics(a: Agent, meta: dict) -> None:
    a.description = str(meta.get("description") or "")
    model = str(meta.get("model") or "")
    a.model = None if model.lower() in DEFAULT_MODEL_ALIASES else model
    a.mode = str(meta.get("mode") or "agent")
    a.permissions = str(meta.get("permissions") or "ask")
    if a.mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if a.permissions not in PERMISSIONS:
        raise ValueError(f"permissions must be one of {PERMISSIONS}")
    if meta.get("tools") is not None:
        a.tools = _tools(meta["tools"])
    if meta.get("memory") is not None:
        if not isinstance(meta["memory"], list) or not all(isinstance(t, str) for t in meta["memory"]):
            raise ValueError("memory must be a list of file names in the agent's workspace")
        a.memory = tuple(meta["memory"])


def _seal(a: Agent, meta: dict, home: str) -> None:
    """Make an isolated agent: its own folder under <home>/minds and only ISOLATED_TOOLS."""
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
    if a.room:
        a.tools = (*a.tools, *ROOM_TOOLS)
    a.isolated = True
    a.workspace = os.path.join(os.path.realpath(mind_home(home, a.name)), "files")


def triggers(meta: dict) -> tuple[tuple[str, str], ...]:
    # YAML 1.1 reads the unquoted key on as True.
    raw = meta.get("on", meta.get(True, []))
    items = []
    for entry in raw if isinstance(raw, list) else [raw]:
        if not isinstance(entry, dict) or len(entry) != 1:
            raise ValueError("on expects a folder, page or after entry, or a list of them")
        kind, value = next(iter(entry.items()))
        if kind not in ("folder", "page", "after") or not isinstance(value, str) or not value.strip():
            raise ValueError("on needs folder, page or after with a nonempty value")
        value = value.strip()
        if kind == "after":
            value = value.removeprefix("@")
            if not NAME_RE.fullmatch(value):
                raise ValueError("after needs an agent name")
        if kind == "page" and not re.match(r"https?://\S+$", value):
            raise ValueError("page needs an http or https URL")
        items.append((kind, value))
    return tuple(dict.fromkeys(items))


def clock_time(meta: dict) -> str:
    value = meta.get("at", "")
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 1440:
        value = f"{value // 60:02}:{value % 60:02}"  # YAML also reads 12:30 as minutes
    if value != "" and not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", str(value)):
        raise ValueError("at needs a local time like 08:30")
    return str(value)


def after_cycle(graph: dict) -> list[str]:
    try:
        graphlib.TopologicalSorter(graph).prepare()
    except graphlib.CycleError as e:
        return e.args[1]
    return []


def _apply_schedule(a: Agent, meta: dict) -> None:
    a.on, a.at = triggers(meta), clock_time(meta)
    if ("after", a.name) in a.on:
        raise ValueError(f"after cycle: {a.name} -> {a.name}")
    if bool(meta.get("every") or a.at or a.on) != bool(meta.get("task")):
        raise ValueError("a schedule (every, at or on) and task go together")
    if meta.get("every"):
        from .scheduler import parse_every
        parse_every(meta["every"])
        a.every = str(meta["every"])
    if meta.get("task"):
        a.task = str(meta["task"])


def parse(path: str, *, text: str | None = None) -> Agent:
    name = os.path.splitext(os.path.basename(path))[0].lower()
    if not NAME_RE.match(name):
        raise ValueError(f"bad agent name {name!r} (a-z, 0-9, - and _)")
    if name in USER_NAMES:
        raise ValueError(f"the name {name!r} is taken: it is how agents address you")
    if text is None:
        text = read_text(path)
    meta, body = _read_front(text)
    known = {"model", "mode", "permissions", "tools", "workspace", "every", "task", "memory", "isolated",
             "name", "description", "on", True, "at", "room", "gpu_hours"}
    a = Agent(name, body.strip(), path=path, extra={k: v for k, v in meta.items() if k not in known})
    _apply_basics(a, meta)
    home = os.path.dirname(os.path.dirname(os.path.abspath(path)))
    if meta.get("workspace"):
        ws = os.path.expanduser(str(meta["workspace"]))
        a.workspace = os.path.realpath(ws if os.path.isabs(ws) else os.path.join(home, ws))
    if meta.get("room") is not None:
        a.room = str(meta["room"])
        if not NAME_RE.match(a.room) or meta.get("isolated") is not True:
            raise ValueError("room is a word of a-z, 0-9, - and _, for agents with isolated: true")
    if meta.get("gpu_hours") is not None:
        a.gpu_hours = meta["gpu_hours"]
        if isinstance(a.gpu_hours, bool) or not isinstance(a.gpu_hours, int | float) or not 0 < a.gpu_hours <= 24:
            raise ValueError("gpu_hours is a number of hours a day, like 1.5")
    if meta.get("isolated") not in (None, False):
        _seal(a, meta, home)
    _apply_schedule(a, meta)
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
    graph = {n: [v for k, v in a.on if k == "after"] for n, a in agents.items()}
    while cycle := after_cycle(graph):
        warnings.append("after cycle: " + " -> ".join(cycle))
        for name in cycle[:-1]:
            del graph[name], agents[name]
    return agents, warnings


def role_block(a: Agent, workspace: str | None = None, context_tokens: int | None = None) -> str:
    """The agent's role and its memory files, each shown within its share of the context."""
    from .memory_files import budget, view
    out = f"## Your role: {a.name}\n\n{a.role}" if a.role else ""
    root = a.workspace or workspace
    limit = budget(context_tokens, len(a.memory))
    for name in a.memory if root else ():
        p = os.path.join(root, name)
        if not os.path.isfile(p):
            continue
        text = Path(p).read_text(encoding="utf-8", errors="replace").strip()
        out += f"\n\n## Your memory: {name}\n\n{view(text, limit) or '(empty)'}"
    return out
