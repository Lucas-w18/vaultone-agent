"""vaultone improve keeps new working rules only when the eval suite says they help, and refuses rules
that name things from the tasks."""
import json
from types import SimpleNamespace

import pytest

from harness import evals, improve

TASKS = evals.load_tasks(["fix-ledger", "needle", "lru-cache"])


class Proposer:
    def __init__(self, text):
        self.text, self.prompts = text, []

    def activate(self):
        pass

    def complete(self, messages, tools=None):
        self.prompts.append(messages[-1]["content"])
        return SimpleNamespace(text=self.text)


def scripted(monkeypatch, outcomes):
    """outcomes: guidance -> {task: [pass, pass, ...]} consumed run by run."""
    calls = []

    def run_suite(model, models_path, tasks, guidance="", record=None, label="", on_result=None):
        calls.append((label, [t.name for t in tasks]))
        results = [evals.Result(t.name, outcomes[guidance][t.name].pop(0), "hidden tests fail: 1 failed", 1.0,
                                trace="> bash pytest\n  1 failed") for t in tasks]
        return {**evals.summarize(results), "results": results}
    monkeypatch.setattr(evals, "run_suite", run_suite)
    return calls


RULES = "- Run the tests before you finish and read the whole failure."


def test_a_better_candidate_is_kept_after_the_reruns(monkeypatch, tmp_path):
    calls = scripted(monkeypatch, {
        "": {"fix-ledger": [True], "needle": [False, False], "lru-cache": [False]},
        RULES: {"fix-ledger": [True], "needle": [True, True], "lru-cache": [False]},
    })
    p = Proposer(RULES)
    row = improve.run_round(str(tmp_path), "m", "models.yaml", p, TASKS, say=lambda _m: None)
    assert row["kept"] and row["gain"] == 2 and row["changed"] == ["needle"]
    assert (tmp_path / "evals" / "guidance.md").read_text().strip() == RULES
    assert "hidden tests fail" in p.prompts[0] and "> bash pytest" in p.prompts[0]
    assert [c[0] for c in calls] == ["improve-baseline", "improve-candidate", "improve-confirm-baseline",
                                     "improve-confirm-candidate"]
    log = [json.loads(x) for x in (tmp_path / "evals" / "improve.jsonl").read_text().splitlines()]
    assert log[-1]["kept"] is True


def test_a_lucky_run_does_not_count(monkeypatch, tmp_path):
    scripted(monkeypatch, {
        "": {"fix-ledger": [True], "needle": [False, True], "lru-cache": [True]},
        RULES: {"fix-ledger": [True], "needle": [True, False], "lru-cache": [True]},
    })
    row = improve.run_round(str(tmp_path), "m", "models.yaml", Proposer(RULES), TASKS, say=lambda _m: None)
    assert not row["kept"] and row["gain"] == 0
    assert not (tmp_path / "evals" / "guidance.md").exists()


@pytest.mark.parametrize("text", ["- In inventory.py, ship() must not oversell.", "- Answer PORT: 9310.",
                                  "- Call check_digit with the six digits."])
def test_rules_that_name_the_tasks_are_refused_unscored(monkeypatch, tmp_path, text):
    calls = scripted(monkeypatch, {"": {"fix-ledger": [False], "needle": [False], "lru-cache": [True],
                                        "find-answer": [False]}})
    row = improve.run_round(str(tmp_path), "m", "models.yaml", Proposer(text),
                            evals.load_tasks(["fix-ledger", "needle", "lru-cache", "find-answer"])
                            if "9310" in text else TASKS, say=lambda _m: None)
    assert not row["kept"] and "names things from the tasks" in row["why"]
    assert [c[0] for c in calls] == ["improve-baseline"]


def test_apply_writes_and_replaces_the_block(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# mine\n\nkeep this\n")
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "guidance.md").write_text("- rule one\n")
    improve.apply(str(tmp_path))
    (tmp_path / "evals" / "guidance.md").write_text("- rule two\n")
    improve.apply(str(tmp_path))
    text = (tmp_path / "AGENTS.md").read_text()
    assert "keep this" in text and "rule two" in text and "rule one" not in text
    assert text.count(improve.START) == 1 and text.count(improve.END) == 1


