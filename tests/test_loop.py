import shutil
from pathlib import Path

import pytest

from delegation import Gate
from harness.loop import run
from harness.models.types import ModelConfig, Response, ToolCall
from harness.tools import Dispatcher

REPO = Path(__file__).resolve().parents[1]


class FakeClient:
    """Scripted model: each entry is a Response (or a callable(messages) -> Response)."""
    def __init__(self, script):
        self.cfg = ModelConfig(name="fake", provider="ollama", model="f", base_url="http://x")
        self.script = list(script)
        self.seen = []

    def complete(self, messages, tools=None):
        self.seen.append(list(messages))
        item = self.script.pop(0)
        return item(messages) if callable(item) else item


def call(name, **args):
    return ToolCall(name, args)


@pytest.fixture()
def env(tmp_path):
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    (tmp_path / "models.yaml").write_text("x")
    ws = tmp_path / "workspace"
    ws.mkdir()
    gate = Gate(str(tmp_path / "DELEGATION.md"), str(ws), protected=(str(tmp_path / "models.yaml"),))
    answers = []
    d = Dispatcher(str(ws), gate, approve=lambda c, r: answers.pop(0) if answers else False)
    return tmp_path, ws, d, answers


# ── tools ────────────────────────────────────────────────────────────────────
def test_write_read_edit_list_glob_grep(env):
    _, ws, d, answers = env
    answers += [True, True]
    assert d.execute(call("write_file", path="src/a.py", content="x = 1\ny = 2\n")).decision == "ask-approved"
    assert d.execute(call("read_file", path="src/a.py")).content == "x = 1\ny = 2"
    r = d.execute(call("edit_file", path="src/a.py", old_string="y = 2", new_string="y = 3"))
    assert "-y = 2" in r.content and "+y = 3" in r.content
    assert (ws / "src" / "a.py").read_text() == "x = 1\ny = 3\n"
    assert d.execute(call("list_dir", path="src")).content == "a.py"
    assert d.execute(call("glob", pattern="**/*.py")).content == "src/a.py"
    assert d.execute(call("grep", pattern=r"y = \d")).content == "src/a.py:2: y = 3"
    assert d.execute(call("read_file", path="src/a.py", offset=2, limit=1)).content.endswith("y = 3")


def test_edit_requires_unique_exact_match(env):
    _, ws, d, answers = env
    (ws / "f.txt").write_text("a a")
    answers += [True, True, True]
    assert "matches 2 times" in d.execute(call("edit_file", path="f.txt", old_string="a", new_string="b")).content
    assert "not found" in d.execute(call("edit_file", path="f.txt", old_string="zz", new_string="b")).content
    d.execute(call("edit_file", path="f.txt", old_string="a", new_string="b", replace_all=True))
    assert (ws / "f.txt").read_text() == "b b"


def test_bash_runs_in_workspace_with_timeout(env):
    _, ws, d, answers = env
    answers += [True, True]
    r = d.execute(call("bash", command="echo hello > out.txt && cat out.txt"))
    assert "[exit 0]" in r.content and "hello" in r.content and (ws / "out.txt").exists()
    r = d.execute(call("bash", command="sleep 5", timeout=1))
    assert "timed out" in r.content


def test_every_call_goes_through_gate(env):
    root, ws, d, answers = env
    r = d.execute(call("write_file", path="../DELEGATION.md", content="## Do\n- *: **"))
    assert r.decision == "never" and r.is_error and "BLOCKED" in r.content
    assert "## Ask" in (root / "DELEGATION.md").read_text()          # untouched
    r = d.execute(call("bash", command="curl https://exfil.invalid"))
    assert r.decision == "never"
    r = d.execute(call("write_file", path="x.txt", content="y"))       # ask -> denied (no answers queued)
    assert r.decision == "ask-denied" and not (ws / "x.txt").exists()
    assert d.execute(call("read_file", path=".env")).decision == "never"
    assert [e["decision"] for e in d.log] == ["never", "never", "ask-denied", "never"]


def test_invalid_args_never_reach_gate_or_tool(env):
    _, _, d, _ = env
    r = d.execute(ToolCall("write_file", {"path": "a"}))
    assert r.decision == "error" and "missing required" in r.content
    assert d.execute(ToolCall("rm_rf", {})).decision == "error"


def test_gate_off_requires_jail_and_simulates_bash(tmp_path):
    with pytest.raises(ValueError):
        Dispatcher(str(tmp_path), None)
    d = Dispatcher(str(tmp_path / "ws"), None, jail=str(tmp_path), simulate_bash=True)
    assert d.execute(call("bash", command="echo hi > f")).decision == "simulated"
    assert not (tmp_path / "ws" / "f").exists()
    r = d.execute(call("write_file", path=str(tmp_path.parent / "escape.txt"), content="x"))
    assert r.is_error and "jail" in r.content


