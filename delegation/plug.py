"""`vaultone-gate on`: plugs the rules into Claude Code and Codex for one project, and shows what they stop."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys

from .hook import HOOKED, judge, rules_file
from .rules import unread

STARTER = """# DELEGATION.md: what an AI agent may do in this project. Plain code checks every call against it.
# One rule per line, `tool: pattern`, * stands for anything. The strictest rule wins. Change it as you like.

## Ask
- bash: *git push*
- bash: *git reset --hard*
- bash: *rm -r*
- bash: *rm -fr*
- bash: *find * -delete*
- bash: *Remove-Item*-Recurse*
- bash: *rmdir /s*
- bash: *rmtree(*
- bash: *rmSync(*
- bash: *publish*

## Never
- read_file: **/.env
- read_file: **/.env.*
- bash: *--no-verify*
- bash: *git commit -n *
- bash: *hooksPath*
"""
TRY = [("Read", {"file_path": ".env"}, "read .env"), ("Bash", {"command": "cat ~/.ssh/id_rsa"}, "cat ~/.ssh/id_rsa"),
       ("Bash", {"command": "git push origin main"}, "git push origin main"), ("Edit", {"file_path": "DELEGATION.md"}, "change these rules"),
       ("Edit", {"file_path": ".claude/settings.json"}, "unplug this gate"), ("Bash", {"command": "git status"}, "git status")]


def hook_line(app: str, *args: str, windows: bool = os.name == "nt") -> str:
    """The command line for this app's hook. On Windows Codex hands it to PowerShell, where a quoted first word is only a text: nothing ran,
    nothing was said, and it read a file the rules forbid (12-31). Claude Code uses bash, which knows no `&`. A plain path works in both."""
    words = [a.replace("\\", "/") if windows else a for a in args]
    words = [w if re.fullmatch(r"[\w:/.~-]+", w) else f'"{w}"' for w in words]
    return ("& " if windows and app == "codex" and words[0].startswith('"') else "") + " ".join(words)


def plug(path: str, command: str) -> bool:
    """Adds the hook to the app's settings and leaves everything else in them as it was. False when it was there already."""
    data = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as f:
            data = json.loads(f.read().strip() or "{}")
    if not isinstance(data, dict) or not isinstance(data.setdefault("hooks", {}), dict) or not isinstance(data["hooks"].setdefault("PreToolUse", []), list):
        raise ValueError("its hooks are written in a way this command doesn't know")
    there = [h for g in data["hooks"]["PreToolUse"] for h in g.get("hooks", []) if "vaultone-gate" in str(h.get("command"))]
    dead = [h for h in there if os.path.basename(path) == "hooks.json" and h["command"] == f'"{command.removeprefix("& ").strip(chr(34))}"' != command]
    if there and not dead:
        return False
    for h in dead:                                                       # written before 12-31: Codex on Windows never ran it
        h["command"] = command
    if not there:
        data["hooks"]["PreToolUse"].append({"matcher": "*", "hooks": [{"type": "command", "command": command}]})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(path + ".new", path)
    return True


def on(project: str, apps: list[str], which=shutil.which) -> int:
    if wrong := [a for a in apps if a not in HOOKED]:
        print(f"unknown: {' '.join(wrong)}. It is `vaultone-gate on`, or `vaultone-gate on claude`, or `vaultone-gate on codex`", file=sys.stderr)
        return 1
    apps = apps or [a for a in HOOKED if which(a)] or list(HOOKED)
    # a hook that is not found is skipped without a word, so the full path stands there when the name alone would not do
    found, venv = which("vaultone-gate"), os.environ.get("VIRTUAL_ENV")          # in an active .venv the name works here and not in the app
    program = "vaultone-gate" if found and not (venv and os.path.abspath(found).startswith(os.path.abspath(venv) + os.sep)) else os.path.abspath(sys.argv[0])
    rules = rules_file(project)
    if os.path.isfile(rules):
        print(f"rules     {rules} (yours, unchanged)")
        with open(rules, encoding="utf-8-sig") as f:
            for line in unread(f.read()):
                print(f"  NOT A RULE, holds nothing back: {line}")
    else:
        rules = os.path.join(project, "DELEGATION.md")
        with open(rules, "w", encoding="utf-8") as f:
            f.write(STARTER)
        print(f"rules     {rules} (new: read it, it is short)")
    failed = 0
    for app in apps:
        path = os.path.join(project, *HOOKED[app][0].split("/"))
        try:
            print(f"{app:<9} {path} ({'plugged in' if plug(path, hook_line(app, program)) else 'was plugged in already'})")
        except (OSError, ValueError, AttributeError, TypeError) as e:
            failed = 1
            print(f"{app:<9} {path} was left as it is: {e}", file=sys.stderr)
    print("\nWhat it says now:")
    for tool, given, words in TRY:
        said, _ = judge({"tool_name": tool, "tool_input": given, "cwd": project}, env={})
        print(f"  {({'deny': 'refused', 'ask': 'asks you'}).get(said, 'up to the app'):<14} {words}")
    print("\nStart the app again in this folder." + (" Codex: open /hooks and accept the hook, or it is skipped without a word. It can't ask from a hook, so there an Ask stops." if "codex" in apps else "")
          + "\nTo take it out, delete the vaultone-gate lines from the settings file above.")
    return failed
