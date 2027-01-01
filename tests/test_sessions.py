import json
import os
import shutil
from pathlib import Path

import pytest

from harness.app import Project
from harness.loop import RunResult
from harness.models.types import Response, ToolCall
from harness.sessions import Session, _row, compact, estimate_tokens
from tests.test_loop import FakeClient

REPO = Path(__file__).resolve().parents[1]


def test_stop_when_showing_a_result_keeps_it_on_resume(project):
    s = Session.create(project.sessions_dir, "fake", "sys")
    shown, on_disk = [], []

    def stop(kind, data):
        if kind == "tool":
            shown.append(data["content"])
            on_disk.extend(m["content"] for m in Session.resume(project.sessions_dir, s.id, "sys").messages if m["role"] == "tool")
            raise KeyboardInterrupt

    client = FakeClient([Response(tool_calls=[ToolCall("list_dir", {})])])
    with pytest.raises(KeyboardInterrupt):
        s.run_turn(client, project.dispatcher(project.skills(), approve=lambda *_: True), "list", on_event=stop)
    result, = [m for m in Session.resume(project.sessions_dir, s.id, "sys").messages if m["role"] == "tool"]
    assert shown == [result["content"]] == on_disk


def test_tool_wrap_up_survives_immediate_save(project):
    s = Session.create(project.sessions_dir, "fake", "sys")
    d = project.dispatcher(project.skills(), approve=lambda *_: True)
    client = FakeClient([Response(tool_calls=[ToolCall("list_dir", {})]), Response(text="done")])
    s.run_turn(client, d, "list", step_cap=4)
    assert Session.resume(project.sessions_dir, s.id, "sys").messages == s.messages


def test_retrying_a_partial_batch_does_not_double_a_result(project, monkeypatch):
    s = Session.create(project.sessions_dir, "fake", "sys")
    dispatcher = project.dispatcher(project.skills(), approve=lambda *_: True)
    client = FakeClient([Response(tool_calls=[ToolCall("list_dir", {}, ident) for ident in ("a", "b")])])
    write = s._write

    def fail_once(record):
        if record.get("message", {}).get("tool_call_id") == "b":
            monkeypatch.setattr(s, "_write", write)
            raise OSError("busy")
        write(record)

    monkeypatch.setattr(s, "_write", fail_once)
    with pytest.raises(OSError, match="busy"):
        s.run_turn(client, dispatcher, "list")
    assert _well_formed(Session.resume(project.sessions_dir, s.id, "sys").messages)


def test_partial_summary_is_not_presented_as_complete():
    msgs = [{"role": "system", "content": "sys"}] + [{"role": "user", "content": str(i)} for i in range(5)]
    shorter, why = compact(FakeClient([Response(text="half", cut=True)]), msgs, keep_tail=1)
    assert "failed" in why and "half" not in shorter[1]["content"]


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "home"))
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    return Project.at(str(tmp_path), models_path=str(REPO / "models.yaml"))


def test_simultaneous_session_id_collision_keeps_chats_separate(tmp_path, monkeypatch):
    from harness import sessions
    stamp = sessions.datetime.now()
    monkeypatch.setattr(sessions, "datetime", type("Clock", (), {"now": lambda *a: stamp}))
    suffixes = iter(["abcd", "abcd", "1234"])
    monkeypatch.setattr(sessions.secrets, "token_hex", lambda _: next(suffixes))
    first = Session.create(str(tmp_path), "one", "sys")
    second = Session.create(str(tmp_path), "two", "sys")
    assert first.id != second.id
    assert Session.resume(str(tmp_path), first.id, "sys").model == "one"


def test_session_deleted_between_listing_and_open_is_skipped(tmp_path, monkeypatch):
    from harness import sessions
    keep = Session.create(str(tmp_path), "one", "sys")
    gone = Session.create(str(tmp_path), "two", "sys")

    def row(path, *args):
        if path == gone.path:
            os.unlink(path)
        return _row(path, *args)

    monkeypatch.setattr(sessions, "_row", row)
    assert [r["id"] for r in Session.list(str(tmp_path))] == [keep.id]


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


def test_gateway_reads_only_recent_sessions_and_preserves_tied_order(project, monkeypatch):
    import builtins

    from harness.gateway.core import Gateway
    gw = Gateway(project)
    folder = Path(project.sessions_dir)
    folder.mkdir(exist_ok=True)
    for i in range(201):
        path = folder / f"{i:03}.jsonl"
        path.write_text('{"type":"meta","model":"local"}\n')
        os.utime(path, (100, 101 if i == 0 else 100))
    all_rows = Session.list(str(folder))
    assert len(all_rows) == 201
    reads, original = [], builtins.open

    def record(path, *args, **kwargs):
        if str(path).endswith(".jsonl"):
            reads.append(path)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(builtins, "open", record)
    _row.cache_clear()
    assert gw.sessions() == [dict(r, live=False) for r in sorted(all_rows, key=lambda r: -r["updated"])[:200]]
    assert len(reads) == 200
    with original(folder / "007.jsonl", "a") as f:
        f.write('{"type":"message","message":{"role":"user","content":"new"}}\n')
    os.utime(folder / "007.jsonl", (100, 101))
    assert next(r for r in gw.sessions() if r["id"] == "007")["last"] == "new" and len(reads) == 201        # only the one that changed is read again


