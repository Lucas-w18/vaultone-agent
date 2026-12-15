"""Hooks: your own commands around tool calls, in Claude Code's format.

<home>/hooks.json:
    {"hooks": {
       "PreToolUse":  [{"matcher": "bash", "hooks": [{"type": "command", "command": "python check.py"}]}],
       "PostToolUse": [{"matcher": "edit_file|write_file",
                        "hooks": [{"type": "command", "command": "pytest -q -x", "timeout": 300}]}]}}

matcher is a regex on the tool name (empty or "*" = all). The command gets
{"hook_event_name", "tool_name", "tool_input", "tool_response"} as JSON on
stdin and runs in the workspace.
  PreToolUse:  exit 2 blocks the call; stderr is the reason the model sees.
  PostToolUse: any output (stdout, or stderr on exit 2) is added to the tool
               result, so a failing test run is fed back to the model.
Hooks run after the gate: they can only add refusals, never permissions.
The file is host-protected; agents cannot change it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

MAX_OUT = 4_000


def load(home: str) -> dict:
    p = os.path.join(home, "hooks.json")
    if not os.path.isfile(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return (json.load(f) or {}).get("hooks") or {}


def _matching(hooks: dict, event: str, tool: str):
    for group in hooks.get(event) or []:
        m = group.get("matcher") or "*"
        if m == "*" or re.fullmatch(m, tool):
            for h in group.get("hooks") or []:
                if h.get("type", "command") == "command" and h.get("command"):
                    yield h


def run(hooks: dict, event: str, tool: str, args: dict, cwd: str, response: str | None = None):
    """Returns (blocked, text). text is what to show the model ('' = nothing)."""
    from .tools import shell_command
    payload = json.dumps({"hook_event_name": event, "tool_name": tool, "tool_input": args,
                          **({"tool_response": response[:20_000]} if response is not None else {})})
    texts = []
    for h in _matching(hooks, event, tool):
        try:
            p = subprocess.run(shell_command(h["command"]), input=payload, cwd=cwd, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=int(h.get("timeout", 60)))
        except subprocess.TimeoutExpired:
            texts.append(f"hook timed out: {h['command']}")
            continue
        if p.returncode == 2:
            msg = (p.stderr or p.stdout).strip()[:MAX_OUT]
            if event == "PreToolUse":
                return True, msg or f"blocked by hook: {h['command']}"
            texts.append(msg)
        elif event == "PostToolUse" and (p.stdout or "").strip():
            texts.append(p.stdout.strip()[:MAX_OUT])
    return False, "\n".join(t for t in texts if t)
