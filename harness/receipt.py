"""What an agent's run really did, written by code: it goes with the agent's own words wherever work changes hands.

An agent that gets another's answer sees a conclusion and no evidence, and passes a wrong one on as if it had checked.
The harness knows what happened: which files were written and are there, which commands failed, which pages could not be
opened, what was refused. No model writes these lines, so none can talk them better. They say what was done, not
whether it was right.
"""
from __future__ import annotations

import os

LINE, MOST = 110, 6
WRITES = ("write_file", "edit_file")
LOOKS = ("read_file", "view_image", "web_fetch", "browse")


def _what(args) -> str:
    a = args if isinstance(args, dict) else {}
    s = next((str(a[k]) for k in ("path", "url", "command", "query", "to", "name", "target", "prompt") if a.get(k)), "")
    return " ".join(s.split())[:LINE]


def _list(items: list[str]) -> str:
    items = list(dict.fromkeys(items))
    return "; ".join(items[:MOST]) + (f"; and {len(items) - MOST} more" if len(items) > MOST else "")


def of(log: list[dict], workspace: str) -> str:
    ran = [c for c in log if c["decision"] in ("do", "ask-approved")]
    good, bad = [c for c in ran if not c["is_error"]], [c for c in ran if c["is_error"]]
    lines = []
    files = {}
    for c in good:
        if c["tool"] in WRITES and (p := _what(c["args"])):
            files[p] = os.path.join(workspace, os.path.expanduser(str(c["args"]["path"])))
    if files:
        lines.append("files written: " + _list([p + (f" ({os.path.getsize(at)} bytes)" if os.path.isfile(at) else " (NOT THERE NOW)") for p, at in files.items()]))
    commands = [c for c in good if c["tool"] == "bash"]
    if ok := [_what(c["args"]) for c in commands if not c.get("exit")]:
        lines.append("commands that ended well: " + _list(ok))
    if failed := [f"{_what(c['args'])} (exit code {c['exit']})" for c in commands if c.get("exit")]:
        lines.append("commands that FAILED: " + _list(failed))
    if looked := [_what(c["args"]) for c in good if c["tool"] in LOOKS]:
        lines.append("opened: " + _list(looked))
    if other := [f"{c['tool']} {_what(c['args'])}".strip() for c in good if c["tool"] not in (*WRITES, *LOOKS, "bash", "todo_write", "find_tools", "load_skill")]:
        lines.append("also used: " + _list(other))
    if bad:
        lines.append("went wrong: " + _list([f"{c['tool']} {_what(c['args'])}".strip() for c in bad]))
    if no := [f"{c['tool']} {_what(c['args'])}".strip() for c in log if c["decision"] in ("never", "ask-denied", "hook-blocked")]:
        lines.append("REFUSED, so not done: " + _list(no))
    return "\n".join("- " + x for x in lines) or "- nothing: no file written, no command run, no page opened (no tool was used). There are only the words."


def short(log: list[dict]) -> str:
    """The same in numbers, for a phone: a cheerful last sentence can hide a command that failed. No command or path in it: it travels in a notification."""
    ran = [c for c in log if c["decision"] in ("do", "ask-approved")]
    wrote = {_what(c["args"]) for c in ran if c["tool"] in WRITES and not c["is_error"]}
    exits = [c["exit"] for c in ran if c["tool"] == "bash" and c.get("exit")]
    wrong = sum(bool(c["is_error"]) for c in ran if not c.get("exit"))
    no = sum(c["decision"] in ("never", "ask-denied", "hook-blocked") for c in log)
    return ", ".join(x for x in (f"{len(wrote)} files written" if wrote else "", f"{len(exits)} commands FAILED (exit {', '.join(map(str, dict.fromkeys(exits)))})" if exits else "",
                                 f"{wrong} steps went wrong" if wrong else "", f"{no} refused" if no else "") if x)
