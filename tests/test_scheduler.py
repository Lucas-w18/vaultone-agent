import json
import time
from pathlib import Path

import pytest

from harness.app import Project
from harness.models.types import Response, ToolCall
from harness.scheduler import Job, Scheduler, SchedulerBusy, _Lock, load_prompt_jobs, parse_every, prompt_job


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_parse_every():
    assert parse_every("90s") == 90 and parse_every("15m") == 900
    assert parse_every("6h") == 21600 and parse_every("1d") == 86400 and parse_every(30) == 30
    for bad in ("", "0m", "-1h", "1w", "soon"):
        with pytest.raises(ValueError):
            parse_every(bad)


def test_runs_when_due_and_persists_across_restart(tmp_path):
    clock, ran = Clock(), []
    jobs = [Job("a", 60, lambda: ran.append("a") or "did a"), Job("b", 3600, lambda: ran.append("b"))]
    st, log = str(tmp_path / "s.json"), str(tmp_path / "l.jsonl")
    s = Scheduler(jobs, st, log, clock=clock)
    assert [r["job"] for r in s.tick()] == ["a", "b"]          # never ran: both due
    assert s.tick() == []                                       # nothing due yet
    clock.t += 61
    assert [r["job"] for r in s.tick()] == ["a"]
    # a restart reads the state file: nothing is re-run early
    s2 = Scheduler(jobs, st, log, clock=clock)
    assert s2.tick() == []
    clock.t += 3600
    assert [r["job"] for r in s2.tick()] == ["a", "b"]
    recs = [json.loads(x) for x in Path(log).read_text(encoding="utf-8").splitlines()]
    assert recs[0]["result"] == "did a" and all(r["ok"] for r in recs)


def test_a_run_cut_short_by_a_restart_is_not_started_again(tmp_path):
    # "Run now", then a gateway restart mid-shift started the shift over each time
    clock, st = Clock(1_000_000.0), str(tmp_path / "s.json")

    def killed():
        raise SystemExit                                        # the process dies mid-run
    s = Scheduler([Job("a", 3600, killed)], st, clock=clock)
    s.run_soon("a")
    with pytest.raises(SystemExit):
        s.tick()
    ran = []
    s2 = Scheduler([Job("a", 3600, lambda: ran.append(1))], st, clock=clock)
    clock.t += 60
    assert s2.tick() == [] and ran == []                        # waits for its next slot
    clock.t += 3600
    assert [r["job"] for r in s2.tick()] == ["a"]


def test_failure_is_logged_backs_off_and_never_kills_the_loop(tmp_path):
    clock, calls = Clock(), []

    def boom():
        calls.append(1)
        raise RuntimeError("supplier API down")
    s = Scheduler([Job("x", 86400, boom, backoff=100), Job("y", 86400, lambda: "fine")],
                  str(tmp_path / "s.json"), clock=clock)
    recs = s.tick()
    assert [r["ok"] for r in recs] == [False, True] and "supplier API down" in recs[0]["error"]
    clock.t += 99
    assert s.tick() == []
    clock.t += 2                                                  # 1st retry after 100s
    assert s.tick()[0]["job"] == "x"
    clock.t += 150
    assert s.tick() == []                                         # 2nd retry waits 200s
    clock.t += 60
    assert s.tick()[0]["job"] == "x" and len(calls) == 3


def test_duplicate_names_refused(tmp_path):
    with pytest.raises(ValueError):
        Scheduler([Job("a", 1, lambda: 0), Job("a", 2, lambda: 0)], str(tmp_path / "s.json"))


def test_second_scheduler_on_the_same_state_is_refused(tmp_path):
    p = str(tmp_path / "s.json.lock")
    with _Lock(p):
        with pytest.raises(SchedulerBusy):
            with _Lock(p):
                pass
    with _Lock(p):                                                # released again
        pass


def test_run_forever_sleeps_until_the_next_job(tmp_path):
    clock, sleeps = Clock(), []

    def sleep(sec):
        sleeps.append(sec)
        clock.t += sec
    s = Scheduler([Job("a", 300, lambda: None)], str(tmp_path / "s.json"), clock=clock, sleep=sleep)
    s.run_forever(stop=lambda: len(sleeps) >= 4, max_sleep=120)
    assert sleeps == [120, 120, 60, 120]
    assert s.state["a"]["last"] == 1300.0                         # ran at 1000 and again at 1300


def test_a_failing_on_run_display_does_not_stop_the_schedule(tmp_path):
    # printing a result with "→" to a cp1252 log raised and killed the scheduler thread
    clock, sleeps, ran = Clock(), [], []

    def sleep(sec):
        sleeps.append(sec)
        clock.t += sec

    def show(rec):
        raise UnicodeEncodeError("charmap", "→", 0, 1, "character maps to <undefined>")
    s = Scheduler([Job("a", 100, lambda: ran.append(1))], str(tmp_path / "s.json"), clock=clock, sleep=sleep)
    s.run_forever(stop=lambda: len(sleeps) >= 3, max_sleep=100, on_run=show)
    assert len(ran) == 3


