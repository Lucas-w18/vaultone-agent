"""Goals exercise the real session, gate, queue and gateway with scripted replies only."""
import io
import time
from pathlib import Path

import pytest
from rich.console import Console

from harness import goals, gpu, repl
from harness.models.types import Response, ToolCall
from harness.sessions import Session
from tests.test_gateway import Scripted, ev, make_gw, project  # noqa: F401


@pytest.fixture
def chat(project, monkeypatch):  # noqa: F811
    replies, sent = [], []
    monkeypatch.setattr(goals.notify, "send", lambda *args: sent.append(args))
    monkeypatch.setattr(gpu, "_watch", lambda *_: None)
    gw, _ = make_gw(project, replies, timeout=.1)
    live = gw.create(None, "agent")
    live.dispatcher.approve = lambda *_: True
    return gw, live, replies, sent


def until(condition):
    deadline = time.monotonic() + 30
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(.01)


def write(text="ready"):
    return Response(tool_calls=[ToolCall("write_file", {"path": "proof.txt", "content": text})])


def test_failed_initial_save_releases_the_goal(tmp_path, monkeypatch):
    s = Session.create(str(tmp_path), "fake", "sys")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(goals, "_atomic_write", fail)
    with pytest.raises(OSError, match="disk full"):
        s.goal.request("finish", "terminal")
    other = Session.resume(str(tmp_path), s.id, "sys").goal
    try:
        assert not s.goal.active and other.claim()
    finally:
        other.release()
        s.goal.release()


def test_failed_save_between_rounds_releases_the_goal(tmp_path, monkeypatch):
    import contextlib
    from types import SimpleNamespace

    s = Session.create(str(tmp_path), "fake", "sys")
    goal = s.goal
    assert goal.request("finish", "terminal")[0]
    monkeypatch.setattr(goal, "round", lambda *args: None)
    monkeypatch.setattr(goal, "check", lambda *args: ("not yet", "unfinished", False))
    card = SimpleNamespace(next_step=lambda client: None)

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(goals, "_atomic_write", fail)
    with pytest.raises(OSError, match="disk full"):
        goal.work(lambda: contextlib.nullcontext((card, None)), SimpleNamespace(dispatcher=None), str(tmp_path), None, None, None)
    assert not goal.active


def test_command_is_fixed_and_rerun_through_gate(chat, monkeypatch):
    gw, live, replies, sent = chat
    answers = iter(["[exit 1] missing", "[exit 0] passed"])
    monkeypatch.setattr(live.dispatcher, "_t_bash", lambda command: next(answers))
    replies.extend([Response(text="CHECK: verify"), Response(text="CHECK: different"), Response(text="DONE: it covers the goal")])
    gw.send(live, "/goal make it pass", wait=True)
    assert [c["args"]["command"] for c in live.dispatcher.log] == ["verify", "verify"]
    assert all(c["decision"] == "ask-approved" for c in live.dispatcher.log)
    assert "missing" in live.session.messages[-3]["content"]
    assert [e["round"] for e in ev(live, "goal")] == [1, 2]
    assert len(ev(live, "done")) == 1 and "verify" in ev(live, "done")[0]["text"]
    until(lambda: sent)
    assert len(sent) == 1 and sent[0][1] == "Goal done"
    gw.send(live, "/goal")
    assert "done, round 2" in ev(live, "info")[-1]["text"]


def test_a_command_that_proves_too_little_does_not_end_the_goal(chat, monkeypatch):
    gw, live, replies, _ = chat
    seen = []
    monkeypatch.setattr(live.dispatcher, "_t_bash", lambda command: "[exit 0]")
    replies.extend([Response(text="CHECK: test -f out.md"), lambda msgs: seen.extend(msgs) or Response(text="NOT YET: the file is empty"),
                    Response(text="wrote it"), Response(text="DONE: all ten names are in it")])
    gw.send(live, "/goal ten names in out.md", wait=True)
    assert "test -f out.md" in seen[-1]["content"] and live.session.goal.p.state == "done" and live.session.goal.p.number == 2


def test_check_never_is_not_bypassed(chat):
    gw, live, replies, _ = chat
    replies.append(Response(text="CHECK: type gateway_token"))
    gw.send(live, "/goal run the check", wait=True)
    assert live.dispatcher.log[-1]["decision"] == "never"
    assert live.session.goal.p.state == "waiting"


