"""The SWE-bench runner: reading each project's test output, and refusing runs that looked up the answer."""
import json
import subprocess

import pytest

from harness.evals import swebench

DJANGO_LOG = """test_lower (utils.test_text.TextTests) ... ok
test_doc (utils.test_text.TextTests)
Slugs keep unicode when asked. ... ok
test_upper (utils.test_text.TextTests) ... FAIL
test_slow (utils.test_text.TextTests) ... skipped 'no database'
======================================================================
FAIL: test_upper (utils.test_text.TextTests)
"""


def test_django_output_with_and_without_docstrings():
    got = swebench.parse_django(DJANGO_LOG)
    assert got["test_lower (utils.test_text.TextTests)"] and got["test_slow (utils.test_text.TextTests)"]
    assert got["test_doc (utils.test_text.TextTests)"] and got["Slugs keep unicode when asked."]
    assert got["test_upper (utils.test_text.TextTests)"] is False


def test_sympy_output():
    got = swebench.parse_sympy("test_latex ok\ntest_mul F\ntest_pow E\ntest_known f\n")
    assert got == {"test_latex": True, "test_mul": False, "test_pow": False, "test_known": True}


@pytest.mark.parametrize("name, args", [("web_search", "{}"), ("bash", "pip install -U django"),
                                        ("bash", "git clone https://example.com/x"),
                                        ("read_file", r"C:\\home\\evals\\swe\\verified.jsonl")])
def test_a_run_that_looked_outside_does_not_count(name, args):
    assert "does not count" in swebench.SweTask("t", "", "").audit([("read_file", "a.py"), (name, args)])


def test_a_url_in_an_edit_is_not_going_online():
    assert swebench.SweTask("t", "", "").audit([("edit_file", "see https://example.com, curl it"), ("bash", "git diff")]) == ""


def _repo(tmp_path):
    """A one-file `sympy` with a bug, mirrored the way setup does it."""
    src = tmp_path / "src"
    (src / "bin").mkdir(parents=True)
    (src / "lib.py").write_text("def double(x):\n    return x\n")
    (src / "test_lib.py").write_text("")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run([*git, *args], cwd=src, check=True)
    root = tmp_path / "swe"
    subprocess.run(["git", "clone", "-q", "--bare", str(src), str(root / "repos" / "sympy.git")], check=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=src, capture_output=True, text=True, check=True).stdout.strip()
    return str(root), sha


def test_the_agent_starts_from_the_code_before_the_fix_and_cannot_edit_the_hidden_tests(tmp_path, monkeypatch):
    root, sha = _repo(tmp_path)
    patch = ("diff --git a/test_lib.py b/test_lib.py\n--- a/test_lib.py\n+++ b/test_lib.py\n"
             "@@ -0,0 +1,2 @@\n+def test_double():\n+    assert double(2) == 4\n")
    row = {"instance_id": "sympy__sympy-1", "repo": "sympy/sympy", "version": "1.0", "base_commit": sha, "split": "train",
           "problem_statement": "double(2) returns 2", "test_patch": patch, "fail_to_pass": ["test_double"],
           "pass_to_pass": [], "ok": True}
    (tmp_path / "swe" / "proven.jsonl").write_text(json.dumps(row) + "\n" + json.dumps({**row, "ok": False}) + "\n")
    [task] = swebench.load(root, "train")
    assert swebench.load(root, "holdout") == []
    ws = tmp_path / "ws"
    task.prepare(str(ws))
    assert "return x\n" in (ws / "lib.py").read_text() and "double(2) returns 2" in task.prompt
    log = subprocess.run(["git", "log", "--oneline"], cwd=ws, capture_output=True, text=True, check=True).stdout
    assert len(log.splitlines()) == 1
    (ws / "test_lib.py").write_text("def test_double():\n    pass\n")
    seen = {}

    def run(argv, **kw):
        if argv[0] == "git":
            return real(argv, **kw)
        seen["test"] = (ws / "test_lib.py").read_text()
        return subprocess.CompletedProcess(argv, 0, "test_double ok\n", "")
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", run)
    assert task.check(str(ws), "") == (True, "hidden tests pass")
    assert "double(2) == 4" in seen["test"]
