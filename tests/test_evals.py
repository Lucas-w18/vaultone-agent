"""The eval suite is only worth running if every task is solvable and none passes untouched."""
import os

import pytest

from harness import evals

TASKS = evals.load_tasks()
RIGHT = "The worker reads WORKER_PORT from deploy/worker.env in production.\nPORT: 9310"


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_fails_as_given_and_passes_with_its_solution(task, tmp_path):
    bare, solved = tmp_path / "bare", tmp_path / "solved"
    task.prepare(str(bare))
    assert not task.check(str(bare), "PORT: 8100")[0]
    solution = os.path.join(task.dir, "solution")
    task.prepare(str(solved), solution if os.path.isdir(solution) else None)
    ok, why = task.check(str(solved), RIGHT)
    assert ok, why


def test_every_task_is_checked_by_hidden_tests_or_an_answer():
    assert len(TASKS) >= 12
    for t in TASKS:
        assert t.hidden or t.answer, t.name
        assert t.answer or os.path.isdir(os.path.join(t.dir, "solution")), t.name


def test_editing_a_protected_file_fails(tmp_path):
    task = next(t for t in TASKS if t.name == "fix-ledger")
    task.prepare(str(tmp_path), os.path.join(task.dir, "solution"))
    (tmp_path / "test_inventory.py").write_text("def test_nothing():\n    pass\n")
    ok, why = task.check(str(tmp_path), "")
    assert not ok and "test_inventory.py" in why


def test_unknown_task_names_are_refused():
    with pytest.raises(ValueError, match="no-such"):
        evals.load_tasks(["fix-ledger", "no-such"])