def test_apply_without_kept_rules_changes_nothing(tmp_path):
    assert "no kept guidance" in improve.apply(str(tmp_path))
    assert not (tmp_path / "AGENTS.md").exists()


def test_rules_that_lose_on_the_holdout_are_dropped(monkeypatch, tmp_path):
    held = evals.load_tasks(["refactor"])
    for new, kept in (([False], False), ([True], True)):
        calls = scripted(monkeypatch, {
            "": {"fix-ledger": [True], "needle": [False, False], "lru-cache": [True], "refactor": [True]},
            RULES: {"fix-ledger": [True], "needle": [True, True], "lru-cache": [True], "refactor": list(new)}})
        home = tmp_path / str(kept)
        row = improve.run_round(str(home), "m", "models.yaml", Proposer(RULES), TASKS, say=lambda _m: None, holdout=held)
        assert row["kept"] is kept and row["holdout"] == [1, int(kept)]
        assert (home / "evals" / "guidance.md").exists() is kept
        assert calls[-1] == ("improve-holdout-candidate", ["refactor"])


def test_errors_several_live_sessions_hit_reach_the_proposer(monkeypatch, tmp_path):
    d = tmp_path / "sessions"
    d.mkdir()
    for i in range(3):
        rows = [{"role": "tool", "name": "read_file", "is_error": True, "content": f"error: no file 'C:\\x\\{i}.md'"}]
        if i == 0:
            rows.append({"role": "tool", "name": "bash", "is_error": True, "content": "error: only once"})
        (d / f"{i}.jsonl").write_text("".join(json.dumps({"message": m}) + "\n" for m in rows))
    p = Proposer("")
    scripted(monkeypatch, {"": {"fix-ledger": [True], "needle": [False], "lru-cache": [True]}})
    improve.run_round(str(tmp_path), "m", "models.yaml", p, TASKS, say=lambda _m: None)
    assert "read_file: error: no file" in p.prompts[0] and "3 times in 3 sessions" in p.prompts[0]
    assert "only once" not in p.prompts[0]


def test_evolved_rules_are_judged_like_any_other_and_the_search_goes_on_next_time(monkeypatch, tmp_path):
    pytest.importorskip("gepa")
    held, runs = evals.load_tasks(["refactor"]), []

    def run_suite(model, models_path, tasks, guidance="", record=None, label="", on_result=None):
        runs.append(label)
        results = [evals.Result(t.name, t.name != "needle" or good in guidance, "hidden tests fail", 1.0, trace="> bash")
                   for t in tasks]
        return {**evals.summarize(results), "results": results}
    monkeypatch.setattr(evals, "run_suite", run_suite)
    good, p = "never seen", Proposer("- Look at " + max(improve.tokens(TASKS), key=len) + " first.")
    go = lambda: improve.evolve(str(tmp_path), "m", "models.yaml", p, TASKS, 1.5 / 3600, say=lambda _m: None,   # noqa: E731
                                holdout=held, batch=3)
    row = go()                                           # rules that name a task are never scored
    assert not row["kept"] and "no better rules yet" in row["why"] and "was refused" in p.prompts[1]
    good, p.text = RULES, RULES
    runs.clear()
    row = go()
    assert row["kept"] and row["holdout"] == [1, 1] and "improve-holdout-candidate" in runs
    assert row["tried"] > 3 and (tmp_path / "evals" / "guidance.md").read_text().strip() == RULES


def test_an_agents_file_that_cannot_be_read_is_not_written_over(tmp_path, monkeypatch):
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "guidance.md").write_text("- look first")
    mine = tmp_path / "AGENTS.md"
    mine.write_text("My own rules")
    real = open

    def busy(path, *a, **k):
        if str(path) == str(mine):
            raise PermissionError(13, "used by another program")
        return real(path, *a, **k)
    monkeypatch.setattr("builtins.open", busy)
    with pytest.raises(PermissionError):
        improve.apply(str(tmp_path))
    monkeypatch.undo()
    assert mine.read_text() == "My own rules"
