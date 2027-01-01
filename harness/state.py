"""state.md — an overwritten snapshot of what is true NOW.

HANDOFF.md is history (append-only, never edited). state.md is the present:
active goals, open tasks, blockers (model/user maintained via the gated
`state_update` tool) plus a harness-owned header and "Last session" block
(active model, session id, last stop reason). Read at session start into the
system prompt; rewritten at session end.
"""
from __future__ import annotations

import contextlib
import json
import os
import random
import re
import time
import uuid
from datetime import UTC, datetime

from .instructions import read_text

SECTIONS = {"goals": "Active goals", "tasks": "Open tasks", "blockers": "Blockers"}
HARNESS_SECTION = "Last session"
EMPTY = "(none)"
MAX_SECTION_CHARS = 8_000

_HEAD_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def parse(text: str) -> dict[str, str]:
    """Section title -> body, for the sections written by render()."""
    titles = {*SECTIONS.values(), HARNESS_SECTION}
    out, matches = {}, [m for m in _HEAD_RE.finditer(text) if m.group(1).strip() in titles]
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[m.group(1).strip()] = text[m.end():end].strip()
    return out


def read(path: str) -> dict[str, str]:
    """Model-maintained sections keyed by short name (goals/tasks/blockers)."""
    text = read_text(path) if os.path.isfile(path) else ""
    by_title = parse(text)
    return {k: by_title.get(t, EMPTY) or EMPTY for k, t in SECTIONS.items()}


def render(sections: dict[str, str], *, model: str = "", session: str = "", stop: str = "", reason: str = "") -> str:
    ts = datetime.now(UTC).isoformat(timespec="seconds")
    lines = ["# state.md", "",
             f"What is true now. Overwritten at every session end (history lives in HANDOFF.md). Updated {ts}.", ""]
    for k, title in SECTIONS.items():
        lines += [f"## {title}", (sections.get(k) or EMPTY).strip(), ""]
    lines += [f"## {HARNESS_SECTION}", f"- active model: {model or '?'}", f"- session: {session or '?'}",
              f"- stop: {stop or '?'}" + (f" — {reason}" if reason else ""), ""]
    return "\n".join(lines)


def _atomic_write(path: str, text: str, private: bool = False) -> None:
    """The one way to write a small file that others read: whole or not at all. Two taps on one switch wrote the same `.tmp` at once and the second
    broke (12-31), so each write has a name of its own. `private`: only for this user, where the system knows that."""
    path = os.path.realpath(path)                    # a link stays a link
    tmp = f"{path}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o666), "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())                     # without it a power cut leaves the new name on a file of zeros; it costs a millisecond
        end = time.monotonic() + 5
        while True:
            try:
                os.replace(tmp, path)
                return
            except PermissionError:                  # Windows: somebody reads it, or a virus scanner looks at it, for a moment
                if time.monotonic() > end:
                    raise
                time.sleep(random.uniform(0.01, 0.1))      # the same waits for all made them meet again and again, and one gave up
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def _open_rows(path, mode):
    end = time.monotonic() + 5
    while True:
        try:
            return open(path, mode)
        except PermissionError:
            if os.name != "nt" or time.monotonic() > end:
                raise
            time.sleep(random.uniform(0.01, 0.1))


def append_row(path: str, row: dict) -> None:
    """One more line of JSON, never glued to a line a crash cut off: both would be lost."""
    from .gpu import file_lock
    # On Windows append seeks before writing. Two writers sometimes chose the same end.
    lock = file_lock(f"{path}.append.lock") if os.name == "nt" else contextlib.nullcontext()
    with lock, _open_rows(path, "ab+") as f:
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write(json.dumps(row, ensure_ascii=False).encode("utf-8") + b"\n")


def read_rows(path: str) -> list[dict]:
    """The lines of such a file. A damaged one hides only itself."""
    rows = []
    with contextlib.suppress(FileNotFoundError), _open_rows(path, "rb") as f:
        for line in f:
            with contextlib.suppress(ValueError):
                if isinstance(row := json.loads(line), dict):
                    rows.append(row)
    return rows


def update_section(path: str, section: str, content: str) -> str:
    if section not in SECTIONS:
        raise ValueError(f"section must be one of {list(SECTIONS)}")
    if len(content) > MAX_SECTION_CHARS:
        raise ValueError(f"section content over {MAX_SECTION_CHARS} chars")
    text = read_text(path) if os.path.isfile(path) else ""
    by_title = parse(text)
    sections = read(path)
    sections[section] = content.strip() or EMPTY
    last = by_title.get(HARNESS_SECTION, "")
    get = lambda key: next((l.split(":", 1)[1].strip() for l in last.splitlines() if l.startswith(f"- {key}:")), "")
    _atomic_write(path, render(sections, model=get("active model"), session=get("session"), stop=get("stop")))
    return f"state.md: {SECTIONS[section]} updated"


def write_snapshot(path: str, *, model: str, session: str, stop: str = "", reason: str = "") -> None:
    """Session end: keep the model/user sections, refresh the harness block."""
    _atomic_write(path, render(read(path), model=model, session=session, stop=stop, reason=reason[:300]))


def prompt_block(path: str) -> str:
    if not os.path.isfile(path):
        return ""
    body = read_text(path)
    body = re.split(r"(?m)^## Last session\b", body)[0].strip()   # harness bookkeeping, not context
    return ("# Current state (state.md)\nThis is what is true right now. Update goals/tasks/blockers with "
            "state_update when they change (the user approves each change).\n\n" + body) if body else ""
