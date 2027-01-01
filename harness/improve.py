"""vaultone improve: the harness rewrites its own working instructions and keeps a change only when the
eval suite (harness.evals) says the agent got better.

One round:
  1. Score the current guidance (<home>/evals/guidance.md; none at first) on the suite.
  2. Show the proposer model that guidance plus every failed task: its prompt, why the check failed, and
     the agent's trace, plus the tool errors the live agents keep hitting (harness.friction). It writes new guidance: general working rules, never facts about a task.
  3. Refuse a candidate that names anything from the tasks (a file, an identifier, an answer) or runs
     over MAX_CHARS: rules that only fit these tasks would score well here and help nowhere else.
  4. Score the candidate. Tasks whose result changed run once more with both, so one lucky run does not
     count; the candidate goes on only if it still passes more.
  5. With holdout tasks, run both on those too. The proposer never saw them, so rules that only suit the tasks
     they were written from show up here: the candidate is kept only if it does not lose any ground.
`evolve` (needs `pip install gepa`, MIT) searches longer before it judges: GEPA keeps a family of rule sets, writes
each new one from the failures of a few tasks, and goes on with the ones that win on different tasks. The family is
saved in evals/evolve, so every night goes on where the last one stopped. Its best set then takes steps 4 and 5.
Kept guidance goes to guidance.md and every round to evals/improve.jsonl. With apply, the guidance is
also written into <home>/AGENTS.md between markers, where every agent reads it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

from delegation.rules import read_text

from . import evals, friction
from .gpu import model_turn
from .state import _atomic_write

MAX_CHARS = 2500
START, END = "<!-- vaultone improve: start -->", "<!-- vaultone improve: end -->"

PROPOSE = """You improve the standing instructions of a coding agent. The agent works alone: it gets a task,
uses tools (read/write/edit files, run shell commands, search) and gives a final answer. Nobody answers its
questions mid-task.

Its current instructions:
<instructions>
{guidance}
</instructions>

It just ran an evaluation of {total} tasks and passed {passed}. These are the tasks it failed, with why the
hidden check failed and what it did (`> tool args` lines, then results, then its final reply):
{failures}

Tool errors this kind of agent keeps hitting in daily work:
{friction}

