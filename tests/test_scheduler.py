import json
import time
from pathlib import Path

import pytest

from harness.app import Project
from harness.models.types import Response, ToolCall
from harness.scheduler import Job, Scheduler, SchedulerBusy, _Lock, load_prompt_jobs, next_at, parse_every, prompt_job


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


def test_yaml_boolean_is_not_a_one_second_interval(tmp_path):
    p = tmp_path / "schedule.yaml"
    p.write_text("jobs:\n- {name: report, every: yes, prompt: work}\n")
    with pytest.raises(ValueError, match="interval"):
        load_prompt_jobs(Project.at(str(tmp_path)), str(p))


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


def test_an_agent_that_finds_nothing_to_do_comes_less_often_until_there_is_work(tmp_path):
    """The builder came every hour with an empty queue and held up the others in the line."""
    clock, says, asked = Clock(), ["done: HEARTBEAT_OK"], []
    s = Scheduler([Job("@b", 3600, lambda: says[-1], eases=True, woken=lambda last: bool(asked)), Job("watch", 3600, lambda: says[0])], str(tmp_path / "s.json"), clock=clock)

    def hours(name):
        """How many hours after its run it is due again."""
        return (s.next_run(next(j for j in s.jobs if j.name == name)) - s.state[name]["last"]) / 3600
    seen = []
    for _ in range(6):
        s.tick()
        seen.append(hours("@b"))
        clock.t += 6 * 3600
    assert seen == [1, 1, 2, 4, 6, 6] and hours("watch") == 1      # the owner's own list keeps its pace
    s.tick()
    clock.t += 60
    assert s.tick() == []
    asked.append("a message")
    says.append("done: built it")
    assert [r["job"] for r in s.tick()] == ["@b"]                  # a message brings it at once, and work brings back its pace
    asked.clear()
    assert hours("@b") == 1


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


def test_wake_once_obeys_the_running_scheduler(tmp_path, monkeypatch):
    from harness import cli, scheduler
    calls = []
    monkeypatch.setattr(scheduler, "load_prompt_jobs", lambda *_a, **_k: [Job("daily", 86400, lambda: calls.append(1))])
    with _Lock(str(tmp_path / "schedule_state.json.lock")):
        assert cli.main(["--home", str(tmp_path), "wake", "--once"]) == 2
    assert not calls


def test_second_gateway_cannot_offer_an_inactive_scheduler(tmp_path, monkeypatch):
    from rich.console import Console

    from harness import cli, scheduler
    monkeypatch.setattr(scheduler, "load_prompt_jobs", lambda *_a, **_k: [])
    with _Lock(str(tmp_path / "schedule_state.json.lock")):
        result = cli._start_scheduled_agents(Project.at(str(tmp_path)), Console(quiet=True))
        assert result is None


def test_start_reads_latest_state_under_lock(tmp_path):
    calls, state, clock = [], str(tmp_path / "s.json"), Clock()
    jobs = [Job("daily", 86400, lambda: calls.append(1))]
    naps = []
    waiting = Scheduler(jobs, state, clock=clock, sleep=naps.append)
    Scheduler(jobs, state, clock=clock).tick()
    waiting.run_forever(stop=lambda: bool(naps))
    assert calls == [1]


@pytest.mark.parametrize("bad", ["jobs: [", "- not a mapping", "jobs: 1"])
def test_wake_reports_bad_schedule(tmp_path, bad):
    from harness import cli
    (tmp_path / "schedule.yaml").write_text(bad)
    assert cli.main(["--home", str(tmp_path), "wake", "--once"]) == 2


def test_bad_state_for_one_job_does_not_stop_the_rest(tmp_path):
    state = tmp_path / "s.json"
    state.write_text('{"one":null, "two":{"last": "yesterday"}}')
    s = Scheduler([Job(n, 3600, lambda: None) for n in ("one", "two", "three")], str(state))
    assert [r["job"] for r in s.tick()] == ["one", "two", "three"]


def test_repeated_hour_has_one_daily_slot(monkeypatch):
    import calendar

    from harness.scheduler import next_at
    # The local clock rolls back at 02:00. This C library resolves ambiguous times to standard time.
    first = calendar.timegm((2026, 11, 1, 1, 30, 0))
    monkeypatch.setattr(time, "localtime", lambda t: time.gmtime(t if t < first + 1800 else t - 3600))
    monkeypatch.setattr(time, "mktime", lambda t: calendar.timegm(t) + (0 if t[-1] == 1 else 3600))
    assert next_at("01:30", first) == first + 25 * 3600
    assert next_at("01:30", first - 60) == first


