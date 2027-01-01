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


@pytest.mark.parametrize("tool,args", [("write_file", {"content": "\ud800"}),
                                       ("edit_file", {"old_string": "one", "new_string": "\ud800"})])
def test_failed_write_keeps_original(env, tool, args):
    _, ws, d, answers = env
    answers.append(True)
    p = ws / "work.txt"
    p.write_bytes(b"one")
    result = d.execute(call(tool, path=p.name, **args))
    assert result.is_error and "UnicodeEncodeError" in result.content
    assert p.read_bytes() == b"one" and list(ws.iterdir()) == [p]


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_append_preserves_utf16(env, encoding):
    _, ws, d, answers = env
    answers += [True, True]
    p = ws / "log.txt"
    p.write_bytes("\ufeffone".encode(encoding))
    for text in ("two\r\n", "three"):
        assert not d.execute(call("write_file", path=p.name, content=text, append=True)).is_error
    assert p.read_bytes() == "\ufeffone\ntwo\r\nthree".encode(encoding)


def test_concurrent_edits_to_different_lines_both_stick(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from harness import tools
    p = tmp_path / "text.txt"
    p.write_bytes(b"a\nb\n")
    writing, second_done = threading.Event(), threading.Event()
    write = tools._write_text

    def slow(path, content):
        if content == "A\nb\n":
            writing.set()
            second_done.wait(.5)
        write(path, content)

    monkeypatch.setattr(tools, "_write_text", slow)

    def edit(letter):
        d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
        return d.execute(call("edit_file", path=p.name, old_string=letter, new_string=letter.upper()))

    with ThreadPoolExecutor() as pool:
        first = pool.submit(edit, "a")
        assert writing.wait(3)
        second = edit("b")
        second_done.set()
        assert not first.result().is_error and not second.is_error
    assert p.read_bytes() == b"A\nB\n"


def test_edit_preserves_crlf_when_old_string_includes_it(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes(b"a\r\nb\r\n")
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    r = d.execute(call("edit_file", path=p.name, old_string="a\r\nb", new_string="x\ny"))
    assert not r.is_error and p.read_bytes() == b"x\r\ny\r\n"


def test_glob_literal_base(env):
    _, ws, d, _ = env
    for folder in ("build[1]", "build1"):
        (ws / folder).mkdir()
        (ws / folder / "a.py").touch()
    assert d.execute(call("glob", path="build[1]", pattern="*.py")).content == "build[1]/a.py"


def test_write_file_appends_on_a_new_line(env):
    _, ws, d, answers = env
    answers += [True, True, True]
    (ws / "journal.md").write_text("## day 1\nfirst", newline="")
    r = d.execute(call("write_file", path="journal.md", content="## day 2\nsecond\n", append=True))
    assert r.content.startswith("Appended")
    d.execute(call("write_file", path="journal.md", content="## day 3\n", append=True))
    assert (ws / "journal.md").read_text() == "## day 1\nfirst\n## day 2\nsecond\n## day 3\n"
    d.execute(call("write_file", path="new.md", content="hello", append=True))
    assert (ws / "new.md").read_text() == "hello"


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


def test_refused_again_and_again_a_run_is_told_to_leave_it_then_ends(env):
    _, _, d, _ = env
    bad = Response(tool_calls=[call("bash", command="curl x")])
    fc = FakeClient([bad] * 9)
    res = run(fc, [{"role": "user", "content": "go"}], d)
    assert res.stop_reason == "blocked" and res.steps == 6
    assert ["Leave that" in seen[-1].get("content", "") for seen in fc.seen] == [False, False, False, True, False, False]
    # the work was done, only the check was refused: it gets to say so (12-22, a fix that was ready ended without an answer)
    res = run(FakeClient([bad, bad, bad, Response(text="Fixed; I could not run curl.")]), [{"role": "user", "content": "go"}], d)
    assert res.text == "Fixed; I could not run curl." and res.steps == 4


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
    assert run(FakeClient([loop_forever] * 4), [{"role": "user", "content": "x"}], d, step_cap=3).stop_reason == "step_cap"
    res = run(FakeClient([Response(error="HTTP 500")]), [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "error" and "500" in res.reason


def test_long_turn_trims_old_tool_results_to_fit_the_context(env):
    # 13 browsed pages overflowed a 32k context mid-turn; Ollama dropped the task
    from harness.loop import fit_context
    from harness.sessions import estimate_tokens
    cfg = ModelConfig(name="m", provider="ollama", model="m", base_url="http://x", context_length=8192, max_tokens=1024)
    msgs = [{"role": "system", "content": "TASK"}]
    for i in range(10):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "name": "browse", "arguments": {}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "name": "browse", "content": f"page{i} " + "x" * 8000}]
    assert fit_context(msgs, cfg) > 0 and estimate_tokens(msgs) <= 4096
    tools = [m for m in msgs if m["role"] == "tool"]
    assert "shortened to fit" in tools[0]["content"] and tools[0]["content"].startswith("page0")
    assert "[trimmed" not in tools[-1]["content"]                        # the newest result stays whole
    assert msgs[0]["content"] == "TASK"
    assert fit_context(msgs, cfg) == 0                                    # already fits: nothing more to do


def test_empty_reply_mid_task_gets_one_nudge(env):
    # Qwen wrote the CSV, then replied with nothing and the shift ended unsaved
    _, _, d, _ = env
    fc = FakeClient([Response(tool_calls=[call("list_dir")]), Response(text=""),
                     Response(tool_calls=[call("list_dir")]), Response(text="all saved")])
    res = run(fc, [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "done" and res.text == "all saved"
    assert "reply was empty" in fc.seen[2][-1]["content"]


def test_second_empty_reply_is_an_error(env):
    res = run(FakeClient([Response(), Response()]), [{"role": "user", "content": "x"}], env[2])
    assert res.stop_reason == "error" and res.reason and res.steps == 2  # only one nudge per turn


def test_only_a_failed_tool_and_empty_replies_is_not_success(env):
    env[3].append(True)
    script = [Response(tool_calls=[call("read_file", path="missing.txt")]), Response(), Response()]
    res = run(FakeClient(script), [{"role": "user", "content": "read it"}], env[2])
    assert res.stop_reason == "error" and res.reason


def test_work_that_ends_without_a_word_is_done(env):
    res = run(FakeClient([Response(tool_calls=[call("list_dir", path=".")]), Response(), Response()]), [{"role": "user", "content": "x"}], env[2])
    assert res.stop_reason == "done" and not res.reason


def test_review_replaces_the_whole_draft_including_its_cut_prefix(env):
    fc = FakeClient([Response(text="draft ", cut=True), Response(text="end"), Response(text="corrected")])
    res = run(fc, [{"role": "user", "content": "x"}], env[2], review=lambda: "check again")
    assert res.text == "corrected"


def test_loop_warns_before_the_step_cap(env):
    # an unattended research shift spent all 25 steps browsing and saved nothing
    _, _, d, _ = env
    fc = FakeClient([Response(tool_calls=[call("list_dir")])] * 7)
    run(fc, [{"role": "user", "content": "x"}], d, step_cap=6)
    notes = [i for i, seen in enumerate(fc.seen) if "steps left" in seen[-1].get("content", "")]
    assert notes == [3]                     # seen once, with 3 steps still to use, and kept in history
    assert sum("3 steps left" in m.get("content", "") for m in fc.seen[5]) == 1


def test_a_wrong_path_comes_back_with_where_the_file_is(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "TASKS.md").write_text("one")
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    res = d.execute(ToolCall("read_file", {"path": "TASKS.md"}, "1"))
    assert res.is_error and "docs/TASKS.md" in res.content
    res = d.execute(ToolCall("read_file", {"path": "nope.md"}, "2"))
    assert res.is_error and "'nope.md' in the workspace" in res.content


def test_a_finished_agent_checks_its_own_diff_once(env):
    from harness.checkpoints import checkpoint, review_request
    tmp, ws, d, answers = env
    answers += [True, True]
    (ws / "old.py").write_text("x = 1\n")
    checkpoint(str(ws), str(tmp), "task")
    fc = FakeClient([Response(tool_calls=[call("write_file", path="new.py", content="y = 1\n")]), Response(text="done"),
                     Response(tool_calls=[call("write_file", path="new.py", content="y = 2\n")]), Response(text="fixed")])
    res = run(fc, [{"role": "user", "content": "add y"}], d, review=lambda: review_request(str(ws), str(tmp)))
    assert res.text == "fixed" and res.stop_reason == "done"
    checks = [m["content"] for m in res.messages if "check your work" in m["content"]]
    assert len(checks) == 1 and "+y = 1" in checks[0] and "x = 1" not in checks[0]


def test_an_agent_that_changed_nothing_is_not_asked_to_check(env):
    from harness.checkpoints import checkpoint, review_request
    tmp, ws, d, _ = env
    checkpoint(str(ws), str(tmp), "question")
    fc = FakeClient([Response(text="42")])
    assert run(fc, [{"role": "user", "content": "?"}], d, review=lambda: review_request(str(ws), str(tmp))).text == "42"


def test_the_model_gets_its_earlier_thinking_back_where_the_config_says_so(tmp_path):
    import json

    import httpx

    from harness.loop import fit_context, run
    from harness.models import ModelClient, ModelConfig
    from harness.tools import Dispatcher
    for keep in (True, False):
        sent = []

        def answer(request, sent=sent):
            sent.append(json.loads(request.content)["messages"])
            m = {"content": "", "reasoning_content": "I look first", "tool_calls": [
                {"id": "c", "type": "function", "function": {"name": "list_dir", "arguments": "{}"}}]} if len(sent) == 1 else {"content": "ok"}
            return httpx.Response(200, json={"choices": [{"message": m}]})
        c = ModelClient(ModelConfig(name="m", provider="openai", model="m", base_url="http://h/v1", thinking="separate_field",
                                    thinking_in_history=keep), http=httpx.Client(transport=httpx.MockTransport(answer)))
        assert run(c, [{"role": "user", "content": "go"}], Dispatcher(str(tmp_path), None, jail=str(tmp_path))).text == "ok"
        assert sent[1][1].get("reasoning_content") == ("I look first" if keep else None)
    cfg = ModelConfig(name="m", provider="openai", model="m", base_url="http://h/v1", context_length=8192, max_tokens=2000)
    msgs = [{"role": "user", "content": "x"}] + [{"role": "assistant", "content": "a", "thinking": "t" * 4000} for _ in range(8)]
    assert fit_context(msgs, cfg) and [bool(m.get("thinking")) for m in msgs[1:]] == [False] * 4 + [True] * 4


def test_a_long_run_is_trimmed_rarely_and_its_old_pictures_go_first():
    # a trim at every step made the server read 50,000 tokens and every picture again, 4 to 7 minutes a step
    from harness.loop import fit_context
    from harness.sessions import estimate_tokens
    cfg = ModelConfig(name="m", provider="ollama", model="m", base_url="http://x", context_length=65536, max_tokens=8192)
    msgs, trims = [{"role": "system", "content": "TASK"}], 0
    for i in range(120):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "name": "browse", "arguments": {}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "name": "browse", "content": f"page{i} " + "x" * 6000,
                  **({"images": ["QUJD"]} if i % 5 == 0 else {})}]
        trims += bool(fit_context(msgs, cfg))
        assert estimate_tokens(msgs) <= 65536 - 8192 - 4096
    assert 3 <= trims <= 20                                      # it was 82
    shown = [i for i, m in enumerate(msgs) if m.get("images")]
    assert shown and min(shown) > len(msgs) // 2


def test_a_reply_cut_at_the_length_limit_is_not_taken_for_an_answer(env):
    from harness.loop import CUT_TEXT, CUT_THINKING
    _, _, d, _ = env
    fc = FakeClient([Response(text="", cut=True), Response(text="First half, ", cut=True), Response(text="second half.")])
    res = run(fc, [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "done" and res.text == "First half, second half."
    assert fc.seen[1][-1]["content"] == CUT_THINKING and fc.seen[2][-1]["content"] == CUT_TEXT
    res = run(FakeClient([Response(text="more", cut=True)] * 9), [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "done" and res.steps == 4                   # a model that never ends is not asked for ever


def test_continuation_preserves_json_and_spaces(env):
    from tests.test_models import ModelClient, cfg, ollama_msg, scripted
    _, _, d, _ = env
    parts = ['{"quantity":12', '34,"name":"a ', ' b"}']
    replies = [dict(ollama_msg(t), done_reason="length") for t in parts[:-1]] + [ollama_msg(parts[-1])]
    client = ModelClient(cfg(), http=scripted(replies, []))
    assert run(client, [{"role": "user", "content": "json"}], d).text == "".join(parts)


def test_every_provider_says_when_a_reply_was_cut(tmp_path):
    import json

    import httpx

    from harness.models import ModelClient
    reply = {"openai": {"choices": [{"message": {"content": "half"}, "finish_reason": "length"}]},
             "ollama": {"message": {"content": "half"}, "done": True, "done_reason": "length"}}
    line = {"openai": "data: " + json.dumps({"choices": [{"delta": {"content": "half"}, "finish_reason": "length"}]}) + "\n\ndata: [DONE]\n\n",
            "ollama": json.dumps(reply["ollama"]) + "\n"}
    for name in reply:
        def answer(request, name=name):
            stream = json.loads(request.content).get("stream")
            return httpx.Response(200, text=line[name]) if stream else httpx.Response(200, json=reply[name])
        c = ModelClient(ModelConfig(name="m", provider=name, model="m", base_url="http://h/v1"),
                        http=httpx.Client(transport=httpx.MockTransport(answer)))
        assert c.complete([{"role": "user", "content": "x"}]).cut and c.complete([{"role": "user", "content": "x"}], on_delta=lambda t: None).cut


def test_a_call_that_was_cut_off_does_not_break_every_later_request(tmp_path):
    # llama.cpp answered 500 to the whole conversation as long as half a write_file call was in it
    import json

    import httpx

    from harness.models import ModelClient
    sent = []

    def answer(request):
        body = json.loads(request.content)
        sent.append(body)
        for m in body["messages"]:
            for c in m.get("tool_calls") or []:
                assert isinstance(json.loads(c["function"]["arguments"]), dict)
        if len(sent) <= 3:
            f = {"name": "write_file", "arguments": '{"path": "a.html", "content": "<!doctype'}
            return httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"tool_calls": [{"id": "c", "type": "function", "function": f}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    c = ModelClient(ModelConfig(name="m", provider="openai", model="m", base_url="http://h/v1", max_tokens=99),
                    http=httpx.Client(transport=httpx.MockTransport(answer)))
    res = run(c, [{"role": "user", "content": "go"}], Dispatcher(str(tmp_path), None, jail=str(tmp_path)))
    assert res.stop_reason == "done" and res.text == "ok" and len(sent) == 4
    assert "99 tokens" in sent[1]["messages"][-1]["content"] and "append" in sent[1]["messages"][-1]["content"]


def test_a_built_in_skill_brings_scripts_a_command_may_run(tmp_path):
    from harness.app import Project
    p = Project.at(str(tmp_path / "home"))
    d = p.dispatcher(p.skills(), approve=lambda c, r: True)
    said = d.execute(ToolCall("load_skill", {"name": "code-video"})).content
    assert ".skills/code-video/scripts/<name>" in said and (Path(d.workspace) / ".skills/code-video/scripts/render.py").is_file()
    assert not d.execute(call("bash", command="python .skills/code-video/scripts/scene.py")).content.startswith("BLOCKED")


def _reading(n, size):
    """n files read, `size` characters each."""
    out = [{"role": "system", "content": "TASK"}, {"role": "user", "content": "go"}]
    for i in range(n):
        out += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "name": "read_file", "arguments": {"path": f"{i}"}}]},
                {"role": "tool", "tool_call_id": f"c{i}", "name": "read_file", "content": "x" * size}]
    return out


def test_the_context_is_measured_by_what_the_server_counted(env):
    # code and tables take more tokens than four characters each: 15 long runs died of it and 12 ended without a word
    from harness.loop import fit_context
    from harness.sessions import estimate_tokens
    _, _, d, _ = env
    cfg = ModelConfig(name="m", provider="ollama", model="m", base_url="http://x", context_length=65536, max_tokens=8192)
    msgs = _reading(8, 20_000)
    assert fit_context(msgs, cfg) == 0 and fit_context([dict(m) for m in msgs], cfg, scale=1.4) > 0
    sizes = []
    reply = lambda r: lambda m: sizes.append(estimate_tokens(m)) or r                                       # noqa: E731
    fc = FakeClient([reply(Response(tool_calls=[call("list_dir")], usage={"input_tokens": 60_000})), reply(Response(text="done"))])
    fc.cfg = cfg
    assert run(fc, msgs, d).stop_reason == "done"
    assert sizes[0] > 40_000 and sizes[1] < 30_000 and sum("shortened to fit" in m["content"] for m in msgs) >= 3
    assert msgs[0]["content"] == "TASK" and msgs[1]["content"] == "go"


def test_a_request_the_server_finds_too_long_is_shortened_and_sent_again(env):
    from harness.sessions import estimate_tokens
    _, _, d, _ = env
    for said in ('m: HTTP 400: {"error":{"code":400,"message":"request (65605 tokens) exceeds the available context size (65536 tokens)"}}',
                 "m: HTTP 400: This model's maximum context length is 65536 tokens", "m: HTTP 400: prompt is too long: 70000 tokens > 65536"):
        fc = FakeClient([Response(error=said), Response(error=said), Response(text="done")])
        fc.cfg = ModelConfig(name="m", provider="ollama", model="m", base_url="http://x", context_length=65536, max_tokens=8192)
        assert run(fc, _reading(8, 20_000), d).text == "done"
        assert len(fc.script) == 0 and fc.cfg.context_length == 65536
    fc = FakeClient([Response(error=said)] * 9)                      # nothing left to shorten: it ends, with the reason
    res = run(fc, [{"role": "user", "content": "x"}], d)
    assert res.stop_reason == "error" and len(fc.seen) == 1 and estimate_tokens(res.messages) < 10


def test_a_chat_too_long_without_tool_output_is_summarized_and_goes_on(env):
    # long replies, not tool results, filled a phone chat: nothing could be shortened and the owner got the server's 400
    _, _, d, _ = env
    said = 'm: HTTP 400: {"error":{"code":400,"message":"request (65573 tokens) exceeds the available context size (65536 tokens)"}}'
    long = [{"role": "system", "content": "sys"}] + [{"role": r, "content": r[0] * 12_000} for _ in range(10) for r in ("user", "assistant")]
    fc = FakeClient([Response(error=said), Response(text="They built the bear page."), Response(text="done")])
    fc.cfg = ModelConfig(name="m", provider="ollama", model="m", base_url="http://x", context_length=65536, max_tokens=8192)
    seen = []
    res = run(fc, long + [{"role": "user", "content": "go on"}], d, on_event=lambda k, e: seen.append(k))
    assert res.text == "done" and "compacted" in seen
    assert res.messages[0]["content"] == "sys" and "They built the bear page." in fc.seen[2][1]["content"]
    assert len(fc.seen[1][1]["content"]) <= 2 * 65536 + 200          # what is summarized fits the model too


def test_a_run_out_of_steps_still_says_what_it_did(env):
    # 11 of 11 runs at the limit spent their last steps on tools and ended without a word: the user got "stopped after 60 steps"
    from harness.loop import LAST_WORD
    _, _, d, _ = env
    busy = Response(tool_calls=[call("list_dir")])
    seen = []
    fc = FakeClient([busy, busy, Response(text="Half done: a.md is written.", tool_calls=[call("list_dir")])])
    res = run(fc, [{"role": "user", "content": "x"}], d, step_cap=2, on_event=lambda k, e: seen.append(e.get("text")) if k == "assistant" else None)
    assert (res.stop_reason, res.text, seen[-1]) == ("step_cap",) + ("Half done: a.md is written.",) * 2
    assert fc.seen[2][-1]["content"] == LAST_WORD and len(d.log) == 2                 # its last call did not run
    assert res.messages[-1] == {"role": "assistant", "content": res.text}
    for last in (busy, Response(error="HTTP 500")):                                   # nothing to say: as it was
        res = run(FakeClient([busy, last]), [{"role": "user", "content": "x"}], d, step_cap=1)
        assert (res.stop_reason, res.text, res.messages[-1]["role"]) == ("step_cap", "", "tool")


def test_a_long_file_comes_with_an_outline_of_the_rest(tmp_path):
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    read = lambda **a: d.execute(ToolCall("read_file", a)).content                                          # noqa: E731
    body = "    x = 1  # a comment\n" * 20
    (tmp_path / "big.py").write_text("# note\n" + "".join(f"def f{i}(a):\n{body}" for i in range(80)))
    got = read(path="big.py")
    line = next(ln for ln in got.splitlines() if ln.endswith("def f60(a):"))                     # not shown, but found
    assert len(got) < 14_500 and "go on with offset=" in got.splitlines()[0] and "x = 1" not in got.split("[The rest")[1]
    assert "def f60(a):" in read(path="big.py", offset=int(line.split(":")[0]), limit=2)
    (tmp_path / "log.md").write_text("# Log\n" + "".join(f"\nT{i}. do this\n" + "more words\n" * 20 for i in range(150)))
    assert "T140. do this" in read(path="log.md")                                                # few headings: where paragraphs start
    (tmp_path / "rows.csv").write_text("a,b,c,d\n" * 5000)                                       # nothing to outline: as before
    assert len(read(path="rows.csv")) > 19_000 and "[The rest" not in read(path="rows.csv") + read(path="big.py", offset=2)
    (tmp_path / "fits.py").write_text("def a():\n    pass\n" * 500)
    assert read(path="fits.py").startswith("def a()") and "[The rest" not in read(path="fits.py")


def test_the_same_call_with_the_same_result_is_pointed_out(env):
    ws, _, d, _ = env
    same, other = Response(tool_calls=[call("list_dir")]), Response(tool_calls=[call("glob", pattern="*.zzz")])
    fc = FakeClient([same, same, other, same, same, same, Response(text="done")])
    assert run(fc, [{"role": "user", "content": "go"}], d).stop_reason == "done"
    assert ["same call 3 times" in seen[-1].get("content", "") for seen in fc.seen] == [False] * 6 + [True]


def test_a_long_page_says_what_was_not_read_and_goes_on_from_there(monkeypatch):
    import httpx

    from harness import web
    page = "a" * web.MAX_TEXT + "THE END OF IT"
    monkeypatch.setattr(web, "_get", lambda _c, _u: httpx.Response(200, headers={"content-type": "text/plain"}, content=page.encode()))
    first = web.fetch("https://example.org/long")
    assert len(first) < 20_000                                                # past it the tool cuts the way to the next part off
    assert "THE END" not in first and f"start={web.MAX_TEXT}" in first and f"of {len(page)}" in first
    rest = web.fetch("https://example.org/long", start=web.MAX_TEXT)
    assert "THE END OF IT" in rest and "not read" not in rest
    assert "shorter" in web.fetch("https://example.org/long", start=99_999)