Write the complete new instructions: short, general working rules that fix the habits behind these
failures (how to explore, verify, edit, finish and answer). They must help on any coding task, so never
name a file, function, value or task from above. Keep the rules that still help, drop ones that do not.
At most {max_chars} characters. Reply with the instructions only, as a markdown list."""


def tokens(tasks: list[evals.Task]) -> set[str]:
    """Names from the tasks, in lower case, that a candidate may not contain."""
    return {n.lower() for t in tasks for n in t.names() if len(n) >= 4 and not n.startswith("__")}


def leaks(text: str, names: set[str]) -> list[str]:
    low = text.lower()
    return sorted(n for n in names if re.search(r"(?<![a-z0-9_])" + re.escape(n) + r"(?![a-z0-9_])", low))


def failures_text(results: list[evals.Result], tasks: dict[str, evals.Task]) -> str:
    out = []
    for r in results:
        if not r.passed:
            out.append(f"### Task\n{tasks[r.task].prompt}\n\nCheck: {r.why}\n\nTrace:\n{r.trace or '(none)'}")
    return "\n\n".join(out)


def propose(client, guidance: str, summary: dict, tasks: dict[str, evals.Task],
            errors: str = "") -> str:
    prompt = PROPOSE.format(guidance=guidance or "(none yet)", total=summary["total"], passed=summary["passed"],
                            failures=failures_text(summary["results"], tasks), friction=errors or "(none)",
                            max_chars=MAX_CHARS)
    with model_turn(timeout=evals.LOCK_TIMEOUT, who="Self-improvement", doing="Writing better working rules", spare=True):
        client.activate()
        text = client.complete([{"role": "user", "content": prompt}]).text or ""
    return re.sub(r"^```\w*\n|\n```\s*$", "", text.strip()).strip()


def refusal(candidate: str, names: set[str]) -> str:
    """Why a candidate is not worth a score; empty when it is."""
    if not candidate:
        return "the proposer gave no guidance"
    if len(candidate) > MAX_CHARS:
        return f"the candidate is {len(candidate)} chars, over {MAX_CHARS}"
    if found := leaks(candidate, names):
        return "the candidate names things from the tasks: " + ", ".join(found[:8])
    return ""


def run_round(home: str, model: str, models_path: str, proposer, task_list: list[evals.Task],
              say=print, holdout: list[evals.Task] | None = None) -> dict:
    """One round; returns the record written to improve.jsonl."""
    d = os.path.join(home, "evals")
    os.makedirs(d, exist_ok=True)
    record = os.path.join(d, "results.jsonl")
    guidance = _read(os.path.join(d, "guidance.md"))
    by_name = {t.name: t for t in task_list}
    say(f"baseline: {len(task_list)} tasks on {model}")
    base = evals.run_suite(model, models_path, task_list, guidance, record, "improve-baseline")
    say(f"baseline {base['passed']}/{base['total']}")
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "baseline": base["passed"],
           "total": base["total"], "kept": False}
    if base["passed"] == base["total"]:
        return _log(d, {**row, "why": "every task passed: the suite needs harder tasks"})
    candidate = propose(proposer, guidance, base, by_name, friction.report(home))
    row["candidate"] = candidate
    if why := refusal(candidate, tokens(task_list)):
        return _log(d, {**row, "why": why})
    say("candidate:\n" + candidate)
    return _judge(d, row, model, models_path, by_name, guidance, candidate, base, say, holdout)


def _judge(d, row, model, models_path, by_name, guidance, candidate, base, say, holdout) -> dict:
    """Steps 4 and 5: score the candidate against the baseline, and keep it only if it holds."""
    gpath, record = os.path.join(d, "guidance.md"), os.path.join(d, "results.jsonl")
    cand = evals.run_suite(model, models_path, list(by_name.values()), candidate, record, "improve-candidate")
    say(f"candidate {cand['passed']}/{cand['total']}")
    base_ok = {r.task: int(r.passed) for r in base["results"]}
    cand_ok = {r.task: int(r.passed) for r in cand["results"]}
    changed = [n for n in base_ok if base_ok[n] != cand_ok[n]]
    if changed:
        say("rerunning the tasks that changed: " + ", ".join(changed))
        again = [by_name[n] for n in changed]
        for r in evals.run_suite(model, models_path, again, guidance, record, "improve-confirm-baseline")["results"]:
            base_ok[r.task] += int(r.passed)
        for r in evals.run_suite(model, models_path, again, candidate, record, "improve-confirm-candidate")["results"]:
            cand_ok[r.task] += int(r.passed)
    gain = sum(cand_ok.values()) - sum(base_ok.values())
    row.update(candidate_passed=cand["passed"], changed=changed, gain=gain)
    if gain <= 0:
        return _log(d, {**row, "why": f"dropped: {gain:+d} task runs against the baseline, counting the reruns"})
    why = f"kept: {gain:+d} task runs over the baseline, counting the reruns"
    if holdout:
        say(f"holdout: {len(holdout)} tasks the proposer never saw")
        old = evals.run_suite(model, models_path, holdout, guidance, record, "improve-holdout-baseline")["passed"]
        new = evals.run_suite(model, models_path, holdout, candidate, record, "improve-holdout-candidate")["passed"]
        row["holdout"] = [old, new]
        if new < old:
            return _log(d, {**row, "why": f"dropped: better on its own tasks but {new} against {old} on the holdout"})
        why += f"; {new} against {old} on the holdout"
    _write(gpath, candidate)
    return _log(d, {**row, "kept": True, "why": why})


def evolve(home: str, model: str, models_path: str, proposer, task_list: list[evals.Task], hours: float,
           say=print, holdout: list[evals.Task] | None = None, batch: int = 2) -> dict:
    """Search for better rules with GEPA for `hours`, then judge its best set like any other candidate."""
    import gepa
    from gepa.core.adapter import EvaluationBatch
    from gepa.utils import TimeoutStopCondition
    d = os.path.join(home, "evals")
    os.makedirs(d, exist_ok=True)
    guidance, record = _read(os.path.join(d, "guidance.md")), os.path.join(d, "results.jsonl")
    by_name, names, errors = {t.name: t for t in task_list}, tokens(task_list), friction.report(home)
    key = hashlib.sha256("\n".join([model, guidance, *sorted(by_name)]).encode()).hexdigest()[:12]

    class Adapter:
        def evaluate(self, batch, candidate, capture_traces=False):
            tried = [by_name[n] for n in batch]
            rs = evals.run_suite(model, models_path, tried, candidate["rules"], record, "evolve")["results"]
            say("  " + ", ".join(f"{r.task} {'pass' if r.passed else 'FAIL'}" for r in rs))
            return EvaluationBatch(outputs=[r.why for r in rs], scores=[float(r.passed) for r in rs],
                                   trajectories=rs if capture_traces else None)

        def make_reflective_dataset(self, candidate, eval_batch, components_to_update):
            return {"rules": [{"result": r} for r in eval_batch.trajectories]}

        def propose_new_texts(self, candidate, reflective_dataset, components_to_update):
            rs = [x["result"] for x in reflective_dataset["rules"]]
            hint = errors
            for _ in range(2):
                text = propose(proposer, candidate["rules"], {**evals.summarize(rs), "results": rs}, by_name, hint)
                if not (why := refusal(text, names)):
                    say("new rules:\n" + text)
                    return {"rules": text}
                say("refused: " + why)
                hint = f"{errors}\n\nYour last answer was refused: {why}. Write general rules without that."
            return {"rules": candidate["rules"]}

    say(f"evolving rules for {model} on {len(task_list)} tasks, {hours:g} h")
    found = gepa.optimize(
        seed_candidate={"rules": guidance}, trainset=list(by_name), adapter=Adapter(), reflection_minibatch_size=batch,
        cache_evaluation=True, run_dir=os.path.join(d, "evolve", key), track_best_outputs=False,
        stop_callbacks=TimeoutStopCondition(hours * 3600), logger=type("Log", (), {"log": staticmethod(say)})())
    best = found.best_candidate["rules"]
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "kept": False, "total": len(task_list),
           "family": found.num_candidates, "tried": found.total_metric_calls}
    if best == guidance:
        return _log(d, {**row, "why": f"no better rules yet: {found.num_candidates} set(s) in the family, "
                                      f"{found.total_metric_calls} task runs"})
    say("the best of the family goes to the judge")
    base = evals.run_suite(model, models_path, task_list, guidance, record, "improve-baseline")
    return _judge(d, {**row, "baseline": base["passed"], "candidate": best}, model, models_path, by_name, guidance, best,
                  base, say, holdout)


def apply(home: str) -> str:
    """Put the kept guidance into <home>/AGENTS.md between the markers, replacing an earlier copy."""
    guidance = _read(os.path.join(home, "evals", "guidance.md"))
    if not guidance:
        return "no kept guidance yet: run `vaultone improve` first"
    path = os.path.join(home, "AGENTS.md")
    text = _read(path)
    block = f"{START}\n## Working rules the eval suite kept\n\n{guidance}\n{END}"
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    text = pattern.sub(lambda _m: block, text) if pattern.search(text) else (text.rstrip() + "\n\n" + block).lstrip()
    _write(path, text + "\n")
    return f"wrote the kept guidance into {path}"


def _log(d: str, row: dict) -> dict:
    with open(os.path.join(d, "improve.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _read(path: str) -> str:
    try:
        return read_text(path).strip()
    except FileNotFoundError:                   # only then: taken for empty, an AGENTS.md that could not be read was written over
        return ""


def _write(path: str, text: str) -> None:
    _atomic_write(path, text.rstrip() + "\n")
