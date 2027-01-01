"""What agents remember across sessions, as a tree: a short part every session loads, and notes it opens when needed.

    <home>/USER.md, MEMORY.md     loaded into every session
    <home>/memory/<topic>.md      one subject each; a session sees the topic and its first line, and reads the rest
                                  with memory_read when a task touches it
A note names its neighbours as [[topic]]. Whoever reads one sees where to go on, in both directions, so nobody has to load it all.
"""
from __future__ import annotations

import os
import re

from .gpu import file_lock
from .instructions import read_text
from .state import _atomic_write

DIR = "memory"
ALWAYS = {"memory": "MEMORY.md", "user": "USER.md"}
MAX_CHARS = 20_000             # of one file
MAX_TOPICS = 60
ABOUT_CHARS = 140
TOPIC = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
LINK = re.compile(r"\[\[([a-z0-9][a-z0-9-]{0,47})\]\]")


def _path(home: str, target: str) -> str:
    if target in ALWAYS:
        return os.path.join(home, ALWAYS[target])
    if not TOPIC.fullmatch(target):
        raise ValueError("target must be 'user', 'memory' or a topic in lowercase letters, digits and dashes")
    return os.path.join(home, DIR, target + ".md")


def topics(home: str) -> list[str]:
    d = os.path.join(home, DIR)
    if not os.path.isdir(d):
        return []
    with os.scandir(d) as entries:
        return sorted(e.name[:-3] for e in entries if e.name.endswith(".md") and TOPIC.fullmatch(e.name[:-3]) and e.is_file())


def _text(path: str) -> str:
    if not os.path.isfile(path):
        return ""
    return read_text(path)


def about(home: str, topic: str) -> str:
    """The first line of a note: what it is about."""
    return next((ln.strip("# ").strip() for ln in _text(_path(home, topic)).splitlines() if ln.strip("# ")), "")[:ABOUT_CHARS]


def graph(home: str) -> dict[str, set[str]]:
    """Which note names which others."""
    return {t: set(LINK.findall(_text(_path(home, t)))) - {t} for t in topics(home)}


def faults(home: str) -> list[str]:
    """What makes the notes hard to use: a link to nothing, a note nobody is led to, one that is nearly full."""
    links = graph(home)
    led = {x for names in links.values() for x in names}
    return ([f"{t} links to {x}, which does not exist" for t, names in links.items() for x in sorted(names - set(links))]
            + [f"nothing links to {t} and it links to nothing" for t, names in links.items() if len(links) > 1 and not names and t not in led]
            + [f"{t} is nearly full; split it" for t in links if len(_text(_path(home, t))) > MAX_CHARS * .8])


def index(home: str) -> str:
    """The list of notes for the system prompt."""
    lines = [f"- {topic}: {about(home, topic)}" for topic in topics(home)]
    return "## Notes (memory_read a topic before work it covers)\n" + "\n".join(lines) if lines else ""


def read(home: str, target: str) -> str:
    text = _text(_path(home, target))
    if target in ALWAYS:
        return text or f"({target} is empty)"
    if text:
        links = graph(home)
        near = sorted((links.get(target, set()) & set(links)) | {t for t, names in links.items() if target in names})
        return text + ("\nNext to this note:\n" + "\n".join(f"- {t}: {about(home, t)}" for t in near) + "\n" if near else "")
    raise ValueError(f"no note {target!r}; topics: {', '.join(topics(home)) or 'none yet'}")


def write(home: str, target: str, action: str, content: str | None, old_text: str | None) -> str:
    path = _path(home, target)
    os.makedirs(os.path.join(home, DIR), exist_ok=True)
    with file_lock(os.path.join(home, DIR, ".lock")):          # two agents adding at once: one of the two was lost
        return _change(home, path, target, action, content, old_text)


def _change(home: str, path: str, target: str, action: str, content: str | None, old_text: str | None) -> str:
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
    _atomic_write(path, after)
    return f"{target} updated ({action})"
