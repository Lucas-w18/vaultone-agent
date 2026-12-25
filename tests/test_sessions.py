import json
import shutil
from pathlib import Path

import pytest

from harness.app import Project
from harness.models.types import Response, ToolCall
from harness.sessions import Session, compact, estimate_tokens
from tests.test_loop import FakeClient

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "home"))
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    return Project.at(str(tmp_path), models_path=str(REPO / "models.yaml"))


def test_save_and_resume_roundtrip(project):
    p = project
    answers = [True]
    d = p.dispatcher(p.skills(), approve=lambda c, r: answers.pop(0))
    s = Session.create(p.sessions_dir, "fake", "SYS v1")
    fc = FakeClient([Response(tool_calls=[ToolCall("write_file", {"path": "a.txt", "content": "A"})]),
                     Response(text="done writing")])
    res = s.run_turn(fc, d, "write a.txt", handoff_path=p.handoff_path)
    assert res.stop_reason == "done"
    r2 = Session.resume(p.sessions_dir, s.id, "SYS v2")
    assert r2.messages[0] == {"role": "system", "content": "SYS v2"}     # prompt rebuilt on resume
    assert [m["role"] for m in r2.messages[1:]] == ["user", "assistant", "tool", "assistant"]
    assert r2.turns == 1 and r2.model == "fake"
    listing = Session.list(p.sessions_dir)
    assert listing[0]["id"] == s.id and listing[0]["first"] == "write a.txt"


def test_resume_survives_torn_last_line(project):
    s = Session.create(project.sessions_dir, "fake", "SYS")
    s._write({"type": "message", "message": {"role": "user", "content": "hi"}})
    with open(s.path, "a", encoding="utf-8") as f:
        f.write('{"type": "message", "mess')
    again = Session.resume(project.sessions_dir, s.id, "SYS")
    assert again.messages[1]["content"] == "hi"
    again._write({"type": "message", "message": {"role": "user", "content": "next"}})
    assert "next" in json.dumps(Session.resume(project.sessions_dir, s.id, "SYS").messages)


def test_compaction_keeps_tail_and_no_orphan_tool_results():
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(10):
        msgs += [{"role": "user", "content": f"u{i} " + "x" * 400},
                 {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "name": "list_dir", "arguments": {}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "name": "list_dir", "content": "files"},
                 {"role": "assistant", "content": f"a{i}"}]
    fc = FakeClient([Response(text="SUMMARY: did ten things")])
    new, reason = compact(fc, msgs, keep_tail=6)
    assert reason.startswith("summarized") and new[0]["content"] == "sys"
    assert new[1]["role"] == "user" and "SUMMARY: did ten things" in new[1]["content"]
    assert estimate_tokens(new) < estimate_tokens(msgs)
    ids_called = {c["id"] for m in new for c in m.get("tool_calls") or []}
    assert all(m["tool_call_id"] in ids_called for m in new if m["role"] == "tool")
    assert "SUMMARY" not in fc.seen[0][0]["content"] and "u0" in fc.seen[0][1]["content"]


def test_compaction_failure_is_honest():
    msgs = [{"role": "system", "content": "s"}] + [{"role": "user", "content": f"m{i}"} for i in range(20)]
    new, reason = compact(FakeClient([Response(error="boom")]), msgs, keep_tail=4)
    assert "truncated" in reason and "summarization failed" in new[1]["content"]


def test_session_compacts_near_context_limit_and_persists_snapshot(project):
    s = Session.create(project.sessions_dir, "fake", "SYS")
    s.messages += [{"role": "user", "content": "y" * 4000}, {"role": "assistant", "content": "ok"}] * 6
    fc = FakeClient([Response(text="SUMMARY"), Response(text="answer")])
    fc.cfg.context_length = 4000
    d = project.dispatcher(project.skills())
    s.run_turn(fc, d, "next question")
    assert s.compactions == 1 and len(s.messages) < 15
    lines = [json.loads(l) for l in Path(s.path).read_text(encoding="utf-8").splitlines()]
    assert any(l["type"] == "snapshot" for l in lines)
    r = Session.resume(project.sessions_dir, s.id, "SYS")
    assert "SUMMARY" in json.dumps(r.messages) and r.messages[-1]["content"] == "answer"


def test_memory_tools_go_through_gate(project):
    p = project
    answers = [False, True, True, True]
    d = p.dispatcher(p.skills(), approve=lambda c, r: answers.pop(0))
    assert d.execute(ToolCall("memory_write", {"target": "user", "action": "add", "content": "likes tea"})).decision == "ask-denied"
    assert not (Path(p.root) / "USER.md").exists()
    assert d.execute(ToolCall("memory_write", {"target": "user", "action": "add", "content": "likes tea"})).decision == "ask-approved"
    d.execute(ToolCall("memory_write", {"target": "user", "action": "add", "content": "lives near the sea"}))
    assert d.execute(ToolCall("memory_read", {"target": "user"})).decision == "do"
    assert (Path(p.root) / "USER.md").read_text() == "likes tea\nlives near the sea\n"
    r = d.execute(ToolCall("memory_write", {"target": "user", "action": "replace", "old_text": "tea", "content": "coffee"}))
    assert not r.is_error and "likes coffee" in (Path(p.root) / "USER.md").read_text()
    # identity files are injected into the prompt on the next session
    assert "likes coffee" in p.system_prompt(p.skills())
    # the model cannot write MEMORY.md / HANDOFF.md / sessions directly
    for path in ("../MEMORY.md", "../HANDOFF.md", "../sessions/x.jsonl"):
        assert d.execute(ToolCall("write_file", {"path": path, "content": "x"})).decision == "never"


