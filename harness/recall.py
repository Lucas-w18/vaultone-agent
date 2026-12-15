"""search_sessions: full-text search over every past conversation (SQLite FTS5).

The index lives in <home>/sessions.db and is brought up to date on each
search: a session file whose size changed is re-read. User and assistant
text is indexed; tool output is not (it is bulky and often untrusted).
"""
from __future__ import annotations

import json
import os
import sqlite3

MAX_HITS = 10


def _db(path: str) -> sqlite3.Connection:
    c = sqlite3.connect(path)
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS msgs USING fts5(session UNINDEXED, role UNINDEXED, text)")
    c.execute("CREATE TABLE IF NOT EXISTS files (session TEXT PRIMARY KEY, size INTEGER)")
    return c


def refresh(c: sqlite3.Connection, sessions_dir: str) -> int:
    known = dict(c.execute("SELECT session, size FROM files"))
    n = 0
    for name in os.listdir(sessions_dir) if os.path.isdir(sessions_dir) else []:
        if not name.endswith(".jsonl"):
            continue
        sid, path = name[:-6], os.path.join(sessions_dir, name)
        size = os.path.getsize(path)
        if known.get(sid) == size:
            continue
        rows = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                m = ev.get("message") if ev.get("type") == "message" else None
                if m and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"].strip():
                    rows.append((sid, m["role"], m["content"]))
        c.execute("DELETE FROM msgs WHERE session = ?", (sid,))
        c.executemany("INSERT INTO msgs VALUES (?, ?, ?)", rows)
        c.execute("INSERT OR REPLACE INTO files VALUES (?, ?)", (sid, size))
        n += 1
    for sid in known:                                  # deleted conversations leave the index too
        if not os.path.isfile(os.path.join(sessions_dir, sid + ".jsonl")):
            c.execute("DELETE FROM msgs WHERE session = ?", (sid,))
            c.execute("DELETE FROM files WHERE session = ?", (sid,))
    c.commit()
    return n


def _fts_query(q: str) -> str:
    """Plain words in, a safe FTS5 query out (every word, any order)."""
    words = [w.replace('"', "") for w in q.split() if w.strip('"')]
    return " ".join(f'"{w}"' for w in words)


def search(home: str, query: str, exclude: str | None = None) -> str:
    q = _fts_query(query)
    if not q:
        raise ValueError("empty query")
    c = _db(os.path.join(home, "sessions.db"))
    try:
        refresh(c, os.path.join(home, "sessions"))
        rows = c.execute("SELECT session, role, snippet(msgs, 2, '[', ']', ' … ', 24) FROM msgs "
                         "WHERE msgs MATCH ? AND session != ? ORDER BY rank LIMIT ?",
                         (q, exclude or "", MAX_HITS)).fetchall()
    finally:
        c.close()
    if not rows:
        return f"(nothing found for {query!r} in past conversations)"
    return "\n".join(f"- {sid} ({sid[:4]}-{sid[4:6]}-{sid[6:8]}) {role}: {snip}" for sid, role, snip in rows)
