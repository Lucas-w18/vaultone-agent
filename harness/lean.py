"""`vaultone run --lean`: a coding run with nobody to ask, on the smallest start a model needs.

A normal session starts with about 2,850 tokens of instructions and 21 tools: memory, skills, other agents, messages.
None of that helps a model fix one bug alone in a folder. This is six tools and a page of instructions."""
from __future__ import annotations

import os

TOOLS = ("bash", "read_file", "edit_file", "write_file", "grep", "view_image")
STEPS = 200

PROMPT = """You are vaultone, a coding agent alone in a terminal. Nobody answers questions: work until the task is completely done, check the result by running it, then finish with a short summary of what you changed.

- Look before you change: find the code that matters, read it, and reproduce the problem when there is one.
- Fix the cause, in the way this project does things. Then run the tests that cover it, and the ones near it.
- Each bash call is a fresh shell in {workspace}: `cd` and variables do not carry over. It is stopped after 120 s unless you set timeout (seconds, up to 600). Start servers and long jobs with `nohup CMD > NAME.log 2>&1 &`; they keep running after you finish.
- Trust what the task and its files say (dates, versions, paths, data) over what you remember.
- Leave no scratch files behind. If something could not be done, say so plainly.
{notes}
Working directory: {workspace}"""


def prompt(workspace: str) -> str:
    """The instructions, with the project's own AGENTS.md or CLAUDE.md when it has one."""
    notes = ""
    for name in ("AGENTS.md", "CLAUDE.md"):
        path = os.path.join(workspace, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                notes = f"\nThis project's own instructions ({name}):\n{f.read(12_000).strip()}\n"
            break
    return PROMPT.format(workspace=workspace.replace("\\", "/"), notes=notes)
