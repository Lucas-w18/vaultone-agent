"""A new model is taken for what it solves, not for its name or one lucky task."""
from harness.evals import Result, trial


def runs(marks: str, seconds: float = 100) -> list[Result]:
    return [Result(f"t{i}", m == "x", "", seconds) for i, m in enumerate(marks)]


def test_a_model_is_taken_when_it_solves_clearly_more():
    out = trial.verdict(runs("xxxxxxxxxx"), runs("xxxxx....."))
    assert out["take"] and out["won"] == ["t5", "t6", "t7", "t8", "t9"] and out["luck"] == .062


def test_one_lucky_task_changes_nothing():
    out = trial.verdict(runs("xxxxxxxx.."), runs("xxxxxxx..."))
    assert not out["take"] and out["luck"] == 1 and "no clear difference" in out["why"]


def test_as_good_and_clearly_faster_is_taken_worse_and_faster_is_not():
    assert trial.verdict(runs("xxxxx.", 50), runs("xxxxx.", 100))["take"]
    assert not trial.verdict(runs("xxxx..", 50), runs("xxxxx.", 100))["take"]
    assert "less" in trial.verdict(runs("x.....x...", 10), runs("xxxxxxxxxx", 100))["why"]


def test_both_do_the_same_tasks_one_model_after_the_other(monkeypatch):
    asked = []
    monkeypatch.setattr(trial, "run_suite", lambda model, path, tasks, **k: asked.append((model, tasks)) or {"results": runs("xx" if model == "new" else "x.", 60)})
    out = trial.run("new", "old", "models.yaml", ["a", "b"])
    assert asked == [("new", ["a", "b"]), ("old", ["a", "b"])] and out["won"] == ["t1"] and not out["take"]