def test_fresh_check_gets_only_goal_and_observations(chat):
    gw, live, replies, _ = chat
    seen = []
    replies.extend([write(), Response(text="my secret claim"), lambda msgs: seen.extend(msgs) or Response(text="DONE: proof.txt is ready")])
    gw.send(live, "/goal create proof", wait=True)
    assert len(seen) == 2 and "my secret claim" not in str(seen)
    assert "create proof" in str(seen) and "proof.txt" in str(seen) and "ready" in str(seen)
    assert live.session.goal.p.state == "done"
    assert "proof.txt" in live.session.messages[-1]["content"]


def test_owner_question_waits_across_restart(chat):
    gw, live, replies, sent = chat
    replies.extend([Response(text="maybe"), Response(text="OWNER: Which colour?")])
    gw.send(live, "/goal choose", wait=True)
    until(lambda: sent)
    assert len(ev(live, "done")) == 1 and not live.working
    gw, _ = make_gw(gw.project, [Response(text="ok"), Response(text="OWNER: Which size?")])
    live = gw.get(live.session.id)
    assert not live.working
    gw.send(live, "/goal")
    assert "Which colour?" in ev(live, "info")[-1]["text"]
    gw.send(live, "red", wait=True)
    assert "red" in live.session.messages[-3]["content"]
    assert "Which size?" in live.session.goal.p.report


def test_no_proof_is_not_done_and_stalls(chat):
    gw, live, replies, _ = chat
    replies.extend([Response(text="trust me"), Response(text="DONE: complete")] * 3)
    gw.send(live, "/goal fix it", wait=True)
    p = live.session.goal.p
    assert (p.number, p.state) == (3, "stalled")
    assert "No tool results" in p.report and "evidence" in p.report


def test_only_a_changed_file_is_progress_not_new_words_for_what_is_missing(chat):
    gw, live, replies, _ = chat
    for n in range(7):
        if n == 2:
            replies.append(write())
        replies.extend([Response(text="working"), Response(text="NOT YET: " + ("left" if n < 4 else "right"))])
    gw.send(live, "/goal fix it", wait=True)
    p = live.session.goal.p
    assert (p.number, p.state) == (6, "stalled")
    assert "right" in p.report and "proof.txt" in p.report


@pytest.mark.parametrize("expired", [True, False])
def test_restart_respects_both_limits(chat, expired):
    gw, live, replies, _ = chat
    goal = live.session.goal
    goal.request("finish", "gateway")
    if expired:
        goal.p.deadline = time.time() - 1
    else:
        goal.p.number = 25
    goal.save()
    goal.release()
    gw, holder = make_gw(gw.project, replies)
    live = gw.get(live.session.id)
    until(lambda: not live.working)
    assert not holder
    assert ("Time limit" if expired else "Round limit") in live.session.goal.p.report


def test_recovery_and_single_worker(chat):
    gw, live, replies, _ = chat
    goal = live.session.goal
    goal.request("finish", "gateway")
    goal.p.number, goal.p.missing = 2, "still need blue"
    goal.save()
    other = Session.resume(gw.project.sessions_dir, live.session.id, "")
    assert not other.goal.resume("gateway")
    goal.release()
    replies.extend([Response(text="looking"), Response(text="OWNER: Which blue?")])
    gw, _ = make_gw(gw.project, replies)
    live = gw.get(live.session.id)
    until(lambda: not live.working)
    assert live.session.goal.p.number == 3
    assert "still need blue" in live.session.messages[-3]["content"]


def test_correction_beats_a_passing_check_and_updates_contact(chat):
    gw, live, replies, _ = chat
    seen = []

    def during_check(messages):
        seen.append(gw.describe(live)["goal_round"])
        seen.append(gw.contacts()["contacts"][0]["line"])
        gw.send(live, "make it blue")
        return Response(text="DONE: correct")

    replies.extend([write(), Response(text="ready"), during_check, Response(text="looking"), Response(text="OWNER: Which blue?")])
    gw.send(live, "/goal paint", wait=True)
    assert seen == [1, "Working on your goal, round 1"]
    assert "make it blue" in live.session.messages[-3]["content"]
    assert len(ev(live, "done")) == 1 and live.session.goal.p.number == 2


