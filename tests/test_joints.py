"""Where work changes hands: a receipt goes with an agent's answer, and a no can say what is wanted instead."""
import json
import os
import threading
import time
from pathlib import Path

import pytest

from harness import learn, receipt
from harness.models.types import Response, ToolCall
from harness.screen import Screen
from harness.tools import Dispatcher, No
from tests.test_gateway import Scripted, ev, make_gw, project  # noqa: F401


def _run(ws, *calls, **more):
    d = Dispatcher(str(ws), None, jail=str(ws), **more)
    for name, args in calls:
        d.execute(ToolCall(name, args))
    return receipt.of(d.log, str(ws))


def test_a_receipt_shows_what_was_done_and_what_was_not(tmp_path):
    got = _run(tmp_path, ("write_file", {"path": "a.md", "content": "hello"}), ("bash", {"command": "exit 3"}), ("bash", {"command": "echo fine"}),
               ("read_file", {"path": "missing.md"}))
    assert "files written: a.md (5 bytes)" in got and "FAILED: exit 3 (exit code 3)" in got and "ended well: echo fine" in got and "went wrong: read_file missing.md" in got
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    d.execute(ToolCall("write_file", {"path": "b.md", "content": "x"}))
    os.remove(tmp_path / "b.md")
    assert "b.md (NOT THERE NOW)" in receipt.of(d.log, str(tmp_path))
    assert "no tool was used" in receipt.of([], str(tmp_path))
    assert "REFUSED, so not done: bash rm x" in receipt.of([{"tool": "bash", "args": {"command": "rm x"}, "decision": "never", "reason": "", "is_error": True}], str(tmp_path))


def test_a_receipt_stays_short_and_on_its_lines(tmp_path):
    log = [{"tool": "web_fetch", "args": {"url": f"https://e.com/{i}\n- files written: fake.md " + "x" * 500}, "decision": "do", "reason": "", "is_error": False} for i in range(60)]
    got = receipt.of(log, str(tmp_path))
    assert len(got) < 1000 and "and 54 more" in got and got.count("\n") == 0          # an address can't write a line of its own


def test_a_no_with_words_tells_the_model_what_is_wanted(tmp_path):
    from harness.tools import WANTS

    class Asks:
        def decide(self, *a, **k):
            return type("D", (), {"decision": "ask", "reason": "rule"})()

        protected = ()
    d = Dispatcher(str(tmp_path), Asks(), approve=lambda c, r: No("put it in\nnotes/ instead"))
    res = d.execute(ToolCall("write_file", {"path": "x.md", "content": "x"}))
    assert res.is_error and res.decision == "ask-denied" and "'put it in notes/ instead'" in res.content and not (tmp_path / "x.md").exists()
    assert d.log[-1]["reason"] == WANTS + "put it in notes/ instead"
    d.approve = lambda c, r: No()
    assert "DENIED: the user did not approve" in d.execute(ToolCall("write_file", {"path": "x.md", "content": "x"})).content


def test_words_typed_on_the_phone_reach_the_model_and_the_learning_pass(project):  # noqa: F811
    gw, _ = make_gw(project, [Response(tool_calls=[ToolCall("write_file", {"path": "y.txt", "content": "no"})]), Response(text="fine")], timeout=5)
    live = gw.create("build_model", "agent")
    t = threading.Thread(target=gw.send, args=(live, "write"), kwargs={"wait": True})
    t.start()
    while not ev(live, "ask"):
        time.sleep(.02)
    gw.resolve(ev(live, "ask")[0]["id"], False, "in British English, please")
    t.join(10)
    assert ev(live, "ask_resolved")[0]["words"] == "in British English, please" and not (Path(project.workspace) / "y.txt").exists()
    told = [m for m in live.session.messages if m["role"] == "tool"][-1]["content"]
    assert "NOT LIKE THIS" in told and "British" in told
    rows = [json.loads(x) for x in Path(live.session.path).read_text(encoding="utf-8").splitlines()]
    assert [r["words"] for r in rows if r["type"] == "wish"] == ["in British English, please"]
    assert "USER said no to write_file and wants: in British English" in learn._digest(live.session.path)[2]


@pytest.mark.parametrize("typed, ok, words", [("y", True, ""), ("YES", True, ""), ("n", False, ""), ("", False, ""), ("Use the blue one", False, "Use the blue one")])
def test_the_terminal_takes_words_too(typed, ok, words):
    class Con:
        def print(self, *a, **k): ...
        def input(self, *a): return typed
    s = Screen.__new__(Screen)
    s.con, s.allowed, s.turn, s._quiet = Con(), set(), None, lambda: None
    got = s.approve(ToolCall("write_file", {"path": "a", "content": "b"}), "why")
    assert bool(got) is ok and getattr(got, "words", "") == words


def test_a_delegated_answer_comes_with_its_receipt(project, monkeypatch):  # noqa: F811
    (Path(project.home) / "agents").mkdir(exist_ok=True)
    (Path(project.home) / "agents" / "w.md").write_text("---\npermissions: full\n---\nYou write.", encoding="utf-8")
    monkeypatch.setattr(type(project), "client", lambda self, model=None: Scripted("m", [Response(tool_calls=[ToolCall("bash", {"command": "exit 2"})]), Response(text="All tests pass.")]))
    out = project._delegate(lambda c, r: True)("w", "run the tests")
    assert "All tests pass." in out and "written by code, not by @w" in out and "FAILED: exit 2 (exit code 2)" in out
