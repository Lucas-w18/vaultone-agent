"""Two sealed agents on one board, and the share of the graphics card they have together."""
import json
import os
import time
from pathlib import Path

import pytest

from harness import gpu, room
from harness.agents import load_agents, parse
from harness.app import Project
from harness.gateway import agent_editor
from harness.models.types import Response, ToolCall
from harness.scheduler import Job, Scheduler, load_prompt_jobs
from tests.test_agents import home  # noqa: F401
from tests.test_scheduler import FakeClient

SEALED = "---\nisolated: true\npermissions: auto\nroom: den\ngpu_hours: 1\nevery: 4h\ntask: Free time.\n---\nYou are {0}."


class Seeing(FakeClient):
    def __init__(self):
        super().__init__([])
        self.seen = []

    def complete(self, messages, tools=None):
        self.seen.append([dict(m) for m in messages])
        return self.script.pop(0)


@pytest.fixture
def den(home, monkeypatch):  # noqa: F811
    monkeypatch.delenv("VAULTONE_CARD", raising=False)
    for name in ("one", "two"):
        (home / "agents" / f"{name}.md").write_text(SEALED.format(name), encoding="utf-8")
    (home / "agents" / "other.md").write_text("---\npermissions: auto\n---\nHelps.", encoding="utf-8")
    model = Seeing()
    monkeypatch.setattr(Project, "client", lambda self, name=None: model)
    return Project.at(str(home)), model


def run(project, name):
    return next(j for j in load_prompt_jobs(project) if j.name == name).fn()


def used(home, *turns):
    """(who, kind, minutes, hours ago)"""
    with open(f"{home}/gpu-log.jsonl", "a", encoding="utf-8") as f:
        for who, kind, minutes, ago in turns:
            f.write(json.dumps({"at": time.time() - ago * 3600, "who": who, "kind": kind, "seconds": minutes * 60, "waited": 0, "doing": ""}) + "\n")


def test_what_one_writes_the_other_reads_at_its_next_run_and_nobody_else(den):
    project, model = den
    model.script += [Response(text="", tool_calls=[ToolCall("room_post", {"text": "I read about fog today."})]), Response(text="done")]
    run(project, "@one")
    model.script += [Response(text="done")]
    run(project, "@two")
    asked = [m for m in model.seen[-1] if m["role"] == "user"][-1]["content"]
    assert "the group chat you share with @one. This is a quick check-in" in asked and "Free time." not in asked and "@one, " in asked and "    I read about fog today." in asked
    model.script += [Response(text="done")]
    run(project, "@one")
    assert "New since your last note: 0." in [m for m in model.seen[-1] if m["role"] == "user"][-1]["content"]          # its own note is no news

    agents = project.agents()[0]
    two, other = project.for_agent(agents["two"]), agents["other"]
    d = two.dispatcher(two.skills(), agent=agents["two"])
    assert "fog" in d.execute(ToolCall(id="2", name="room_read", arguments={})).content
    assert {"web_search", "web_fetch"} <= {s["name"] for s in d.specs()} and not {"bash", "send"} & {s["name"] for s in d.specs()}
    board = room.Room(project.home, "den").path
    assert project.gate().check("read_file", {"path": board}) == "never"
    assert not set(room.TOOLS) & {s["name"] for s in project.dispatcher(project.skills(), agent=other).specs()}
    assert project.for_agent(agents["one"]).home != two.home                              # the board is all they share


def planned(r, **calls):
    Path(r.calls).parent.mkdir(parents=True, exist_ok=True)
    Path(r.calls).write_text(json.dumps({r.name: {k: time.time() + v for k, v in calls.items()}}))


def test_group_message_reaches_an_agent_without_a_schedule(den, tmp_path):
    project, model = den
    form = dict(agent_editor.view(project.agents()[0]["two"]), original="two", every="", task="")
    agent_editor.save(project, project.registry(), form)
    group = room.Room(project.home, "den")
    group.say("Anyone there?")
    model.script.append(Response(tool_calls=[ToolCall("room_post", {"text": "Here!"})]))
    model.script.append(Response(text="done"))
    s = Scheduler([j for j in load_prompt_jobs(project) if j.name == "@two"], str(tmp_path / "s.json"))
    s.tick()
    assert group.notes()[-1]["from"] == "two"
    assert not s.tick()


