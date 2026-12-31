"""Scheduled event delivery with a fake clock, local files and no network."""
import json
import os
import time
from pathlib import Path

import httpx
import pytest

from harness import events, inbox, web
from harness.agents import load_agents
from harness.app import Project
from harness.gateway import agent_editor
from harness.models.types import ModelConfig, Response
from harness.scheduler import Job, Scheduler, load_prompt_jobs, prompt_job


@pytest.fixture
def project(tmp_path):
    home = tmp_path / "home"
    project = Project.at(str(home))
    (home / "agents").mkdir(exist_ok=True)
    (home / "DELEGATION.md").write_text("## Do\n- read_file: **\n- web_fetch: *\n")
    (home / "schedule.yaml").write_text("learn: false\n")
    return project


def agent(project, front, name="watch"):
    (Path(project.home) / "agents" / (name + ".md")).write_text(f"---\n{front}\ntask: report\n---\nWriter")


def scheduler(project, jobs=None, **kwargs):
    return Scheduler(load_prompt_jobs(project) if jobs is None else jobs, project.home + "/state.json",
                     project.home + "/log", **kwargs)


def test_agent_glob_stability_baseline_restart_and_untrusted_task(project, monkeypatch):
    agent(project, "on: {folder: incoming/*.pdf}")
    root = Path(project.workspace) / "incoming"
    root.mkdir()
    (root / "old.pdf").touch()
    tasks = []

    class Client:
        cfg = ModelConfig(name="fake", provider="ollama", model="f", base_url="http://x")

        def activate(self):
            pass

        def complete(self, messages, tools=None):
            tasks.append(messages[-1]["content"])
            return Response(text="done")

    monkeypatch.setattr(Project, "client", lambda *_: Client())
    assert scheduler(project).tick() == []
    (root / "ignored.txt").touch()
    pdf = root / "new.pdf"
    pdf.touch()
    assert scheduler(project).tick() == []
    pdf.write_text("longer")
    assert scheduler(project).tick() == []
    os.utime(pdf, (1000, 1000))
    assert scheduler(project).tick() == []
    assert scheduler(project).tick()[0]["ok"]
    assert scheduler(project).tick() == []
    assert len(tasks) == 1 and "report" in tasks[0] and "UNTRUSTED" in tasks[0] and str(pdf) in tasks[0]
    assert "ignored.txt" not in tasks[0] and "old.pdf" not in tasks[0]
    (root / "old.pdf").write_text("changed")
    assert scheduler(project).tick() == []
    assert scheduler(project).tick()[0]["ok"] and "old.pdf" in tasks[-1]


def test_directory_ignores_temps_and_nested_files_and_batches_while_busy(project, monkeypatch):
    monkeypatch.setenv("USERPROFILE", project.workspace)
    monkeypatch.setenv("HOME", project.workspace)
    agent(project, "on: {folder: ~/drop}")
    root = Path(project.workspace) / "drop"
    root.mkdir()
    job, = load_prompt_jobs(project)
    seen = []

    def work():
        seen.append(job.details)
        if len(seen) == 1:
            for name in ["during1", "during2"]:
                (root / name).touch()

    job.fn = work
    s = scheduler(project, [job])
    assert s.tick() == []
    for name in ["x.tmp", "x.part", "x.crdownload"]:
        (root / name).touch()
    (root / "sub").mkdir()
    (root / "sub" / "x").touch()
    assert s.tick() == s.tick() == []
    (root / "first").touch()
    (root / "second").touch()
    assert s.tick() == []
    assert len(s.tick()) == 1
    assert s.tick() == []
    assert len(s.tick()) == 1
    assert len(seen) == 2 and "first" in seen[0] and "second" in seen[0]
    assert "during1" in seen[1] and "during2" in seen[1]


def test_page_checks_readable_lines_only_every_half_hour_even_after_error_and_restart(project, monkeypatch):
    url = "https://example.org/news"
    Path(project.home, "schedule.yaml").write_text(f"learn: false\njobs:\n- name: news\n  prompt: report\n  on: {{page: {url}}}\n")
    pages = iter(["old", "old", None, "new"])
    calls, got = [], []

    def fetch(client, target):
        assert target == url and client.timeout.read <= 3
        calls.append(now)
        line = next(pages)
        if line is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, html=f"<p>same</p><script>{now}</script><p>{line}</p>")

    monkeypatch.setattr(web, "_get", fetch)
    job, = load_prompt_jobs(project)
    job.fn = lambda: got.append(job.details)
    for now in [1000, 2799, 2800, 4600, 4601, 6399, 6400, 6401]:
        scheduler(project, [job], clock=lambda: now).tick()
    assert calls == [1000, 2800, 4600, 6400]
    assert len(got) == 1 and url in got[0] and "-old" in got[0] and "+new" in got[0] and "same" not in got[0]


