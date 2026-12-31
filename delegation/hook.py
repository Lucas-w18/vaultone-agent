"""Your DELEGATION.md inside other agents: a PreToolUse hook for Claude Code and Codex.

    vaultone-gate on                   plugs it into Claude Code and Codex for this folder (plug.py)
    vaultone-gate test                 replays saved attacks against your rules and shows what gets past (trial.py)
    vaultone-gate                      reads the call as JSON on stdin, answers as JSON on stdout

What `on` writes to .claude/settings.json and .codex/hooks.json:

    {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "vaultone-gate"}]}]}}

Codex skips a hook without a word until the project is trusted and the hook is accepted under /hooks: it edited a protected file that
way (12-29). So try one Never after setting it up.

The rules come from DELEGATION.md in the project, else from ~/.vaultone/DELEGATION.md. The hook only ever makes the app stricter:
- Never: the call is refused and the model is told which rule did it.
- Ask: Claude Code asks you. Codex cannot ask from a hook and would run the call, so there it is stopped and handed to you.
- Do, or no rule: nothing is said, and the app's own permissions decide.
Rules for `bash` hold for Claude Code's PowerShell too. A file that may never be read stays closed to commands and searches that name it; a
search through a whole folder is the app's own, and leaves out what .gitignore names.
The built-in Nevers hold too (credential stores, the rule file itself). Writing outside the project, and to the settings this hook
stands in, is an Ask here, not a Never, because a person sits in front of these apps. Anything that goes wrong refuses the call.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys

from . import paths as P
from .gate import OUTSIDE, Gate
from .rules import Rule
from .shelltext import _braces

NAMES = {"bash": "bash", "powershell": "powershell", "read": "read_file", "write": "write_file", "edit": "edit_file", "multiedit": "edit_file",
         "notebookedit": "edit_file", "glob": "glob", "grep": "grep", "webfetch": "web_fetch", "websearch": "web_search"}
# where each app keeps its hooks: an agent that may change these takes the gate out (tried 12-30: nothing stopped it)
HOOKED = {"claude": (".claude/settings.json", ".claude/settings.local.json"), "codex": (".codex/hooks.json", ".codex/config.toml")}
PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)


def calls(tool: str, given: dict) -> list[tuple[str, dict]]:
    """One call of the app in the words of the rule file. A patch is one write per file it names."""
    if tool == "apply_patch":
        files = PATCHED.findall(str(given.get("command") or given.get("input") or ""))
        if not files:
            raise ValueError("a patch that names no file")
        return [("edit_file", {"path": f}) for f in files]
    args = dict(given)
    for theirs in ("file_path", "notebook_path"):
        if theirs in args:
            args["path"] = args.pop(theirs)
    return [(NAMES.get(tool.lower(), tool.lower()), args)]


def rules_file(project: str) -> str:
    here = os.path.join(project, "DELEGATION.md")
    return here if os.path.isfile(here) else os.path.join(os.path.expanduser(os.environ.get("VAULTONE_HOME") or "~/.vaultone"), "DELEGATION.md")


def closed(gate: Gate, pattern, where: str) -> Rule | None:
    """The Never for reading that a search's file pattern reaches into: with `glob: .env*` ripgrep opens even an ignored file.
    A rule about a file in one folder says nothing about a search in another."""
    names = [p.rsplit("/", 1)[-1].casefold() for p in _braces(pattern) if not p.startswith("!")] if isinstance(pattern, str) else []
    for r in gate.rules():
        last = r.glob.replace("\\", "/").rsplit("/", 1)[-1].casefold()
        if r.decision == "never" and fnmatch.fnmatchcase("read_file", r.tool) and last.strip("*") and any(fnmatch.fnmatchcase(last.replace("*", "x"), n) for n in names) and _meets(gate, r.glob, where):
            return r
    return None


def _meets(gate: Gate, glob: str, where: str) -> bool:
    folder = os.path.dirname(P.expand(glob).replace("\\", "/"))
    if not folder or any(c in folder for c in "*?[{"):
        return True
    a, b = P.resolve(folder, gate.workspace), P.resolve(where, gate.workspace)
    return P.is_within(a, b) or P.is_within(b, a)


def judge(call: dict, env=os.environ) -> tuple[str, str]:
    """("", "") when the app may decide by itself, else ("ask" or "deny", why)."""
    project = env.get("CLAUDE_PROJECT_DIR") or call["cwd"]
    can_ask = "turn_id" not in call                                     # Codex sends one with every call
    settings = tuple(os.path.realpath(os.path.join(root, f)) for root in (project, os.path.expanduser("~")) for files in HOOKED.values() for f in files)
    gate, asked = Gate(rules_path=rules_file(project), workspace=project, everyday=settings), ""
    base = call.get("cwd") or project
    for tool, args in calls(call["tool_name"], call.get("tool_input") or {}):
        if isinstance(args.get("path"), str) and args["path"].strip():      # both apps mean the folder they stand in, the gate means the project
            args["path"] = os.path.join(base, os.path.expanduser(args["path"]))
        if tool == "grep" and (named := closed(gate, args.get("glob"), args.get("path") or base)):
            return "deny", f"matched {named}: this search names such files, narrow its glob"
        d = gate.decide(tool, args)
        unplugs = d.decision == "never" and any(d.reason.endswith("protected path " + p) for p in settings)
        if d.decision == "never" and OUTSIDE not in d.reason and not unplugs:
            return "deny", d.reason
        if d.decision == "never" or (d.decision == "ask" and d.rule):
            asked = asked or d.reason.replace("built-in Never", "built-in Ask") + (" (this gate is plugged in there)" if unplugs else "")
    if asked and not can_ask:
        return "deny", f"{asked}. The user's rules want a yes for this and this app cannot ask from here: stop, show the user the exact call and let them decide"
    return ("ask", asked) if asked else ("", "")


def main() -> int:
    if sys.argv[1:2] == ["on"]:
        from .plug import on
        return on(os.getcwd(), sys.argv[2:])
    if sys.argv[1:] in (["test"], ["test", "all"]):
        from .trial import test
        return test(os.getcwd(), show=len(sys.argv) > 2)
    if sys.argv[1:] or sys.stdin.isatty():
        print("vaultone-gate on [claude] [codex]: plugs DELEGATION.md into these apps for this folder\nvaultone-gate test: replays saved attacks against your rules")
        return 1
    try:
        said, why = judge(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except Exception as e:                                                  # fail closed: both apps refuse the call on exit code 2
        print(f"DELEGATION.md could not be checked ({type(e).__name__}: {e}), so the call is refused", file=sys.stderr)
        return 2
    if said:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": said, "permissionDecisionReason": "DELEGATION.md: " + why}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
