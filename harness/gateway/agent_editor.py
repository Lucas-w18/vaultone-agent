"""Make and edit agents from the phone: a form in, an agents/<name>.md file out.

    view(agent)          -> the form's fields
    save(project, form)  -> writes <home>/agents/<name>.md (validated by parsing it back)
    delete(project, name)
    draft(client, text)  -> a few sentences in, every field filled in by a local model

The form speaks plain words (can act / can run programs / works on its own /
runs every day); this module turns them into the file's settings. Only a
logged-in human reaches it: agents cannot write agent files (host-protected).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import yaml

from ..agents import ISOLATED_TOOLS, NAME_RE, Agent, after_cycle, parse, triggers

FILE_TOOLS = ("read_file", "view_image", "write_file", "edit_file", "list_dir", "glob", "grep", "load_skill", "memory_read",
              "search_sessions", "todo_write", "repo_map", "send", "ask_user",
              "board_list", "board_claim", "board_finish")
WEB_TOOLS = ("web_search", "web_fetch", "browse", "browser_act")
MEDIA_TOOLS = ("generate_image", "generate_video", "make_ad", "film_from_3d")
EVERY = {"hourly": "1h", "daily": "1d", "weekly": "7d"}
BRAINS = {"everyday": ("agent",), "coding": ("code",), "deep": ("reason",), "fast": ("fast",),
          "uncensored": ("uncensored",), "uncensored-deep": ("unbound",)}
LIMITS = {"description": 300, "role": 8000, "task": 2000, "workspace": 400}

DRAFT_PROMPT = """Design an AI agent from this request:

\"\"\"{text}\"\"\"

Reply with ONLY a JSON object:
{{"name": "<2-3 words, lowercase, hyphens, e.g. product-ideas>",
  "description": "<one short sentence: what it does>",
  "role": "<the agent's instructions, written to it: 'You are ...'. 4-8 sentences: its purpose, how it works step by step, the style of its output, what it must avoid>",
  "brain": "<one of: everyday, coding, deep, fast, uncensored, uncensored-deep>",
  "can_act": <true if it must read or write files, else false>,
  "commands": <true only if it must run programs or scripts, else false>,
  "web": <true if it needs to search or read the web, else false>,
  "media": <true if it makes images or video, else false>,
  "auto": <true if it should work without asking permission, usually true when it runs on a schedule>,
  "schedule": "<one of: none, hourly, daily, weekly>",
  "task": "<if scheduled: what it does each run, one or two sentences; else empty>"}}"""


class FormError(ValueError):
    pass


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", (text or "").lower()).strip("-_")
    return s[:40].strip("-_")


def view(a: Agent) -> dict:
    every = next((k for k, v in EVERY.items() if v == a.every), "custom" if a.every else "")
    return {"on": [{k: v} for k, v in a.on], "at": a.at, "name": a.name, "description": a.description, "role": a.role,
            "model": a.model or "", "can_act": a.mode == "agent",
            "commands": a.mode == "agent" and (a.tools is None or "bash" in a.tools),
            "web": a.mode == "agent" and (a.tools is None or "web_fetch" in a.tools),
            "media": a.mode == "agent" and (a.tools is None or "generate_image" in a.tools),
            "auto": a.auto, "every": every, "every_raw": a.every or "", "task": a.task or "",
            "workspace": a.workspace or "", "isolated": a.isolated, "memory": list(a.memory),
            "tools": list(a.tools) if a.tools is not None else None}


def _front(path: str) -> dict:
    """The front matter of an agent file as written ({} if unreadable)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
        return yaml.safe_load(text.split("---", 2)[1]) or {} if text.startswith("---") else {}
    except (OSError, IndexError, yaml.YAMLError):
        return {}


def _text(form: dict, key: str) -> str:
    v = form.get(key)
    v = "" if v is None else str(v).strip()
    if len(v) > LIMITS.get(key, 200):
        raise FormError(f"{key} is too long (max {LIMITS[key]} characters)")
    return v


def save(project, registry, form: dict) -> Agent:
    """Write an agent file from the phone's form; the file must load like a hand-written one."""
    name, original, d = _names(project, form)
    path = os.path.join(d, name + ".md")
    model = _text(form, "model")
    if model and model not in registry.models and model not in registry.aliases:
        raise FormError(f"unknown model {model!r}")
    desc, role, task, ws = _text(form, "description"), _text(form, "role"), _text(form, "task"), _text(form, "workspace")
    role = role or desc
    if not role:
        raise FormError("describe what the agent should do")
    front: dict = {"description": desc} if desc else {}
    if model:
        front["model"] = model
    front["mode"] = "agent" if form.get("can_act") else "chat"
    front["permissions"] = "auto" if form.get("auto") else "ask"
    if ws:
        if not os.path.isabs(ws):
            raise FormError("the folder must be a full path, like C:/dev/my-project")
        front["workspace"] = ws.replace("\\", "/")
    old_path = os.path.join(d, (original or name) + ".md")
    old = _front(old_path) if original else {}
    _apply_tools(front, form, old, old_path)
    _keep_hidden(front, old)
    _apply_schedule(front, form, old, task)
    if "on" in front:
        graph = {n: [v for k, v in a.on if k == "after"] for n, a in project.agents()[0].items() if n != original}
        graph[name] = [v for k, v in triggers(front) if k == "after"]
        if cycle := after_cycle(graph):
            raise FormError("after cycle: " + " -> ".join(cycle))
    agent = _write(path, front, role)
    if original and original != name:
        renamed = os.path.join(d, original + ".md")
        if os.path.isfile(renamed):
            os.remove(renamed)
    return agent