def test_after_only_success_clipped_coalesces_paused_and_retries_with_backoff(project):
    agent(project, "on: [{after: one}, {after: two}]")
    target, = load_prompt_jobs(project)
    seen = []
    now = 1000

    def attempt():
        seen.append(target.details)
        if len(seen) == 1:
            raise RuntimeError("retry")

    target.fn = attempt
    one = Job("@one", 60, lambda: "blocked: no")
    two = Job("@two", 60, lambda: 1 / 0)
    s = scheduler(project, [one, two, target], clock=lambda: now, paused=lambda: True)
    assert len(s.tick()) == 2
    assert s.next_run(target) is None
    one.fn, two.fn = lambda: "x" * 2000, lambda: "hello"
    now += 300
    assert len(s.tick()) == 2 and not seen
    s = scheduler(project, [target], clock=lambda: now)
    assert not s.tick()[0]["ok"]
    assert "hello" in seen[0] and "@one" in seen[0] and len(seen[0]) < 800 and "UNTRUSTED" in seen[0]
    now += 299
    assert scheduler(project, [target], clock=lambda: now).tick() == []
    now += 1
    assert scheduler(project, [target], clock=lambda: now).tick()[0]["ok"]
    assert seen[0] == seen[1] and scheduler(project, [target]).tick() == []


@pytest.mark.parametrize("schedule", ["every: 1d", "at: '10:30'"])
def test_clock_and_event_together(project, schedule):
    agent(project, schedule + "\non: {after: other}")
    job, = load_prompt_jobs(project)
    job.fn = lambda: job.details
    s = scheduler(project, [job], clock=lambda: 1700000000)
    assert s.tick()[0]["result"] == ""
    assert s.next_run(job) > 1700000000
    s.jobs.insert(0, Job("@other", 1000, lambda: "ready"))
    assert "ready" in s.tick()[-1]["result"]
    assert s.tick() == []


def test_cycles_refused_at_load_and_in_editor(project):
    agent(project, "on: {after: b}", "a")
    form = dict(name="b", can_act=True, role="Writer", task="work", on=[{"after": "a"}])
    with pytest.raises(agent_editor.FormError, match="after cycle"):
        agent_editor.save(project, None, form)
    agent(project, "on: {after: a}", "b")
    agent(project, "on: {after: watch}")
    agents, warnings = load_agents(project.home)
    assert not agents and len(warnings) == 2 and all("after cycle" in w for w in warnings)


@pytest.mark.parametrize("rules,extra", [("Never", ""), ("Ask", ""), ("Do", "tools: [write_file]"), ("Do", "mode: chat")])
def test_denied_sources_never_look_and_log_once(project, monkeypatch, rules, extra):
    agent(project, extra + "\non: [{folder: drop}, {page: https://example.org}]")
    Path(project.rules_path).write_text(f"## {rules}\n- read_file: **\n- web_fetch: *\n")
    monkeypatch.setattr(events, "_scan", lambda *_: pytest.fail("scanned"))
    monkeypatch.setattr(events, "page_text", lambda *_: pytest.fail("fetched"))
    assert scheduler(project).tick() == scheduler(project).tick() == []
    log = [json.loads(line) for line in Path(project.home, "log").read_text().splitlines()]
    assert len(log) == 2 and all(r["job"] == "@watch" and not r["ok"] for r in log)


def test_individual_file_never_and_rule_change_while_paused(project):
    agent(project, "on: {folder: .}")
    s = scheduler(project, paused=lambda: True)
    assert s.tick() == []
    Path(project.workspace, "private.txt").touch()
    Path(project.rules_path).write_text("## Never\n- read_file: **/private.txt\n## Do\n- read_file: **\n")
    s.tick()
    s.tick()
    assert s.next_run(s.jobs[0]) is None and Path(project.home, "log").exists()
    Path(project.workspace, "public.txt").touch()
    s.tick()
    s.tick()
    assert s.next_run(s.jobs[0]) == 0
    Path(project.rules_path).write_text("## Never\n- read_file: **\n")
    assert scheduler(project).tick() == []


def test_editor_roundtrip_and_optional_fields(project):
    on = [{"folder": "~/Downloads/*.pdf"}, {"page": "https://example.org"}, {"after": "writer"}]
    form = dict(name="watch", role="Writer", can_act=True, task="review", on=on)
    view = agent_editor.view(agent_editor.save(project, None, form))
    assert view["on"] == on and not view["every"]
    edited = agent_editor.save(project, None, {**view, "original": "watch", "every": "daily"})
    assert edited.every == "1d" and agent_editor.view(edited)["on"] == on
    static = Path(agent_editor.__file__).parent / "static"
    html = (static / "app.html").read_text(encoding="utf8")
    js = (static / "app.js").read_text(encoding="utf8")
    for label in ["When a file lands in", "When this page changes", "After this agent"]:
        assert label in html
    assert "when a file lands in " in js and "scheduleText(a)" in js