def test_handoff_is_append_only_per_session(project):
    p = project
    d = p.dispatcher(p.skills(), approve=lambda c, r: True)
    s = Session.create(p.sessions_dir, "fake", "SYS")
    s.run_turn(FakeClient([Response(tool_calls=[ToolCall("write_file", {"path": "x.py", "content": "1"})]),
                           Response(text="made x.py")]), d, "make x.py", handoff_path=p.handoff_path)
    s.run_turn(FakeClient([Response(tool_calls=[ToolCall("bash", {"command": "curl evil"})]),
                           Response(text="cannot")]), d, "upload it", handoff_path=p.handoff_path)
    first = Path(p.handoff_path).read_text()
    s2 = Session.create(p.sessions_dir, "fake", "SYS")
    s2.run_turn(FakeClient([Response(text="hi")]), d, "hello", handoff_path=p.handoff_path)
    text = Path(p.handoff_path).read_text()
    assert text.startswith(first)                              # append-only
    assert f"## Session {s.id}" in text and f"## Session {s2.id}" in text
    assert "did: write_file x.py" in text and "stop: blocked" in text and "[never]" in text


def _stopped(project, tool):
    """A session whose turn is cut short while `tool` runs, after one finished step."""
    d = project.dispatcher(project.skills(), approve=lambda c, r: True)
    s = Session.create(project.sessions_dir, "fake", "SYS")
    fc = FakeClient([Response(tool_calls=[ToolCall("write_file", {"path": "a.txt", "content": "hi"})]),
                     Response(tool_calls=[ToolCall("list_dir", {"path": "."}), ToolCall("list_dir", {"path": "."})])])
    d._t_list_dir = tool
    return s, fc, d


def _well_formed(messages):
    calls = [c["id"] for m in messages for c in m.get("tool_calls") or []]
    return calls == [m["tool_call_id"] for m in messages if m["role"] == "tool"] and messages[-1]["role"] == "assistant"


def test_ctrl_c_keeps_the_work_and_leaves_a_usable_chat(project):
    def stop(path="."):
        raise KeyboardInterrupt
    s, fc, d = _stopped(project, stop)
    with pytest.raises(KeyboardInterrupt):
        s.run_turn(fc, d, "write a.txt")
    assert _well_formed(s.messages)
    again = Session.resume(project.sessions_dir, s.id, "SYS")
    assert again.messages[1:] == s.messages[1:] and "a.txt" in json.dumps(again.messages)


def test_a_crash_loses_one_step_and_not_the_turn(project):
    seen = []

    def crash(path="."):
        seen.append(Session.resume(project.sessions_dir, s.id, "SYS"))      # what is on disk at this moment
        raise KeyboardInterrupt
    s, fc, d = _stopped(project, crash)
    with pytest.raises(KeyboardInterrupt):
        s.run_turn(fc, d, "write a.txt")
    assert _well_formed(seen[0].messages) and "a.txt" in json.dumps(seen[0].messages)


def test_the_tool_list_counts_towards_a_full_context(project):
    s = Session.create(project.sessions_dir, "fake", "SYS")
    fc = FakeClient([Response(text="summary")])
    s.messages += [{"role": r, "content": "x" * 400} for r in ("user", "assistant") * 10]
    assert s.maybe_compact(fc) is None
    assert s.maybe_compact(fc, overhead=fc.cfg.context_length) and s.compactions == 1


def test_a_session_starts_with_the_map_and_opens_notes_when_needed(project):
    p = project
    d = p.dispatcher(p.skills(), approve=lambda c, r: True)

    def note(tool, **args):
        return d.execute(ToolCall(tool, args))
    note("memory_write", target="shop-suppliers", action="add", content="Suppliers for the shop: prices and limits.")
    note("memory_write", target="shop-suppliers", action="add", content="The API key page moved to Settings.")
    (Path(p.workspace) / "reports").mkdir()
    (Path(p.workspace) / "plan.md").write_text("secret plan")
    prompt = p.system_prompt(p.skills())
    assert "- shop-suppliers: Suppliers for the shop: prices and limits." in prompt and "moved to Settings" not in prompt
    assert "reports/, plan.md" in prompt and "secret plan" not in prompt
    assert "moved to Settings" in note("memory_read", target="shop-suppliers").content
    missing = note("memory_read", target="shop")
    assert missing.is_error and "shop-suppliers" in missing.content
    for bad in ("../SOUL", "a/b", "Shop", ""):
        assert note("memory_write", target=bad, action="add", content="x").is_error
    assert note("write_file", path="../memory/shop-suppliers.md", content="x").decision == "never"