def test_a_failed_reply_waits_even_when_its_session_is_due(den, tmp_path, monkeypatch):
    project, _ = den
    r = room.Room(project.home, "den", "one")
    planned(r, began=-5 * 3600)
    room.Room(project.home, "den").say("Anyone there?")
    job = next(j for j in load_prompt_jobs(project) if j.name == "@one")
    s = Scheduler([job], str(tmp_path / "s.json"))
    monkeypatch.setattr(Project, "client", lambda self, name=None: 1 / 0)
    assert not s.tick()[0]["ok"]
    assert s.next_run(job) > time.time()
    room.Room(project.home, "den").say("Try again")
    assert s.next_run(job) == 0


def test_a_first_shift_waits_for_off_time(den, tmp_path):
    project, _ = den
    job = next(j for j in load_prompt_jobs(project) if j.name == "@one")
    s = Scheduler([job], str(tmp_path / "s.json"))
    used(project.home, ("Studio", "soon", 1, 1 / 60))
    assert s.next_run(job) > time.time()


def test_regular_notes_cannot_keep_a_new_member_from_its_first_session(den, tmp_path, monkeypatch):
    project, model = den
    job = next(j for j in load_prompt_jobs(project) if j.name == "@two")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    s = Scheduler([job], str(tmp_path / "s.json"), clock=time.time)
    for _ in range(2):
        room.Room(project.home, "den", "one").post("Hello")
        model.script.append(Response(text="done"))
        assert s.tick()[0]["ok"]
        now += 2 * 3600
    assert s.next_run(job) <= now


def test_a_clock_correction_cannot_give_a_room_negative_usage(tmp_path, monkeypatch):
    home = str(tmp_path)
    now = time.time()
    with gpu.model_turn(home, who="@two"):
        monkeypatch.setattr(time, "time", lambda: now - 3600)
        elapsed = gpu.turn_seconds()
    assert elapsed >= 0
    assert gpu.allowance(home, ["@two"], 1)[0] <= 3600


def test_a_cut_off_log_line_does_not_stop_all_schedules(den, tmp_path):
    project, _ = den
    used(project.home, ("@two", "agent", 60, 3))
    with open(f"{project.home}/gpu-log.jsonl", "ab") as log:
        log.write(b'{"doing":"\xc3')
    job = next(j for j in load_prompt_jobs(project) if j.name == "@one")
    assert Scheduler([job], str(tmp_path / "s.json")).next_run(job) > time.time()


def test_a_busy_log_between_ticks_does_not_end_the_scheduler(den, tmp_path, monkeypatch):
    project, _ = den
    job = next(j for j in load_prompt_jobs(project) if j.name == "@one")
    checks = []

    def rows(home):
        checks.append(home)
        if len(checks) == 2:
            raise PermissionError("log being rotated")
        return []
    monkeypatch.setattr(gpu, "_rows", rows)
    s = Scheduler([job], str(tmp_path / "s.json"), sleep=lambda seconds: None)
    s.from_now(job.name)
    monkeypatch.setattr(gpu, "idle", lambda *a: True)
    s.run_forever(stop=lambda: len(checks) >= 3)
    assert len(checks) >= 3


def test_a_restart_while_loading_the_model_keeps_the_question(den, tmp_path, monkeypatch):
    project, model = den
    room.Room(project.home, "den").say("Anyone there?")
    state = str(tmp_path / "s.json")

    def restarted():
        return Scheduler([j for j in load_prompt_jobs(project) if j.name == "@one"], state)
    with monkeypatch.context() as m:
        def stop():
            raise KeyboardInterrupt
        m.setattr(model, "activate", stop)
        with pytest.raises(KeyboardInterrupt):
            restarted().tick()
    model.script.append(Response(text="done"))
    assert restarted().tick()
    assert "Anyone there?" in model.seen[-1][-1]["content"]