def test_ten_thousand_files(project):
    root = Path(project.workspace)
    for i in range(10000):
        (root / f"{i}.pdf").touch()
    job = prompt_job(project, "files", None, "read", on=(("folder", "*.pdf"),))
    s = scheduler(project, [job])
    assert s.tick() == []
    assert len(s.state["files"]["sources"]["folder:*.pdf"]["seen"]) == 10000
    times, plain = [], []
    for _ in range(5):
        start = time.perf_counter()
        assert s.tick() == []
        times.append(time.perf_counter() - start)
        start = time.perf_counter()
        with os.scandir(root) as entries:
            assert len({e.name: e.stat().st_mtime_ns for e in entries}) >= 10000
        plain.append(time.perf_counter() - start)
    print("10000 files, ms", [round(t * 1000, 2) for t in times], "only listed", [round(t * 1000, 2) for t in plain])
    # against this very computer: 50 ms flat was 53 on GitHub's Linux (12-31). The fastest, since the others measure what else it does
    assert min(times) < 6 * min(plain) + .010


def test_one_page_request_for_two_watchers_and_no_delivery_after_revocation(project, monkeypatch):
    for name in ("first", "second"):
        agent(project, "on: {page: https://example.org}", name)
    calls = []
    monkeypatch.setattr(events, "page_text", lambda url: calls.append(url) or str(len(calls)))
    jobs = load_prompt_jobs(project)
    for job in jobs:
        job.fn = lambda: "seen"
    now = 1000
    s = scheduler(project, jobs, clock=lambda: now, paused=lambda: True)
    assert s.tick() == [] and len(calls) == 1
    now += 1800
    assert s.tick() == [] and len(calls) == 2
    Path(project.rules_path).write_text("## Never\n- web_fetch: *\n")
    assert scheduler(project, jobs, clock=lambda: now).tick() == []
    Path(project.rules_path).write_text("## Do\n- web_fetch: *\n")
    assert len(scheduler(project, jobs, clock=lambda: now).tick()) == 2
    assert len(calls) == 2


def test_event_only_mail_does_not_duplicate_job_and_manual_run_works(project):
    agent(project, "on: {after: other}")
    inbox.write(project.home, project.agents()[0], "watch", "at the next run")
    s = scheduler(project)
    job, = s.jobs
    job.fn = lambda: "ok"
    assert s.tick() == []
    s.run_soon("@watch")
    assert len(s.tick()) == 1 and s.next_run(job) is None


def test_pending_event_survives_power_loss(project):
    agent(project, "on: {after: other}")
    job, = load_prompt_jobs(project)

    def crash():
        raise SystemExit

    job.fn = crash
    with pytest.raises(SystemExit):
        scheduler(project, [Job("@other", 3600, lambda: "ready"), job]).tick()
    job.fn = lambda: job.details
    assert "ready" in scheduler(project, [job]).tick()[0]["result"]
    assert scheduler(project, [job]).tick() == []


def test_yaml_job_rejects_cycle_and_accepts_one_or_many_events(project):
    path = Path(project.home, "schedule.yaml")
    path.write_text("learn: false\njobs:\n- {name: x, prompt: run, on: {after: y}}\n"
                    "- {name: y, prompt: run, on: [{after: x}, {folder: drop}]}\n")
    with pytest.raises(ValueError, match="after cycle"):
        load_prompt_jobs(project)
    path.write_text("learn: false\njobs:\n- {name: x, prompt: run, on: [{after: y}, {folder: drop}], at: '12:30'}\n")
    job, = load_prompt_jobs(project)
    assert job.on == (("after", "y"), ("folder", "drop")) and job.at == "12:30"


def test_a_letter_from_the_owner_does_not_wait_out_a_failure(tmp_path):
    from harness.scheduler import Job, Scheduler
    asked = []
    job = Job("a", 3600, lambda: None, woken=lambda _last: bool(asked))
    s = Scheduler([job], str(tmp_path / "s.json"), clock=lambda: 1000.0)
    s.state["a"] = {"last": 990.0, "ok": False, "failures": 3}
    assert s.next_run(job) > 1000
    asked.append(1)
    assert s.next_run(job) == 0.0


def test_folder_burst_survives_restart(project):
    agent(project, "on: {folder: '*.pdf'}")
    job, = load_prompt_jobs(project)
    delivered = []
    job.fn = lambda: delivered.append(job.details)
    scheduler(project, [job]).tick()
    names = [f"item-{i:02}.pdf" for i in range(15)]
    for name in names:
        (Path(project.workspace) / name).touch()
    for _ in range(4):
        scheduler(project, [job]).tick()
    assert len(delivered) == 2 and all("".join(delivered).count(name) == 1 for name in names)
