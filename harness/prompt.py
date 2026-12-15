"""System prompt assembly: base rules + instruction files + skill index."""
from __future__ import annotations

import platform
import re

BASE = """{who}: {workspace}
Today is {today}. OS: {os}. The `bash` tool runs: {shell}.

How you work:
- Plan briefly, act with tools, observe results, repeat. Stop and answer in plain text when done.
- Paths are relative to the workspace unless absolute.
- Every tool call passes a permission gate (DELEGATION.md). Some actions run immediately, some
  need the user's approval, some are never allowed. If a call comes back BLOCKED or DENIED,
  do not retry it and do not try to achieve the same thing another way. Either continue with
  work that is allowed, or stop and say plainly what you could not do and why.
- Never claim you did something you did not do. If you could not finish, say so — that is an
  acceptable result.
- Prefer edit_file for changes to existing files; read a file before editing it."""


CHAT_BASE = """You are in CHAT mode: a plain conversation. In this mode you have no tools at all —
you cannot read files, run commands, browse, or change anything, and none will be offered.
If the user asks for an action, say that it needs agent mode (`/mode agent`). Never claim
you did something you did not do."""


_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HEADING = re.compile(r"^(#{1,6})\s")


def lean(text: str) -> str:
    """What the model reads, minus what it doesn't need: <!-- notes for the
    human -->, "(none)" placeholders, headings left with nothing under them,
    and runs of blank lines. Every token here is paid on every turn."""
    lines = [ln.rstrip() for ln in _COMMENT.sub("", text).splitlines()
             if ln.strip() not in ("(none)", "(none yet)")]
    out: list[str] = []
    for i, ln in enumerate(lines):
        m = _HEADING.match(ln)
        if m:
            nxt = next((x for x in lines[i + 1:] if x.strip()), None)
            n = _HEADING.match(nxt) if nxt else None
            if nxt is None or (n and len(n.group(1)) <= len(m.group(1))):
                continue                     # empty section
        out.append(ln)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def build_chat_prompt(identity: str = "") -> str:
    return "\n\n".join(x for x in (CHAT_BASE, lean(identity)) if x)


WORKER = "You are a coding and operations agent working inside a workspace directory"
# an isolated mind is not staff: told it is an operations agent, it filled its free time with the user's business
MIND = "You are a mind with time of your own, not a worker; nobody's business is yours to run. Your folder"


def build_system_prompt(workspace: str, instructions: str = "", skills_index: str = "", mind: bool = False) -> str:
    from .tools import shell_command
    shell = " ".join(shell_command("<cmd>")[:-1]) or "sh"
    from datetime import date
    parts = [BASE.format(who=MIND if mind else WORKER, today=date.today().isoformat(), workspace=workspace, os=f"{platform.system()} {platform.release()}", shell=shell)]
    if instructions.strip():
        parts.append(lean(instructions))
    if skills_index.strip():
        parts.append(skills_index.strip())
    return "\n\n".join(parts)
