"""Hooks: your own commands around tool calls, in Claude Code's format.

<home>/hooks.json:
    {"hooks": {
       "PreToolUse":  [{"matcher": "bash", "hooks": [{"type": "command", "command": "python check.py"}]}],
       "PostToolUse": [{"matcher": "edit_file|write_file",
                        "hooks": [{"type": "command", "command": "pytest -q -x", "timeout": 300}]}]}}

matcher is a regex on the tool name (empty or "*" = all); Claude Code's names match too, so a
hooks.json written for Claude Code ("Bash", "Edit|Write") works unchanged. The command gets
{"hook_event_name", "tool_name", "tool_input", "tool_response"} as JSON on
stdin and runs in the workspace.
  PreToolUse:  exit 2 blocks the call; stderr is the reason the model sees. So does Claude Code's JSON
               on stdout: {"decision": "block", "reason": ...} or a hookSpecificOutput whose
               permissionDecision is "deny". An "allow" changes nothing: the gate already decided.
               A hook that can't start blocks it too, so a broken guard is noticed.
  PostToolUse: any output (stdout, or stderr on exit 2) is added to the tool
               result, so a failing test run is fed back to the model.
Hooks run after the gate: they can only add refusals, never permissions.
The file is host-protected; agents cannot change it.
"""
from __future__ import annotations

import json
import os
import re

from . import shell

MAX_OUT = 4_000
NOT_STARTED = (126, 127)   # the shell's codes for a command it can't execute or can't find


def load(home: str) -> dict:
    p = os.path.join(home, "hooks.json")
    if not os.path.isfile(p):
        return {}
    from .instructions import read_text
    from .models import ConfigError
    try:
        return (json.loads(read_text(p)) or {}).get("hooks") or {}
    except (ValueError, AttributeError) as e:                 # not without them: they may be somebody's guard
        raise ConfigError(f"{p} can't be used: {e}\nCorrect it, or move it away to go on without hooks.") from e


# harness tool -> Claude Code's name for it, so Claude Code matchers apply
CLAUDE_NAMES = {"read_file": "Read", "write_file": "Write", "edit_file": "Edit", "bash": "Bash", "glob": "Glob",
                "grep": "Grep", "list_dir": "LS", "web_fetch": "WebFetch", "web_search": "WebSearch",
                "todo_write": "TodoWrite", "delegate": "Task"}


def _matching(hooks: dict, event: str, tool: str):
    names = (tool, CLAUDE_NAMES.get(tool, tool))
    for group in hooks.get(event) or []:
        m = group.get("matcher") or "*"
        if m == "*" or any(re.fullmatch(m, n) for n in names):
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
        code, out, err = shell.capture(shell_command(h["command"]), int(h.get("timeout", 60)), cwd, payload)
        if code is None:
            texts.append(f"hook timed out: {h['command']}")
            continue
        if code in NOT_STARTED:
            msg = f"hook could not start: {h['command']}\n{err.strip()}".strip()[:MAX_OUT]
            if event == "PreToolUse":
                return True, msg
            texts.append(msg)
            continue
        if code == 2:
            msg = (err or out).strip()[:MAX_OUT]
            if event == "PreToolUse":
                return True, msg or f"blocked by hook: {h['command']}"
            texts.append(msg)
        elif event == "PreToolUse" and (denied := _denied(out)) is not None:
            return True, denied or f"blocked by hook: {h['command']}"
        elif event == "PostToolUse" and out.strip():
            texts.append(out.strip()[:MAX_OUT])
    return False, "\n".join(t for t in texts if t)


def _denied(stdout: str) -> str | None:
    """The reason, if a hook's JSON output blocks the call the way Claude Code reads it; None if it doesn't."""
    try:
        out = json.loads(stdout or "")
    except ValueError:
        return None
    if not isinstance(out, dict):
        return None
    specific = out.get("hookSpecificOutput") if isinstance(out.get("hookSpecificOutput"), dict) else {}
    if specific.get("permissionDecision") == "deny":
        return str(specific.get("permissionDecisionReason") or "")[:MAX_OUT]
    if out.get("decision") == "block":
        return str(out.get("reason") or "")[:MAX_OUT]
    return None
