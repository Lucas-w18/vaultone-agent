"""The owner's gates, in plain words, for the phone: what agents do alone, what they ask about, what they never do.

DELEGATION.md stays the one source: this reads it and changes single rules in it, the way `vaultone permissions set`
does. Narrow rules (one file, one command) are counted, not listed; they are edited in the file.
"""
from __future__ import annotations

import importlib
import os
from pathlib import Path

from ..setup import SECTIONS, parse, set_rule

# what it means -> the tools it stands for, with the rule that covers all of their use
THINGS = {
    "Read files": {"read_file": "**", "list_dir": "**", "glob": "**", "grep": "**"},
    "Write and change files": {"write_file": "**", "edit_file": "**"},
    "Run commands on the PC": {"bash": "*"},
    "Search and read the web": {"web_search": "*", "web_fetch": "*", "browse": "*"},
    "Click and type on web pages": {"browser_act": "*"},
    "Make pictures, video, music and 3D": {"generate_image": "*", "generate_video": "*", "generate_music": "*",
                                          "generate_3d": "*", "make_ad": "*", "film_from_3d": "*", "film_brief": "*",
                                          "generate_voice": "*", "generate_sound": "*"},
    "Message other agents": {"send": "*"},
    "Hand work to another agent": {"delegate": "*"},
    "Change its own notes and memory": {"memory_write": "*", "state_update": "*", "skill_write": "*"},
}


def things() -> dict[str, dict[str, str]]:
    out = dict(THINGS)
    for name in ("posting", "store"):               # parts that some installs don't have
        try:
            out |= importlib.import_module(f"harness.{name}").GATES
        except (ImportError, AttributeError):
            continue
    return out


def _state(rules: dict[str, list[str]], tool: str, glob: str) -> str:
    for section in reversed(SECTIONS):              # the strictest rule wins
        if any(r[2:].replace(" ", "") in (f"{tool}:{glob}", f"{tool}:*", f"{tool}:**") for r in rules[section]):
            return section.lower()
    return "ask"                                    # what the gate does with a call no rule matches


def view(home: str) -> dict:
    _, rules = parse(Path(home, "DELEGATION.md").read_text(encoding="utf-8"))
    rows, wide = [], 0
    for label, tools in things().items():
        states = {_state(rules, t, g) for t, g in tools.items()}
        rows.append({"label": label, "state": states.pop() if len(states) == 1 else "mixed"})
        wide += sum(r[2:].replace(" ", "") in (f"{t}:*", f"{t}:**") for r in rules["Never"] for t in tools)
    return {"things": rows, "never": len(rules["Never"]) - wide}


def change(home: str, label: str, to: str) -> dict:
    tools = things().get(label)
    if tools is None or to not in ("do", "ask", "never"):
        raise ValueError("unknown rule")
    path = Path(home, "DELEGATION.md")
    before = text = path.read_text(encoding="utf-8")
    for tool, glob in tools.items():
        text = set_rule(text, tool, glob, to)
    if text != before:
        path.with_suffix(".md.bak").write_text(before, encoding="utf-8", newline="\n")
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    return view(home)