def test_restarting_in_a_reply_neither_charges_the_room_nor_calls_everyone_again(den, monkeypatch):
    project, model = den
    room.Room(project.home, "den").say("Anyone there?")
    model.script.append(Response(text="done"))
    run(project, "@two")
    with monkeypatch.context() as m:
        def stop(*args):
            raise KeyboardInterrupt
        m.setattr(model, "complete", stop)
        with pytest.raises(KeyboardInterrupt):
            run(project, "@one")
    model.script += [Response(tool_calls=[ToolCall("room_post", {"text": "Yes"})]), Response(text="done")]
    run(project, "@one")
    assert "cut off" in model.seen[-2][-1]["content"]
    assert not room.Room(project.home, "den", "two").due()
    assert gpu._rows(project.home)[-1]["kind"] == "owner"


def test_a_note_is_a_quick_check_in_and_they_plan_when_to_talk(den, tmp_path):
    project, model = den
    jobs = load_prompt_jobs(project)
    s, job = Scheduler(jobs, str(tmp_path / "s.json")), {j.name: j for j in jobs}
    for name in job:
        s.state[name] = {"last": time.time() - 60, "ok": True}
    one, two = (room.Room(project.home, "den", n) for n in ("one", "two"))

    def turn(name, *calls):
        model.script += [*(Response(text="", tool_calls=[ToolCall(*c)]) for c in calls), Response(text="done")]
        job[name].fn()
        os.remove(f"{project.home}/gpu-log.jsonl")
        return [m for m in model.seen[-1] if m["role"] == "user"][-1]["content"]
    planned(two, began=-3600)
    assert "Free time." in turn("@one", ("room_post", {"text": "Hi, I am one. What are you into?"}))
    assert s.next_run(job["@two"]) == 0 and s.next_run(job["@one"]) > time.time()              # the card is free: a check-in now
    seen = turn("@two", ("room_post", {"text": "Maps. Talk at night?"}))
    assert "quick check-in" in seen and "Your next session is at " in seen
    assert 2.9 < (two._calls()["two"]["plan"] - time.time()) / 3600 < 3.1                     # its own session comes when it would have
    assert not one.due() and not two.due()                                                    # an answer in a check-in calls nobody: no ping-pong
    planned(one, plan=-1)
    seen = turn("@one", ("room_next", {"who": "two", "minutes": 30}))
    assert "You, " in seen and "    Hi, I am one. What are you into?" in seen and "    Maps. Talk at night?" in seen and "New since your last note: 1." in seen
    assert 29 * 60 < two._calls()["two"]["plan"] - time.time() < 31 * 60
    planned(two, plan=-1, note=-1)
    assert "Free time." in turn("@two") and not two.due()                                     # a session is due anyway: that one, not both


