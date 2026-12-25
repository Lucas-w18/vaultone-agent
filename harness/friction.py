"""What the live agents keep running into: tool errors from their session transcripts, grouped.

`vaultone improve` shows these to the model that writes the working rules, so the rules also answer trouble
from real work and not only from the eval tasks. A group is one tool plus the error with paths, numbers and
quoted text blanked out; how many sessions hit it matters more than how often one session did."""
from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict

DAYS = 14
_BLANKS = ((re.compile(r"'[^']*'|\"[^\"]*\"|`[^`]*`"), "'…'"),
           (re.compile(r"[A-Za-z]:[\\/][^\s,;)]*|(?<!\w)/[\w.-]+/[^\s,;)]*"), "<path>"),
           (re.compile(r"https?://\S+"), "<url>"), (re.compile(r"\d+"), "N"))


def _shape(text: str) -> str:
    text = " ".join(text.split())[:300]
    for rx, blank in _BLANKS:
        text = rx.sub(blank, text)
    return text[:140]


def recurring(home: str, days: int = DAYS, least: int = 2) -> list[tuple[int, int, str, str]]:
    """(sessions, errors, tool, error shape) for errors at least `least` sessions hit, most common first."""
    d, since = os.path.join(home, "sessions"), time.time() - days * 86400
    seen: dict[tuple[str, str], list[str]] = defaultdict(list)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        path = os.path.join(d, name)
        if not name.endswith(".jsonl") or os.path.getmtime(path) < since:
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    m = json.loads(line).get("message") or {}
                except ValueError:                  # a line cut short by a crash
                    continue
                if m.get("role") == "tool" and m.get("is_error"):
                    seen[m.get("name") or "?", _shape(str(m.get("content") or ""))].append(name)
    rows = [(len(set(names)), len(names), tool, shape) for (tool, shape), names in seen.items()]
    return sorted((r for r in rows if r[0] >= least), reverse=True)


def report(home: str, top: int = 12) -> str:
    return "\n".join(f"- {tool}: {shape} ({errors} times in {sessions} sessions)"
                     for sessions, errors, tool, shape in recurring(home)[:top])
