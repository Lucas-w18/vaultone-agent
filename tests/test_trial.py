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


def _skill(folder):
    t = folder / "trials" / "one"
    (t / "hidden").mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: tidy\ndescription: Tidies a table when asked to.\n---\nDo it.\n", encoding="utf-8")
    (t / "task.yaml").write_text("prompt: tidy it\nanswer: done\n", encoding="utf-8")
    (t / "hidden" / "test_it.py").write_text("def test_it():\n    assert 1 == 1\n", encoding="utf-8")
    return folder


def test_a_score_ends_when_the_exam_changes_and_not_when_a_score_is_added(tmp_path):
    d = _skill(tmp_path / "tidy")
    out = {"tasks": 4, "with": 4, "without": 1, "seconds": 9, "seconds_before": 9, "take": True}
    trial.keep(str(d), "m", out)
    trial.keep(str(d), "m", out)
    assert trial.proof(str(d)).startswith("4 of 4 tasks with it")
    (d / "trials" / "one" / "hidden" / "test_it.py").write_text("def test_it():\n    pass\n", encoding="utf-8")
    assert trial.proof(str(d)) == ""                             # an easier exam, the same text


def test_only_a_trusted_skill_is_tried_because_a_trial_runs_its_code(tmp_path, monkeypatch, capsys):
    from harness import cli
    home, tried = tmp_path / "home", []
    monkeypatch.setattr(trial, "skill", lambda folder, *a, **k: tried.append(folder) or (_ for _ in ()).throw(ValueError("enough")))
    mine, strange = _skill(home / "skills" / "tidy"), _skill(tmp_path / "download" / "tidy2")
    (tmp_path / "models.yaml").write_text("default: a\nmodels:\n  a: {provider: ollama, model: a}\n", encoding="utf-8")
    go = lambda what: cli.main(["--home", str(home), "--models", str(tmp_path / "models.yaml"), "skills", "trial", what])      # noqa: E731
    assert go(str(strange)) == 2 and not tried and "Read it first" in capsys.readouterr().out
    go("tidy")
    assert [str(x) for x in tried] == [str(mine)]


def test_a_build_fails_when_too_few_tasks_pass(tmp_path, monkeypatch):
    from harness import cli, evals
    (tmp_path / "models.yaml").write_text("default: a\nmodels:\n  a: {provider: ollama, model: a}\n", encoding="utf-8")
    monkeypatch.setattr(evals, "run_suite", lambda *a, **k: {"passed": 3, "total": 4, "score": .75, "seconds": 1})
    go = lambda *more: cli.main(["--home", str(tmp_path), "--models", str(tmp_path / "models.yaml"), "eval", *more])      # noqa: E731
    assert (go(), go("--at-least", "75"), go("--at-least", "80")) == (0, 0, 1)