def test_stop_before_next_tool(chat):
    gw, live, replies, _ = chat
    replies.append(lambda _: gw.send(live, "/goal stop") and write())
    gw.send(live, "/goal paint", wait=True)
    assert not live.dispatcher.log and live.session.goal.p.state == "stopped"
    assert not Path(gw.project.workspace, "proof.txt").exists()


def test_other_chat_gets_the_card_between_steps(chat):
    gw, live, replies, _ = chat
    other = gw.create(None, "chat")
    order = []

    def first(_):
        gw.send(other, "hello")
        until(lambda: ev(other, "info"))
        return write()

    def answer(messages):
        order.append(messages[-1]["role"])
        return Response(text="ok")

    replies.extend([first, answer, answer, Response(text="OWNER: Which one?")])
    gw.send(live, "/goal paint", wait=True)
    assert order == ["user", "tool"]


def test_chat_without_tools_does_not_start(chat):
    gw, _, _, _ = chat
    live = gw.create(None, "chat")
    assert not gw.send(live, "/goal go")["started"]
    assert "/mode agent" in ev(live, "info")[0]["text"]


def test_terminal_uses_same_worker(chat):
    gw, live, replies, _ = chat
    replies.extend([Response(text="working"), Response(text="OWNER: Choose one?")])
    st = repl.State(gw.project, gw.registry, live.session.model, Scripted(live.session.model, replies), gw.skills,
                    live.session, dispatcher=live.dispatcher, screen=repl.TerminalScreen(Console(file=io.StringIO())))
    repl.handle_command(st, "/goal choose")
    until(lambda: not live.session.goal.active)
    assert "Choose one?" in repl.handle_command(st, "/goal")
    repl.handle_command(st, "/goal stop")
    until(lambda: not live.session.goal.active)
    assert "stopped" in repl.handle_command(st, "/goal")


def test_restart_after_work_runs_only_the_pending_check(chat):
    gw, live, replies, _ = chat
    goal = live.session.goal
    goal.request("build", "gateway")
    goal.p.phase, goal.p.number, goal.p.results = "check", 25, "build succeeded"
    goal.save()
    goal.release()
    seen = []
    replies.append(lambda msgs: seen.extend(msgs) or Response(text="DONE: built"))
    gw, _ = make_gw(gw.project, replies)
    live = gw.get(live.session.id)
    until(lambda: not live.working)
    assert "build succeeded" in str(seen) and live.session.goal.p.state == "done"
    assert not ev(live, "thinking")


def test_saved_transcript_has_one_report_and_no_fake_owner_messages(chat):
    gw, live, replies, _ = chat
    replies.extend([Response(text="pretend"), Response(text="NOT YET: missing"), write(),
                    Response(text="finished"), Response(text="DONE: proof file ready")])
    gw.send(live, "/goal build", wait=True)
    gw, _ = make_gw(gw.project, replies)
    again = gw.get(live.session.id)
    messages = gw.transcript(again)
    assert [m["text"] for m in messages if m["role"] == "user"] == ["/goal build"]
    assert [m["text"] for m in messages if m["role"] == "assistant"] == [again.session.goal.p.report]
    assert "missing" in str(again.session.messages)


def test_owner_limits_are_saved_at_start(chat, monkeypatch):
    gw, live, replies, _ = chat
    monkeypatch.setenv("VAULTONE_GOAL_TURNS", "1")
    monkeypatch.setenv("VAULTONE_GOAL_HOURS", "2")
    replies.extend([Response(text="started"), Response(text="NOT YET: incomplete")])
    gw.send(live, "/goal finish", wait=True)
    p = live.session.goal.p
    assert 7100 < p.deadline - time.time() <= 7200
    assert "Round limit" in p.report and "incomplete" in p.report and p.number == 1


def test_telegram_keeps_the_waiting_goal(chat, monkeypatch):
    from harness.gateway.telegram import TelegramBridge
    gw, _, replies, sent = chat
    said = []
    monkeypatch.setattr(TelegramBridge, "say", lambda _, text: said.append(text))
    replies.extend([Response(text="look"), Response(text="OWNER: Which file?")])
    bridge = TelegramBridge(gw, "", "42", client=object())
    bridge.handle("/goal choose")
    until(lambda: sent)
    again = TelegramBridge(gw, "", "42", client=object())
    again.handle("/goal")
    assert again.live is bridge.live and "Which file?" in said[-1]
    assert len(sent) == 1