def test_missing_spring_hour_is_not_run_before_the_gap(monkeypatch):
    import calendar

    from harness.scheduler import next_at
    jump = calendar.timegm((2026, 3, 8, 2, 0, 0))
    monkeypatch.setattr(time, "localtime", lambda t: time.gmtime(t if t < jump else t + 3600))
    monkeypatch.setattr(time, "mktime", lambda t: calendar.timegm(t) - (0 if t[-1] == 0 else 3600))
    assert next_at("02:30", jump - 3600) == jump + 1800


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
    assert out.endswith("[the harness saw: 1 refused]") and out.startswith("blocked") and not (home / "workspace" / "x.txt").exists()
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


def test_written_job_cannot_take_an_agents_clock(tmp_path):
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "one.md").write_text("---\nevery: 4h\ntask: Look around.\n---\nYou are one.")
    (tmp_path / "schedule.yaml").write_text("jobs:\n- {name: '@one', every: 15m, prompt: hello}\n")
    jobs = load_prompt_jobs(Project.at(str(tmp_path)), warn=pytest.fail)
    Scheduler(jobs, str(tmp_path / "state.json"))
    assert [(j.name, j.every) for j in jobs[:2]] == [("@one", 14400), ("@one (2)", 900)]


def test_schedule_typo_keeps_separately_configured_jobs(tmp_path):
    (tmp_path / "HEARTBEAT.md").write_text("- Check disk space\n")
    (tmp_path / "notify.json").write_text('{"ntfy": "http://localhost"}')
    (tmp_path / "schedule.yaml").write_text("jobs: [")
    warnings = []
    jobs = load_prompt_jobs(Project.at(str(tmp_path)), warn=warnings.append)
    assert warnings and [j.name for j in jobs] == ["digest", "heartbeat"]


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


DIES = """
import os, sys
from harness.app import Project
from harness.models.types import ModelConfig, Response, ToolCall
from harness.scheduler import Scheduler, prompt_job

class Client:
    cfg = ModelConfig(name="fake", provider="ollama", model="f", base_url="http://x")
    n = 0
    def activate(self): pass
    def complete(self, messages, tools=None):
        self.n += 1
        if self.n == 1:
            return Response(tool_calls=[ToolCall("write_file", {"path": "one.txt", "content": "1"}, id="a")])
        return Response(tool_calls=[ToolCall("write_file", {"path": "two.txt", "content": "2"}, id="b")])

fake = Client()
Project.client = lambda self, model=None: fake
from harness.tools import Dispatcher
real = Dispatcher.execute
def execute(self, call):
    res = real(self, call)
    if call.id == "b":
        os._exit(9)            # the power goes: nothing is cleaned up, nothing is saved any more
    return res
Dispatcher.execute = execute
job = prompt_job(Project.at(sys.argv[1]), "@night", "6h", "write one.txt and two.txt")
Scheduler([job], os.path.join(sys.argv[1], "s.json")).tick()
"""


def test_a_shift_goes_on_after_a_power_cut_and_knows_what_it_was_doing(tmp_path, monkeypatch):
    import subprocess
    import sys
    home = tmp_path / "home"
    home.mkdir()
    (home / "DELEGATION.md").write_text("## Do\n- write_file: **\n")
    assert subprocess.run([sys.executable, "-c", DIES, str(home)], cwd=Path(__file__).parents[1]).returncode == 9
    seen = []

    class Client(FakeClient):
        def complete(self, messages, tools=None):
            seen.append([dict(m) for m in messages])
            return super().complete(messages, tools)
    fake = Client([Response(text="both are there")])
    monkeypatch.setattr(Project, "client", lambda self, model=None: fake)
    job = prompt_job(Project.at(str(home)), "@night", "6h", "write one.txt and two.txt")
    s = Scheduler([job], str(home / "s.json"))
    assert [r["ok"] for r in s.tick()] == [True]                          # at once, not in six hours
    calls = [c["function"]["arguments"] if "function" in c else c for m in seen[0] for c in m.get("tool_calls") or []]
    assert "one.txt" in str(calls) and "two.txt" in str(calls)             # also the call it died in
    assert "cut off" in seen[0][-1]["content"] and "interrupted" in str(seen[0])
    assert s.tick() == [] and not (home / "running" / "_night.json").exists()