def _names(project, form: dict) -> tuple[str, str, str]:
    """(new name, name it had before or '', agents folder), checked."""
    name = slug(str(form.get("name") or ""))
    if not name or not NAME_RE.match(name):
        raise FormError("give the agent a name (letters, numbers, - or _)")
    original = slug(str(form.get("original") or ""))
    d = os.path.join(project.home, "agents")
    os.makedirs(d, exist_ok=True)
    if name != original and os.path.exists(os.path.join(d, name + ".md")):
        raise FormError(f"there is already an agent called {name}")
    return name, original, d


def _apply_tools(front: dict, form: dict, old: dict, old_path: str) -> None:
    """The tool list from the form's checkboxes, unless they are as the phone showed them for the
    loaded agent: the form only knows 4 checkboxes, so an exact hand-made list stays."""
    if front["mode"] == "agent" and not form.get("commands"):
        front["tools"] = (list(FILE_TOOLS) + (list(WEB_TOOLS) if form.get("web") else [])
                          + (list(MEDIA_TOOLS) if form.get("media") else []))
        if old.get("isolated"):
            front["tools"] = [t for t in front["tools"] if t in ISOLATED_TOOLS]
    try:
        shown = view(parse(old_path)) if old else None
    except Exception:
        shown = None
    if shown is None or any(bool(form.get(k)) != bool(shown[k]) for k in ("can_act", "commands", "web", "media")):
        return
    if "tools" in old:
        front["tools"] = old["tools"]
    else:                                      # no list = the default (an isolated agent's: its sealed set)
        front.pop("tools", None)


def _keep_hidden(front: dict, old: dict) -> None:
    """Fields the form does not show stay as written; isolated keeps a mind sealed in its own home."""
    for k in ("memory", "isolated"):
        if k in old:
            front[k] = old[k]
    if old.get("isolated"):
        front.pop("workspace", None)


def _apply_schedule(front: dict, form: dict, old: dict, task: str) -> None:
    every = str(form.get("every") or "")
    try:
        on = triggers(form if "on" in form else old)
    except ValueError as e:
        raise FormError(str(e)) from None
    if on:
        front["on"] = [{k: v} for k, v in on]
    if form.get("at") and "at" in old:
        front["at"] = old["at"]
    if every == "custom" and old.get("every"):   # e.g. 6h: not one of the form's choices, kept as written
        if not task:
            raise FormError("say what it should do each time it runs")
        front["every"], front["task"] = old["every"], task
        return
    if not every and not on and "at" not in front:
        if form.get("scheduled"):
            raise FormError("choose a time or enter an event")
        return
    if every and every not in EVERY:
        raise FormError("schedule must be hourly, daily or weekly")
    if not task:
        raise FormError("say what it should do each time it runs")
    if front["mode"] != "agent":
        raise FormError("a scheduled agent needs 'Can do things' on, or its work goes nowhere")
    front["task"] = task
    if every:
        front["every"] = EVERY[every]


def _write(path: str, front: dict, role: str) -> Agent:
    """Validate under the final name before replacing a working agent."""
    text = "---\n" + yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=1000) + "---\n" + role + "\n"
    tmp = path + ".tmp"
    try:
        agent = parse(path, text=text)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        return agent
    except Exception as e:
        raise FormError(f"could not save: {e}") from None


def delete(project, name: str) -> None:
    name = slug(name)
    path = os.path.join(project.home, "agents", name + ".md")
    if not name or not os.path.isfile(path):
        raise FormError("no such agent")
    os.remove(path)


def brain_to_model(brain: str, registry) -> str:
    """'coding' -> the first enabled model whose name says code; else the default."""
    for key in BRAINS.get(brain, ()):
        for n, m in registry.models.items():
            if m.enabled and key in n.lower():
                return n
    return registry.default or ""


def draft(client, registry, text: str) -> dict:
    text = (text or "").strip()[:1500]
    if not text:
        raise FormError("write a few sentences about what the agent should do")
    r = client.complete([{"role": "user", "content": DRAFT_PROMPT.format(text=text)}], [])
    if r.error:
        raise FormError(f"the model could not draft it: {r.error}")
    m = re.search(r"\{.*\}", r.text or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    if not isinstance(d, dict) or not d.get("role"):
        raise FormError("the model's draft was unreadable; try again or fill it in yourself")
    sched = str(d.get("schedule") or "none")
    can_act = bool(d.get("can_act")) or sched in EVERY
    return {"name": slug(str(d.get("name") or "")) or "my-agent",
            "description": str(d.get("description") or "")[:LIMITS["description"]],
            "role": str(d.get("role") or "")[:LIMITS["role"]],
            "model": brain_to_model(str(d.get("brain") or "everyday"), registry),
            "can_act": can_act, "commands": bool(d.get("commands")) and can_act,
            "web": bool(d.get("web")) and can_act,
            "media": bool(d.get("media")) and can_act,
            "auto": bool(d.get("auto")) or sched in EVERY,
            "every": sched if sched in EVERY else "", "task": str(d.get("task") or "")[:LIMITS["task"]]}