def test_a_capped_turn_is_checked_and_continues(chat, monkeypatch):
    gw, live, replies, _ = chat
    run = live.session.run_turn

    def short(*args, **kwargs):
        kwargs["step_cap"] = 1
        return run(*args, **kwargs)

    monkeypatch.setattr(live.session, "run_turn", short)
    replies.extend([write(), Response(text="out of steps"), Response(text="NOT YET: change it"),
                    write("blue"), Response(text="out of steps"), Response(text="DONE: blue")])
    gw.send(live, "/goal blue", wait=True)
    assert live.session.goal.p.state == "done" and live.session.goal.p.number == 2


def test_stop_while_queued_does_not_need_the_card(chat):
    gw, live, replies, _ = chat
    with gpu.model_turn(gw.project.home, owner=True):
        gw.send(live, "/goal wait")
        until(lambda: any(Path(gw.project.home, "model.lock.line").glob("*-agent")))
        gw.send(live, "/goal stop")
        until(lambda: not live.working)
        assert live.session.goal.p.state == "stopped" and not replies
        assert not ev(live, "thinking")


def test_stop_resolves_an_open_check_approval(chat):
    gw, _, replies, _ = chat
    live = gw.create(None, "agent")
    gw.approval_timeout = 30
    live.seen = time.monotonic()
    replies.append(Response(text="CHECK: verify"))
    gw.send(live, "/goal build")
    until(lambda: ev(live, "ask"))
    gw.send(live, "/goal stop")
    until(lambda: not live.working)
    assert not gw._pending and not ev(live, "ask_resolved")[0]["approved"]
    assert live.session.goal.p.state == "stopped"


def test_command_uses_the_current_dispatcher(chat, monkeypatch):
    gw, live, replies, _ = chat
    before = live.dispatcher

    def switch(_):
        gw.set_bypass(live, False)
        live.dispatcher.approve = lambda *_: False
        return Response(text="CHECK: verify")

    monkeypatch.setattr(before, "_t_bash", lambda command: "[exit 0]")
    replies.append(switch)
    gw.send(live, "/goal build", wait=True)
    assert not before.log and live.dispatcher.log[-1]["decision"] == "ask-denied"
    assert live.session.goal.p.state == "waiting"


def test_failed_load_preserves_the_answer_without_spinning(chat):
    gw, live, replies, _ = chat
    replies.extend([Response(text="working"), Response(text="OWNER: Which colour?")])
    gw.send(live, "/goal paint", wait=True)
    attempts = []

    def fail(_):
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError("model offline")
        return Scripted(live.session.model, [Response(text="retry"), Response(text="OWNER: Again?")])

    gw._client, gw._client_factory = None, fail
    gw.send(live, "green", wait=True)
    assert len(attempts) == 1 and live.session.goal.p.pending == "green"
    assert "model offline" in live.session.goal.p.report


def test_a_message_that_fails_does_not_swallow_the_next(monkeypatch):
    import threading

    from harness.gateway.telegram import TelegramBridge
    bridge, said = TelegramBridge.__new__(TelegramBridge), []
    bridge.stop, bridge.say = threading.Event(), said.append

    def update(u):
        if u == 1:
            raise ValueError("no model typo")
        said.append("read")
        bridge.stop.set()
    bridge.updates, bridge.on_update = lambda: [1, 2], update
    monkeypatch.setattr(bridge.stop, "wait", lambda _s: bridge.stop.set())          # the pause after a failure ends the test instead of hanging it
    bridge.run()
    assert said == ["no model typo", "read"]


def test_a_goal_whose_last_save_fails_ends_with_an_error_and_not_as_working_forever(chat, monkeypatch):
    gw, live, replies, _ = chat
    replies.extend([write(), Response(text="done"), Response(text="DONE: proof.txt is ready")])
    monkeypatch.setattr(live.session.goal, "end", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    gw.send(live, "/goal create proof", wait=True)
    assert not live.working and "disk full" in ev(live, "error")[-1]["error"]


def test_a_verdict_in_bold_counts(chat):
    gw, live, replies, _ = chat
    replies.extend([write(), Response(text="done"), Response(text="**DONE:** proof.txt is ready")])
    gw.send(live, "/goal create proof", wait=True)
    assert live.session.goal.p.state == "done" and "\nproof.txt is ready" in live.session.goal.p.report
