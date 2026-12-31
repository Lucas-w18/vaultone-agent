"""The owner's gates, in plain words, for the phone: what agents do alone, what they ask about, what they never do.

DELEGATION.md stays the one source: this reads it and changes single rules in it, the way `vaultone permissions set`
does. Of the narrow rules (one file, one command) those that allow are listed and can be taken back; the refusals are counted.
"""
from __future__ import annotations

import dataclasses
import importlib
import os
import tempfile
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
    whole = {f"{t}:{g}" for tools in things().values() for t in tools for g in ("*", "**")}
    return {"things": rows, "never": len(rules["Never"]) - wide,
            "allowed": [r[2:].strip() for r in rules["Do"] if r[2:].replace(" ", "") not in whole]}


def change(home: str, label: str, to: str) -> dict:
    tools = things().get(label)
    if tools is None or to not in ("do", "ask", "never"):
        raise ValueError("unknown rule")
    path = Path(home, "DELEGATION.md")
    text = path.read_text(encoding="utf-8")
    for tool, glob in tools.items():
        text = set_rule(text, tool, glob, to)
    _save(path, text)
    return view(home)


def _save(path: Path, text: str) -> None:
    before = path.read_text(encoding="utf-8")
    if text != before:
        path.with_suffix(".md.bak").write_text(before, encoding="utf-8", newline="\n")
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)


def always(gate, tool: str, args: dict) -> tuple[str, str] | None:
    """The one narrow rule that lets this same action run without asking: this command, this file, this website. None where no
    such rule would help: a stricter one stands in the file, or the text holds a `*`, which in a rule would allow more than was seen."""
    subject = next((str(args[k]) for k in ("command", "path", "url", "to") if isinstance(args.get(k), str) and args[k].strip()), "")
    glob = " ".join(subject.split())
    if tool.startswith("web_") or tool == "browse":
        parts = glob.split("/")
        glob = "/".join(parts[:3]) + "/" if len(parts) > 2 and parts[0] in ("http:", "https:") else ""
    elif "\n" in subject.strip():
        return None
    if not glob or len(glob) > 300 or any(c in glob for c in "*?["):
        return None
    if tool.startswith("web_") or tool == "browse":
        glob += "*"
    if "path" in args and "command" not in args:
        glob = glob.replace("\\", "/")
    try:
        text = Path(gate.rules_path).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as d:             # asked of the real gate, not guessed
            trial = Path(d, "rules.md")
            trial.write_text(set_rule(text, tool, glob, "do"), encoding="utf-8")
            ok = dataclasses.replace(gate, rules_path=str(trial)).check(tool, args) == "do"
    except OSError:
        return None
    return (tool, glob) if ok else None


def allow(path: str, tool: str, glob: str) -> None:
    _save(Path(path), set_rule(Path(path).read_text(encoding="utf-8"), tool, glob, "do"))


def forget(home: str, rule: str) -> dict:
    """Take back one narrow rule that allows."""
    path, part, kept = Path(home, "DELEGATION.md"), "", []
    if rule not in view(home)["allowed"]:
        raise ValueError("that rule is not there any more")
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            part = line[3:].strip()
        if not (part == "Do" and line.strip().startswith("-") and line.strip()[1:].strip() == rule):
            kept.append(line)
    _save(path, "\n".join(kept) + "\n")
    return view(home)