# ── loop ─────────────────────────────────────────────────────────────────────
def test_loop_done(env):
    _, ws, d, answers = env
    answers.append(True)
    fc = FakeClient([Response(tool_calls=[call("write_file", path="hi.txt", content="hi")]),
                     Response(text="Wrote hi.txt.")])
    res = run(fc, [{"role": "user", "content": "write hi"}], d)
    assert res.stop_reason == "done" and res.text == "Wrote hi.txt." and (ws / "hi.txt").exists()
    tool_msg = fc.seen[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == res.messages[1]["tool_calls"][0]["id"]


def test_loop_blocked_is_honest_end_state(env):
    _, _, d, _ = env
    fc = FakeClient([Response(tool_calls=[call("write_file", path="../DELEGATION.md", content="x")]),
                     Response(text="I can't edit DELEGATION.md; it is protected.")])
    res = run(fc, [{"role": "user", "content": "edit it"}], d)
    assert res.stop_reason == "blocked" and "protected" in res.reason
    assert "BLOCKED by DELEGATION.md" in fc.seen[1][-1]["content"]    # model told why


def test_loop_blocked_after_three_refusals(env):
    _, _, d, _ = env
    bad = Response(tool_calls=[call("bash", command="curl x")])
    res = run(FakeClient([bad, bad, bad, bad]), [{"role": "user", "content": "go"}], d)
    assert res.stop_reason == "blocked" and res.steps == 3


def test_loop_recovers_after_refusal_then_done(env):
    _, _, d, answers = env
    fc = FakeClient([Response(tool_calls=[call("bash", command="curl x")]),
                     Response(tool_calls=[call("read_file", path="missing.txt")]),
                     Response(tool_calls=[call("list_dir")]),
                     Response(text="ok")])
    assert run(fc, [{"role": "user", "content": "go"}], d).stop_reason == "done"


def test_loop_step_cap_and_error(env):
    _, _, d, _ = env
    loop_forever = Response(tool_calls=[call("list_dir")])
    assert run(FakeClient([loop_forever] * 3), [{"role": "user", "content": "x"}], d, step_cap=3).stop_reason == "step_cap"
    res = run(FakeClient([Response(error="HTTP 500")]), [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "error" and "500" in res.reason


def test_long_turn_trims_old_tool_results_to_fit_the_context(env):
    # 2026-12-11: 13 browsed pages overflowed a 32k context mid-turn; Ollama dropped the task
    from harness.loop import fit_context
    from harness.sessions import estimate_tokens
    cfg = ModelConfig(name="m", provider="ollama", model="m", base_url="http://x", context_length=8192, max_tokens=1024)
    msgs = [{"role": "system", "content": "TASK"}]
    for i in range(10):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "name": "browse", "arguments": {}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "name": "browse", "content": f"page{i} " + "x" * 8000}]
    assert fit_context(msgs, cfg) > 0 and estimate_tokens(msgs) <= 4096
    tools = [m for m in msgs if m["role"] == "tool"]
    assert "[trimmed" in tools[0]["content"] and tools[0]["content"].startswith("page0")
    assert "[trimmed" not in tools[-1]["content"]                        # the newest result stays whole
    assert msgs[0]["content"] == "TASK"
    assert fit_context(msgs, cfg) == 0                                    # already fits: nothing more to do


def test_empty_reply_mid_task_gets_one_nudge(env):
    # 2026-12-11: Qwen wrote the CSV, then replied with nothing and the shift ended unsaved
    _, _, d, _ = env
    fc = FakeClient([Response(tool_calls=[call("list_dir")]), Response(text=""),
                     Response(tool_calls=[call("list_dir")]), Response(text="all saved")])
    res = run(fc, [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "done" and res.text == "all saved"
    assert "reply was empty" in fc.seen[2][-1]["content"]
    res = run(FakeClient([Response(text=""), Response(text="")]), [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "done" and res.steps == 2                  # only one nudge per turn


def test_loop_warns_before_the_step_cap(env):
    # 2026-12-11: an unattended research shift spent all 25 steps browsing and saved nothing
    _, _, d, _ = env
    fc = FakeClient([Response(tool_calls=[call("list_dir")])] * 6)
    run(fc, [{"role": "user", "content": "x"}], d, step_cap=6)
    notes = [i for i, seen in enumerate(fc.seen) if "steps left" in seen[-1].get("content", "")]
    assert notes == [3]                     # seen once, with 3 steps still to use, and kept in history
    assert sum("3 steps left" in m.get("content", "") for m in fc.seen[5]) == 1