def test_resume_survives_torn_last_line(project):
    s = Session.create(project.sessions_dir, "fake", "SYS")
    s._write({"type": "message", "message": {"role": "user", "content": "hi"}})
    with open(s.path, "a", encoding="utf-8") as f:
        f.write('{"type": "message", "mess')
    again = Session.resume(project.sessions_dir, s.id, "SYS")
    assert again.messages[1]["content"] == "hi"
    again._write({"type": "message", "message": {"role": "user", "content": "next"}})
    assert "next" in json.dumps(Session.resume(project.sessions_dir, s.id, "SYS").messages)


def test_continue_uses_the_last_active_chat_in_that_folder(tmp_path):
    chats = [Session.create(tmp_path, "fake", "sys", workspace="work") for _ in range(2)]
    first, last = sorted(chats, key=lambda s: s.id, reverse=True)
    os.utime(first.path, (100, 100))
    os.utime(last.path, (200, 200))
    Session.create(tmp_path, "fake", "sys", workspace="elsewhere")
    assert Session.latest(tmp_path, "work") == last.id


def test_waiting_message_in_list_and_search(project):
    from harness.recall import search
    s = Session.create(project.sessions_dir, "fake", "SYS", mode="chat")
    s.waits("marigold")
    assert search(project.home, "marigold").count(s.id) == 1
    row, = Session.list(project.sessions_dir)
    assert (row["first"], row["last"], row["messages"]) == ("marigold", "marigold", 1)
    s.run_turn(FakeClient([Response(text="ok")]), None, "marigold")
    assert Session.list(project.sessions_dir)[0]["messages"] == 2
    assert search(project.home, "marigold").count(s.id) == 1


@pytest.mark.parametrize("phone", [True, False])
def test_continue_after_restart_keeps_both_identical_requests(tmp_path, phone):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat", workspace="work")
    s.waits("again")
    s = Session.resume(tmp_path, Session.latest(tmp_path, "work"), "SYS")
    if phone:
        s.waits("again")
    s.run_turn(FakeClient([Response(text="ok")]), None, "again")
    history = []
    again = Session.resume(tmp_path, s.id, "SYS", history=history)
    assert again.messages == s.messages and history == s.messages[1:]