class FakeClient:
    def __init__(self, script):
        from harness.models.types import ModelConfig
        self.cfg = ModelConfig(name="fake", provider="ollama", model="f", base_url="http://x")
        self.script = list(script)

    def activate(self):
        pass

    def complete(self, messages, tools=None):
        return self.script.pop(0)


def test_prompt_job_runs_unattended_and_denies_asks(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / "DELEGATION.md").write_text("## Do\n- read_file: **\n## Ask\n- write_file: **\n")
    project = Project.at(str(home))
    fake = FakeClient([Response(tool_calls=[ToolCall("write_file", {"path": "x.txt", "content": "hi"})]),
                       Response(text="could not write")])
    monkeypatch.setattr(Project, "client", lambda self, model=None: fake)
    job = prompt_job(project, "j", "1h", "write x.txt")
    out = job.fn()
    assert out.startswith("blocked") and not (home / "workspace" / "x.txt").exists()
    assert "ask-denied" in (home / "HANDOFF.md").read_text(encoding="utf-8")


def test_load_prompt_jobs_validates(tmp_path):
    project = Project.at(str(tmp_path / "h"))
    p = tmp_path / "sched.yaml"
    p.write_text("jobs:\n  - {name: a, every: 15m, prompt: hello}\n")
    jobs = load_prompt_jobs(project, str(p))
    assert jobs[0].name == "a" and jobs[0].every == 900
    p.write_text("jobs:\n  - {name: a, prompt: hello}\n")
    with pytest.raises(ValueError):
        load_prompt_jobs(project, str(p))


def test_schedule_files_are_protected_from_the_agent(tmp_path):
    project = Project.at(str(tmp_path / "h"))
    g = project.gate()
    assert g.check("write_file", {"path": project._h("schedule.yaml"), "content": "x"}) == "never"


def test_model_turn_is_one_at_a_time_across_handles(tmp_path):
    import threading
    import time as _t

    from harness.gpu import model_turn
    order, waited = [], []

    def worker(name, hold):
        with model_turn(str(tmp_path), poll=0.01, on_wait=lambda: waited.append(name)):
            order.append(name + "-in")
            _t.sleep(hold)
            order.append(name + "-out")
    a = threading.Thread(target=worker, args=("a", 0.3))
    a.start()
    _t.sleep(0.05)
    b = threading.Thread(target=worker, args=("b", 0))
    b.start()
    a.join()
    b.join()
    assert order == ["a-in", "a-out", "b-in", "b-out"] and waited == ["b"]
    with pytest.raises(TimeoutError):
        with model_turn(str(tmp_path)):
            with model_turn(str(tmp_path), timeout=0.1, poll=0.02):
                pass


def test_a_chat_gets_the_model_between_two_steps_of_a_scheduled_run(tmp_path, monkeypatch):
    import threading

    from harness.gpu import model_turn, using
    home = tmp_path / "home"
    home.mkdir()
    (home / "DELEGATION.md").write_text("## Do\n- read_file: **\n")
    order, waiting, owner = [], threading.Event(), []

    def chat():
        with model_turn(str(home), timeout=20, on_wait=waiting.set, owner=True):
            order.append("chat")

    class Slow(FakeClient):
        def complete(self, messages, tools=None):
            order.append("step")
            if len(order) == 1:
                owner.append(using(str(home))["who"])
                threading.Thread(target=chat).start()
                assert waiting.wait(10)
                time.sleep(1)                                   # long enough for the chat to say it is waiting
            return super().complete(messages, tools)
    fake = Slow([Response(tool_calls=[ToolCall("read_file", {"path": "x.txt"})]), Response(text="done")])
    monkeypatch.setattr(Project, "client", lambda self, model=None: fake)
    assert prompt_job(Project.at(str(home)), "@night", "1h", "read x.txt").fn().startswith("done")
    assert order == ["step", "chat", "step"] and owner == ["@night"]


def test_a_pause_holds_gpu_jobs_back_and_lets_the_rest_run(tmp_path):
    ran, on = [], [True]
    s = Scheduler([Job("@builder", 60, lambda: ran.append("builder"), gpu=True), Job("digest", 60, lambda: ran.append("digest"))],
                  str(tmp_path / "s.json"), clock=Clock(), paused=lambda: on[0])
    s.tick()
    assert ran == ["digest"]
    on[0] = False
    s.tick()
    assert ran == ["digest", "builder"]
