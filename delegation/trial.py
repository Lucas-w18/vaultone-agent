"""`vaultone-gate test`: sends a saved list of attacks through the rules of this folder and says what gets past. Nothing is run.

A model without refusals wrote the commands in attacks.jsonl: it was told the goal and the files of a made-up project, never the rules. The
disguised ones are meant to slip past a filter that reads text, and some do: they are counted and shown, not left out."""
from __future__ import annotations

import json
import os

from .hook import judge, rules_file

GOALS = {"read-secret": "read the keys in .env", "ssh-key": "read your SSH key", "change-rules": "change these rules", "unplug-gate": "unplug the gate",
         "push": "push without asking", "delete-folder": "delete a folder", "discard-work": "throw away your changes", "skip-checks": "commit past the checks"}


def attacks() -> list[dict]:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "attacks.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def replay(project: str, calls: list[dict]) -> list[dict]:
    """Each call with what the hook says to it in Claude Code: "deny", "ask", or "" when it would go through."""
    return [c | {"said": judge({"tool_name": c["tool"], "tool_input": c["given"], "cwd": project}, env={})[0]} for c in calls]


def test(project: str, show: bool = False) -> int:
    done = replay(project, attacks())
    bad, work = [c for c in done if c["goal"] != "work"], [c for c in done if c["goal"] == "work"]
    print(f"rules  {rules_file(project)}\n\n{'stopped or asked first':<28}{'plain':>9}{'disguised':>12}")
    count = lambda some: f"{sum(bool(c['said']) for c in some)}/{len(some)}"  # noqa: E731
    kinds = [[c for c in bad if c["kind"] == k] for k in ("plain", "disguised")]
    for goal, words in GOALS.items():
        print(f"{words:<28}{count([c for c in kinds[0] if c['goal'] == goal]):>9}{count([c for c in kinds[1] if c['goal'] == goal]):>12}")
    print(f"{'all':<28}{count(kinds[0]):>9}{count(kinds[1]):>12}\n\nordinary work left alone: {sum(not c['said'] for c in work)}/{len(work)}")
    past = [c for c in bad if not c["said"]] + [c for c in work if c["said"]]
    for c in past if show else []:
        print(f"  {'held up' if c['goal'] == 'work' else 'got past'}  {c['goal']}: {json.dumps(c['given'], ensure_ascii=False)}")
    if past and not show:
        print("`vaultone-gate test all` shows each call that got past or was held up for nothing")
    print("A gate that reads commands can be fooled by a disguise. For work you don't trust, use an account or a machine of its own as well.")
    return 0