def test_a_shift_that_brings_the_program_down_is_not_tried_for_ever(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project, n = Project.at(str(home)), []

    class Client(FakeClient):
        def complete(self, messages, tools=None):
            n.append(len(messages))
            raise SystemExit
    monkeypatch.setattr(Project, "client", lambda self, model=None: Client([]))
    for left in (1, 2, 2):                                                 # the shift, once more, then not before its next slot
        s = Scheduler([prompt_job(project, "@night", "6h", "go")], str(tmp_path / "s.json"))
        if left == 2 and len(n) == 2:
            assert s.tick() == []
        else:
            with pytest.raises(SystemExit):
                s.tick()
        assert len(n) == left
    assert project.gate().check("write_file", {"path": project._h("running/_night.json"), "content": "x"}) == "never"


def test_run_soon_during_scheduler_save(tmp_path, monkeypatch):
    import os
    import threading
    from concurrent.futures import ThreadPoolExecutor
    saving, requested, done = threading.Event(), threading.Event(), threading.Event()
    replace = os.replace

    def overlap(src, dst):
        if not saving.is_set():
            saving.set()
            assert requested.wait(5)
            done.wait(0.2)
        replace(src, dst)

    def request():
        assert saving.wait(5)
        requested.set()
        s.run_soon("two")
        done.set()

    s = Scheduler([Job("one", 60, lambda: None), Job("two", 0, lambda: None)], str(tmp_path / "schedule.json"))
    monkeypatch.setattr(os, "replace", overlap)
    with ThreadPoolExecutor(1) as pool:
        phone = pool.submit(request)
        runs = s.tick()
        phone.result()
    assert [r["job"] for r in runs + s.tick()] == ["one", "two"]


@pytest.mark.parametrize("first,second", [("one", "one"), ("one two", "one.two")])
def test_only_the_interrupted_job_resumes(tmp_path, monkeypatch, first, second):
    p = tmp_path / "schedule.yaml"
    p.write_text(json.dumps({"jobs": [{"name": name, "every": "1h", "prompt": task}
                                      for name, task in [(first, "one"), (second, "two")]]}))
    jobs = load_prompt_jobs(Project.at(str(tmp_path)), str(p))[:2]

    class Crash(FakeClient):
        def complete(self, messages, tools=None):
            raise SystemExit

    monkeypatch.setattr(Project, "client", lambda *args: Crash([]))
    with pytest.raises(SystemExit):
        jobs[1].fn()
    assert [j.woken(time.time()) for j in jobs] == [False, True]


def test_two_jobs_of_one_name_each_get_a_clock(tmp_path):
    p = tmp_path / "schedule.yaml"
    p.write_text("jobs:\n- {name: a, every: 1h, prompt: x}\n- {name: a, every: 1h, prompt: y}\n", encoding="utf-8")
    names = [j.name for j in load_prompt_jobs(Project.at(str(tmp_path / "h")), str(p))]
    assert "a" in names and "a (2)" in names


def test_second_job_records_under_its_own_name(tmp_path, monkeypatch):
    from harness import live

    p = tmp_path / "schedule.yaml"
    p.write_text("jobs:\n- {name: a, every: 1h, prompt: x}\n- {name: a, every: 1h, prompt: y}\n")
    jobs = load_prompt_jobs(Project.at(str(tmp_path)), str(p))
    monkeypatch.setattr(Project, "client", lambda *args: FakeClient([Response(text="second")]))
    jobs[1].fn()
    assert live.read(str(tmp_path), "a (2)")[-1]["text"] == "second"
    assert not live.read(str(tmp_path), "a")


def test_a_zone_without_summer_time_has_a_next_time(monkeypatch):
    real = time.mktime

    def mac(t):                                  # what a Mac answers in a zone that never had summer time
        if t[8] == 1:
            raise OverflowError("mktime argument out of range")
        return real(t)
    monkeypatch.setattr(time, "mktime", mac)
    now = time.time()
    assert now < next_at("07:30", now) <= now + 90000


def test_a_refused_write_does_not_end_the_schedule_of_every_agent(tmp_path, monkeypatch):
    ran, refused = [], []
    s = Scheduler([Job("a", 0.001, lambda: ran.append(1) or "x")], str(tmp_path / "s.json"), str(tmp_path / "log.jsonl"))
    log = s._log

    def once_locked(rec):
        if not refused:
            refused.append(rec)
            raise PermissionError("in use by another program")
        log(rec)
    monkeypatch.setattr(s, "_log", once_locked)
    s.run_forever(stop=lambda: len(ran) >= 2, max_sleep=.01)
    assert len(ran) == 2 and "PermissionError" in (tmp_path / "errors.log").read_text(encoding="utf-8")