def test_recovered_message_already_in_compaction_snapshot(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    s.waits("still here")
    again = Session.resume(tmp_path, s.id, "SYS")
    again.maybe_compact(FakeClient([]), force=True)
    assert Session.resume(tmp_path, s.id, "SYS").messages == again.messages


def test_rewind_repeated_wait_does_not_restore_an_older_checkpoint(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    s.run_turn(FakeClient([Response(text="ok")]), None, "again", files="before first")
    s.waits("again")
    again = Session.resume(tmp_path, s.id, "SYS")
    assert again.moment("again")[1] == ""
    again.rewind("again")
    assert Session.resume(tmp_path, s.id, "SYS").moment("again")[1] == "before first"


def test_retry_after_model_error_keeps_roles_alternating(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    client = FakeClient([Response(error="offline"), Response(text="ok")])
    s.run_turn(client, None, "first")
    s.run_turn(client, None, "retry")
    assert [m["role"] for m in client.seen[-1]] == ["system", "user", "assistant", "user"]
    assert Session.resume(tmp_path, s.id, "SYS").messages == s.messages


def test_rewind_first_message_updates_the_chat_list(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    s.run_turn(FakeClient([Response(text="old")]), None, "discard")
    s.rewind("discard")
    s.run_turn(FakeClient([Response(text="new")]), None, "replacement")
    row, = Session.list(tmp_path)
    assert (row["first"], row["last"], row["messages"]) == ("replacement", "new", 2)


def test_one_bad_record_does_not_hide_all_sessions(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    with open(s.path, "ab") as f:
        f.write(b'null\n{"type":"message","message":null}\n')
    s.run_turn(FakeClient([Response(text="answer")]), None, "hello")
    assert Session.list(tmp_path)[0]["last"] == "answer"
    assert Session.resume(tmp_path, s.id, "SYS").messages == s.messages


def test_torn_utf8_keeps_chats_readable(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat", workspace="ws")
    other = Session.create(tmp_path, "fake", "SYS")
    with open(s.path, "ab") as f:
        f.write(b'{"type":"message","message":"\xe2\x82')
    assert {row["id"] for row in Session.list(tmp_path)} == {s.id, other.id}
    assert Session.latest(tmp_path, "ws") == s.id
    again = Session.resume(tmp_path, s.id, "SYS")
    again.run_turn(FakeClient([Response(text="ok")]), None, "next")
    assert Session.resume(tmp_path, s.id, "SYS").messages[-1]["content"] == "ok"


def test_repaired_call_survives_second_resume(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    call = ToolCall("list_dir", {}, "c1")
    s._write({"type": "message", "message": Response(tool_calls=[call]).assistant_message()})
    again = Session.resume(tmp_path, s.id, "SYS")
    again.run_turn(FakeClient([Response(text="ok")]), None, "continue")
    msgs = Session.resume(tmp_path, s.id, "SYS").messages
    assert [m["role"] for m in msgs[2:]] == ["tool", "assistant", "user", "assistant"]
    assert msgs[2]["tool_call_id"] == "c1" and msgs[2]["is_error"]


def test_compaction_keeps_rewind_point(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    client = FakeClient([Response(text="ok")] * 7)
    for i in range(6):
        s.run_turn(client, None, f"question {i}", files=f"point{i}")
    s.maybe_compact(client, force=True)
    again = Session.resume(tmp_path, s.id, "SYS")
    assert again.moment("question 2") == (1, "point2")
    assert "Summary" in again.messages[1]["content"]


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


def test_an_agent_is_asked_for_the_summary_inside_its_own_chat(project):
    s = Session.create(project.sessions_dir, "fake", "SYS")
    late = "x" * 5000 + " the port is 4711"                        # the cut copy ends after 2000 characters
    s.messages += [{"role": "user", "content": "y" * 4000}, {"role": "assistant", "content": "", "tool_calls": [{"id": "c", "name": "read_file", "arguments": {}}]},
                   {"role": "tool", "tool_call_id": "c", "name": "read_file", "content": late}, {"role": "assistant", "content": "ok"}] * 6
    before, d = list(s.messages), project.dispatcher(project.skills())
    used = estimate_tokens(before) + 20_000
    for size, script, asked in ((int(used * 1.2), [Response(text="SUMMARY")], 1),
                                (int(used * 1.2), [Response(tool_calls=[ToolCall("list_dir", {})]), Response(text="SUMMARY")], 2),        # it went on working instead
                                (int(used * 1.05), [Response(text="SUMMARY")], 0)):                                                       # no room left for it
        s.messages, fc = list(before), FakeClient(script)
        fc.cfg.context_length = size
        assert s.maybe_compact(fc, 20_000, specs=d.specs()).startswith("summarized") and "SUMMARY" in s.messages[1]["content"]
        assert len(fc.seen) == max(asked, 1) and (fc.seen[0][:-1] == before) is bool(asked)      # the same start, so nothing is read twice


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


def test_session_compacts_by_the_servers_count_not_only_its_guess(project):
    # 4 chars a token guessed a code-heavy chat 25% small: 75% "full" was 100%, and the next message failed with a 400
    s = Session.create(project.sessions_dir, "fake", "SYS")
    s.messages += [{"role": "user", "content": "y" * 24_000}, {"role": "assistant", "content": "ok"}] * 10
    fc = FakeClient([Response(text="a", usage={"input_tokens": 95_000}), Response(text="SUMMARY"), Response(text="b")])
    fc.cfg.context_length = 100_000
    d = project.dispatcher(project.skills())
    s.run_turn(fc, d, "one")
    assert s.compactions == 0 and s.scale > 1.3
    s.run_turn(fc, d, "two")
    assert s.compactions == 1 and "SUMMARY" in json.dumps(s.messages)


def test_a_summary_made_in_the_middle_of_a_turn_is_kept(project):
    s = Session.create(project.sessions_dir, "fake", "SYS")
    s.messages += [{"role": "user", "content": "y" * 4000}, {"role": "assistant", "content": "ok"}] * 6
    too_long = "m: HTTP 400: request (70000 tokens) exceeds the available context size (65536 tokens)"
    fc = FakeClient([Response(error=too_long), Response(text="SUMMARY"), Response(text="answer")])
    fc.cfg.context_length = 65536                 # roomy by our guess: only the server finds it too long
    d = project.dispatcher(project.skills())
    s.run_turn(fc, d, "next question")
    r = Session.resume(project.sessions_dir, s.id, "SYS")
    assert s.compactions == 1 and r.messages == s.messages and "SUMMARY" in json.dumps(r.messages)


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


def test_notes_name_their_neighbours_and_a_dead_link_is_found(tmp_path):
    from harness import notes
    home = str(tmp_path)
    notes.write(home, "film", "add", "How a film is made.\nCheck it with [[review]].", None)
    notes.write(home, "review", "add", "What a review looks for.", None)
    assert "- review: What a review looks for." in notes.read(home, "film") and "- film: How a film is made." in notes.read(home, "review")
    assert notes.faults(home) == []
    notes.write(home, "film", "add", "Also [[lost]].", None)
    notes.write(home, "alone", "add", "Nobody comes here.", None)
    assert "lost" not in notes.read(home, "film").split("Next to this note:")[1]
    assert notes.faults(home) == ["film links to lost, which does not exist", "nothing links to alone and it links to nothing"]


def test_two_handoff_rotations_in_the_same_second(project, monkeypatch):
    from harness import sessions
    monkeypatch.setattr(sessions, "HANDOFF_MAX", 1)
    monkeypatch.setattr(sessions, "now", lambda: "2026-01-01T12:00:00")
    s = Session.create(project.sessions_dir, "fake", "sys")
    for task in ("first", "second", "third"):
        s.append_handoff(project.handoff_path, task, RunResult("done", "ok", [], 1), [])
    archived = (Path(project.handoff_path).parent / "history").glob("HANDOFF-*.md")
    assert len(list(archived)) == 2


def test_a_long_handoff_is_filed_whole_and_a_new_one_begins(project, monkeypatch):
    from harness import sessions
    p, home = project.handoff_path, os.path.dirname(project.handoff_path)
    os.makedirs(home, exist_ok=True)
    Path(p).write_text("old " * 50, encoding="utf-8")
    monkeypatch.setattr(sessions, "HANDOFF_MAX", 100)
    s = Session.create(project.sessions_dir, "m", "SYS")
    s.turns = 1
    s.append_handoff(p, "hello", RunResult(text="hi", messages=[], stop_reason="done", steps=1), [])
    filed = os.listdir(os.path.join(home, "history"))
    assert len(filed) == 1 and Path(home, "history", filed[0]).read_text(encoding="utf-8") == "old " * 50
    assert "hello" in Path(p).read_text(encoding="utf-8") and "old" not in Path(p).read_text(encoding="utf-8")


def test_rewound_is_rewound_after_a_restart_too(project):
    from harness.sessions import _row
    s = Session.create(project.sessions_dir, "fake", "SYS")
    for text, sha in [("one", "aaa"), ("again", "bbb"), ("again", "ccc")]:
        s.points.append((text, sha))
        s._write({"type": "files", "sha": sha})
        for m in ({"role": "user", "content": text}, {"role": "user", "content": "[harness] go on"}, {"role": "assistant", "content": f"answer to {sha}"}):
            s.messages.append(m)
            s._write({"type": "message", "message": m})
    s = Session.resume(project.sessions_dir, s.id, "SYS")
    assert s.points == [("one", "aaa"), ("again", "bbb"), ("again", "ccc")]           # the harness's own words are not the person's
    assert s.moment("again", 1)[1] == "ccc" and s.moment("again", 2) == (4, "bbb")
    s.rewind("again", 2)
    s = Session.resume(project.sessions_dir, s.id, "SYS")
    assert [m["content"] for m in s.messages] == ["SYS", "one", "[harness] go on", "answer to aaa"] and s.points == [("one", "aaa")] and not s.compactions
    st = os.stat(s.path)
    assert "ccc" not in _row(s.path, st.st_mtime_ns, st.st_size)["last"] and "answer to ccc" in Path(s.path).read_text(encoding="utf-8")
    with pytest.raises(LookupError):
        s.moment("again")


def test_note_index_skips_unaddressable_files(tmp_path):
    from harness import notes
    notes.write(str(tmp_path), "trip", "add", "June itinerary", None)
    (tmp_path / "memory" / "Trip Plans.md").touch()
    (tmp_path / "memory" / "folder.md").mkdir()
    assert notes.topics(str(tmp_path)) == ["trip"]
    assert "trip: June itinerary" in notes.index(str(tmp_path))


def test_an_answer_counts_although_the_handoff_log_cannot_be_written(project, monkeypatch):
    s = Session.create(project.sessions_dir, "fake", "SYS", "chat")
    monkeypatch.setattr(s, "append_handoff", lambda *a: (_ for _ in ()).throw(PermissionError("in use")))
    assert s.run_turn(FakeClient([Response(text="posted")]), None, "post it", handoff_path=project.handoff_path).text == "posted"


def test_bad_snapshot_does_not_hide_a_chat_or_destroy_its_history(tmp_path):
    s = Session.create(tmp_path, "fake", "SYS", mode="chat")
    s.run_turn(FakeClient([Response(text="answer")]), None, "hello")
    s._write({"type": "snapshot", "messages": None, "points": []})
    assert Session.list(tmp_path)[0]["last"] == "answer"
    assert Session.resume(tmp_path, s.id, "SYS").messages == s.messages
