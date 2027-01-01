"""vaultone lessons: your own chats as training data for a memory or a judge of your taste that is yours, on this PC.

The sessions on disk are the record; this only reads them, when asked. Nothing is collected in the background, no second copy
of a chat is kept, and a chat you delete is in no later file. One JSON line for each lesson:

    {"kind": "reply",   "asked", "answer", "then", "tools", "model", "session"}    what you said after an answer: the verdict on it
    {"kind": "refused", "tool", "wants", "model", "session"}                       a step you said no to, and what you want instead

`answer` is null when the model does not run on this PC: the terms of cloud models forbid training on what they write. Your
own words stay. What agents did with nobody there is no lesson about you, and isolated agents are never read.
"""
from __future__ import annotations

import json
import os
from collections import Counter

from .doctor import _is_local
from .learn import events, from_you

MOST = 4000              # characters of one text


def of_session(path: str, runs_here) -> list[dict]:
    """The lessons in one session file. `runs_here(model name)`: may its answers be trained on?"""
    model, author, asked, answer, tools, out = "", "", "", "", 0, []
    sid = os.path.basename(path)[:-6]
    for _, ev in events(path):
        kind = ev.get("type")
        if kind in ("meta", "model") and ev.get("model"):
            model = str(ev["model"])
        elif kind == "snapshot" and "points" in ev:   # a replacement prompt is not feedback on the discarded answer
            asked, answer, tools = "", "", 0
        elif kind == "wish":
            out.append({"kind": "refused", "tool": ev.get("tool"), "wants": ev.get("words"), "model": model, "session": sid})
        elif kind == "message":
            m = ev.get("message") or {}
            if words := from_you(m):
                if asked and answer:
                    out.append({"kind": "reply", "asked": asked[:MOST], "answer": answer[:MOST] if runs_here(author) else None,
                                "then": words[:MOST], "tools": tools, "model": author, "session": sid})
                asked, answer, tools = words, "", 0
            elif m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
                answer, author = m["content"].strip(), model              # the last one before you spoke again
            elif m.get("role") == "tool":
                tools += 1
    return out


def collect(project) -> list[dict]:
    models, agents = project.registry(), project.agents()[0]

    def runs_here(name: str) -> bool:
        a = agents.get(name[1:]) if name.startswith("@") else None
        cfg = models.models.get(models.resolve((a.model or models.default) if a else name))
        return cfg is not None and _is_local(cfg.base_url) and not cfg.model.endswith("cloud")      # Ollama passes its -cloud models on
    known: dict[str, bool] = {}

    def once(name: str) -> bool:
        if name not in known:
            try:
                known[name] = runs_here(name)
            except (KeyError, ValueError):                 # a model that is gone: nobody can say where it ran
                known[name] = False
        return known[name]
    sd = project.sessions_dir
    return [x for n in (sorted(os.listdir(sd)) if os.path.isdir(sd) else []) if n.endswith(".jsonl") for x in of_session(os.path.join(sd, n), once)]


def write(project, out: str, say=print) -> int:
    rows = collect(project)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    n = Counter(r["kind"] for r in rows)
    cloud = sum(r["kind"] == "reply" and r["answer"] is None for r in rows)
    say(f"{len(rows)} lessons in {out}: {n['reply']} answers with what you said next, {n['refused']} steps you said no to."
        + (f"\n{cloud} answers came from a model that does not run here; they were left out, your words stayed." if cloud else "")
        + "\nThe file holds your own chats. It stays on this PC unless you move it.")
    return 0