def test_a_call_is_not_lost_when_the_run_fails(den, monkeypatch):
    project, model = den
    room.Room(project.home, "den").say("Hello?")
    monkeypatch.setattr(Project, "client", lambda self, name=None: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run(project, "@one")
    r = room.Room(project.home, "den", "one")
    assert r.called() and not r.due()                                                         # again in five minutes, not at once for ever


def test_a_run_cannot_fill_the_board(tmp_path):
    r = room.Room(str(tmp_path), "den", "one")
    for i in range(room.MAX_POSTS):
        r.post(f"note {i}")
    for bad in ("once more", " ", "x" * (room.MAX_TEXT + 1)):
        with pytest.raises(ValueError):
            r.post(bad)
    with open(r.path, "a", encoding="utf-8") as f:
        f.write('{"from": "on')                                                            # the power went
    assert len(r.notes()) == room.MAX_POSTS


def test_the_two_share_the_card_and_your_chats_with_them_do_not_count(tmp_path, monkeypatch):
    monkeypatch.delenv("VAULTONE_CARD", raising=False)
    home, both = str(tmp_path), ["@one", "@two"]
    used(home, ("@one", "agent", 20, 5), ("@two", "agent", 20, 3), ("@one", "owner", 300, 2), ("@poster", "agent", 300, 2), ("@one", "agent", 50, 30))
    left, again, by = gpu.allowance(home, both, 1)
    assert round(left / 60) == 20 and again == 0 and by == {"@one": 1200, "@two": 1200}
    used(home, ("@two", "agent", 15, 1))
    left, again, by = gpu.allowance(home, both, 1)
    assert round(left / 60) == 5 and abs(again - (time.time() + 19 * 3600 + 20 * 60)) < 60       # when the run of five hours ago is a day old
    assert gpu.allowance(home, ["@two"], 1)[1] == 0


def test_they_see_what_is_left_and_decide_who_is_next(den, tmp_path):
    project, model = den
    used(project.home, ("@one", "agent", 20, 5))
    model.script += [Response(text="", tool_calls=[ToolCall("room_next", {"who": "@two", "minutes": 1})]), Response(text="done")]
    run(project, "@one")
    asked = [m for m in model.seen[-1] if m["role"] == "user"][-1]["content"]
    assert "yours together for up to 1 hours in 24, and 40 minutes of that are left. Used: @one 20 min, @two 0 min." in asked
    s = Scheduler(load_prompt_jobs(project), str(tmp_path / "s.json"))
    two = next(j for j in s.jobs if j.name == "@two")
    s.state["@two"] = {"last": time.time() - 60, "ok": True}
    assert s.next_run(two) > time.time() + 3 * 3600                                       # not yet
    r = room.Room(project.home, "den", "two")
    planned(r, plan=-1)
    assert s.next_run(two) == 0
    used(project.home, ("@two", "agent", 40, 1))
    assert s.next_run(two) > time.time() + 3600                                            # what they decide never makes the day longer
    with pytest.raises(ValueError):
        r.next("@other", 5)


def test_with_its_share_used_up_an_agent_waits_and_you_can_still_start_it(tmp_path):
    ran, later = [], time.time() + 9000
    s = Scheduler([Job("@one", 60, lambda: ran.append(1), rest=lambda due: later)], str(tmp_path / "s.json"))
    s.tick()
    assert not ran and s.next_run(s.jobs[0]) == later
    s.run_soon("@one")
    s.tick()
    assert ran == [1]


def test_they_work_in_the_off_time_and_get_a_turn_on_a_busy_day_too(den, tmp_path):
    project, model = den
    jobs = load_prompt_jobs(project)
    s, one = Scheduler(jobs, str(tmp_path / "s.json")), next(j for j in jobs if j.name == "@one")

    def due(hours_ago):
        s.state["@one"] = {"last": time.time() - (4 + hours_ago) * 3600, "ok": True}
        return s.next_run(one) <= time.time()
    assert due(1)
    used(project.home, ("@two", "agent", 1, 1 / 60))
    assert due(1)                                                             # the other one is no work of yours
    used(project.home, ("The film script", "agent", 5, 6 / 60))
    assert not due(1) and due(7)                                              # a film pauses between two steps
    s.run_soon("@one")
    assert s.next_run(one) == 0                                                # you said now
    os.remove(f"{project.home}/gpu-log.jsonl")
    with gpu.model_turn(project.home):
        assert not due(1)
    room.Room(project.home, "den").say("hi")
    model.script += [Response(text="done")]
    run(project, "@one")
    with open(f"{project.home}/gpu-log.jsonl", encoding="utf-8") as f:
        assert json.loads(f.readlines()[-1])["kind"] == "owner"                # your message in the group goes before a film


def test_the_time_it_stands_aside_for_your_work_is_not_its_own(tmp_path, monkeypatch):
    monkeypatch.delenv("VAULTONE_CARD", raising=False)
    home, waits = str(tmp_path), [True, True]
    monkeypatch.setattr(gpu, "ahead", lambda turn=None: bool(waits and waits.pop()))
    with gpu.model_turn(home, who="@one"):
        waits[:] = [True, True]
        began = time.time()
        gpu.give_way()
        stood = time.time() - began
        assert stood >= .5 and gpu.turn_seconds() < stood
    assert gpu._rows(home)[-1]["seconds"] < stood


def test_a_run_ends_when_the_share_runs_out_in_the_middle(den, monkeypatch):
    project, model = den
    monkeypatch.setattr(gpu, "allowance", lambda *a: (1e-9, 0.0, {}))
    monkeypatch.setattr(gpu, "turn_seconds", lambda: 1.0)
    model.script += [Response(text="never read")]
    assert run(project, "@one").startswith("stopped: its time on the graphics card is used up")


def test_the_settings_are_checked_and_stay_when_the_agent_is_edited_on_the_phone(den, tmp_path):
    project, _ = den
    for bad in ("room: den", "isolated: true\nroom: ../x", "isolated: true\ngpu_hours: 0", "gpu_hours: lots"):
        with pytest.raises(ValueError):
            parse(str(tmp_path / "x.md"), text=f"---\n{bad}\n---\nr")
    form = dict(agent_editor.view(project.agents()[0]["one"]), original="one", web=False)
    agent_editor.save(project, project.registry(), form)
    one = load_agents(project.home)[0]["one"]
    assert one.room == "den" and one.gpu_hours == 1 and set(room.TOOLS) <= set(one.tools) and "web_search" not in one.tools


def test_the_phone_can_keep_the_second_agents_model_alias(den):
    from harness.gateway.core import Gateway
    project, _ = den
    path = Path(project.home, "agents", "two.md")
    path.write_text(SEALED.format("two").replace("room: den", "room: den\nmodel: fast"))
    gw = Gateway(project)
    data = gw.agent_list()
    form = next(a for a in data["agents"] if a["name"] == "two")
    # A select with no matching option sends an empty value.
    selected = form["model"] if form["model"] in data["models"] else ""
    gw.save_agent(dict(form, original="two", model=selected, description="Maps"))
    assert gw._model_of("@two") == "b"


@pytest.mark.parametrize("every", ["1h", "4h"])
def test_editing_an_agent_with_a_separator_in_its_task_keeps_it_sealed(den, every):
    project, _ = den
    path = Path(project.home, "agents", "two.md")
    path.write_text(SEALED.format("two").replace("4h", every).replace("Free time.", "'Separate the entries with --- on its own line.'"))
    form = dict(agent_editor.view(project.agents()[0]["two"]), original="two", description="Journal")
    saved = agent_editor.save(project, project.registry(), form)
    assert saved.isolated and saved.room == "den" and saved.gpu_hours == 1


@pytest.mark.parametrize("rename", [True, False])
def test_a_room_keeps_the_time_already_spent_by_a_former_name(den, tmp_path, monkeypatch, rename):
    project, model = den
    log = gpu._write_down
    monkeypatch.setattr(gpu, "_write_down", lambda h, row: log(h, dict(row, at=time.time() - 7200, seconds=3600)))
    model.script.append(Response(text="done"))
    run(project, "@two")
    if rename:
        form = dict(agent_editor.view(project.agents()[0]["two"]), original="two", name="new")
        agent_editor.save(project, project.registry(), form)
    else:
        agent_editor.delete(project, "two")
    job = next(j for j in load_prompt_jobs(project) if j.name == "@one")
    assert Scheduler([job], str(tmp_path / "s.json")).next_run(job) > time.time() + 3600


def test_what_you_write_in_the_group_each_answers_once_whatever_is_left(den, tmp_path):
    project, model = den
    used(project.home, ("@one", "agent", 90, 1))
    jobs = load_prompt_jobs(project)
    s = Scheduler(jobs, str(tmp_path / "s.json"))
    for name in ("@one", "@two"):
        s.state[name] = {"last": time.time() - 60, "ok": True}
    job = {j.name: j for j in jobs}
    assert s.next_run(job["@one"]) > time.time() and s.next_run(job["@two"]) > time.time()
    den_room = room.Room(project.home, "den")
    den_room.say("What did you two find?")
    room.Room(project.home, "den", "two").next("one", 600)                    # an agent can't put your answer off
    for name in ("@one", "@two"):
        assert s.next_run(job[name]) == 0
        model.script += [Response(text="", tool_calls=[ToolCall("room_post", {"text": f"{name} found moss"})]), Response(text="done")]
        job[name].fn()
        asked = [m for m in model.seen[-1] if m["role"] == "user"][-1]["content"]
        assert asked.startswith("The user wrote in the group chat") and "The user, " in asked and "    What did you two find?" in asked and "Free time." not in asked
        assert not room.Room(project.home, "den", name[1:]).called()
    assert "@one found moss" in asked                                          # the second sees what the first said
    assert [n["from"] for n in den_room.notes()] == ["you", "one", "two"]
