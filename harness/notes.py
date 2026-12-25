"""What agents remember across sessions, as a tree: a short part every session loads, and notes it opens when needed.

    <home>/USER.md, MEMORY.md     loaded into every session
    <home>/memory/<topic>.md      one subject each; a session sees the topic and its first line, and reads the rest
                                  with memory_read when a task touches it
"""
from __future__ import annotations

import os
import re

DIR = "memory"
ALWAYS = {"memory": "MEMORY.md", "user": "USER.md"}
MAX_CHARS = 20_000             # of one file
MAX_TOPICS = 60
ABOUT_CHARS = 140
TOPIC = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")


def _path(home: str, target: str) -> str:
    if target in ALWAYS:
        return os.path.join(home, ALWAYS[target])
    if not TOPIC.fullmatch(target):
        raise ValueError("target must be 'user', 'memory' or a topic in lowercase letters, digits and dashes")
    return os.path.join(home, DIR, target + ".md")


def topics(home: str) -> list[str]:
    d = os.path.join(home, DIR)
    return sorted(n[:-3] for n in os.listdir(d) if n.endswith(".md")) if os.path.isdir(d) else []


def _text(path: str) -> str:
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def index(home: str) -> str:
    """The list of notes for the system prompt."""
    lines = []
    for topic in topics(home):
        first = next((ln.strip("# ").strip() for ln in _text(_path(home, topic)).splitlines() if ln.strip("# ")), "")
        lines.append(f"- {topic}: {first[:ABOUT_CHARS]}")
    return "## Notes (memory_read a topic before work it covers)\n" + "\n".join(lines) if lines else ""


def read(home: str, target: str) -> str:
    text = _text(_path(home, target))
    if text or target in ALWAYS:
        return text or f"({target} is empty)"
    raise ValueError(f"no note {target!r}; topics: {', '.join(topics(home)) or 'none yet'}")


def write(home: str, target: str, action: str, content: str | None, old_text: str | None) -> str:
    path = _path(home, target)
    before = _text(path)
    if action == "add":
        if not content:
            raise ValueError("add needs content")
        if not before and target not in ALWAYS and len(topics(home)) >= MAX_TOPICS:
            raise ValueError(f"already {MAX_TOPICS} notes; add to one of them")
        after = (before.rstrip("\n") + "\n" if before.strip() else "") + content.strip() + "\n"
    else:
        if not old_text or before.count(old_text) != 1:
            raise ValueError(f"old_text must match exactly once in {target}")
        after = before.replace(old_text, (content or "") if action == "replace" else "", 1)
    if len(after) > MAX_CHARS:
        raise ValueError(f"{target} would exceed {MAX_CHARS} characters; remove something first")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(after)
    return f"{target} updated ({action})"
