"""The daily digest: what is held back for it, what is not, and that nothing waiting on you gets lost."""
import json
import os
import time

import pytest

from harness import digest, inbox, notify
from harness.app import Project
from harness.gateway.core import Gateway, Pending
from harness.models.types import ModelConfig, Response, ToolCall
from harness.scheduler import DAY, Job, Scheduler, load_prompt_jobs, next_at

AGENT = "---\nevery: 6h\ntask: write\n---\nYou write.\n"


@pytest.fixture()
def project(tmp_path):
    home = tmp_path / "home"
    (home / "agents").mkdir(parents=True)
    (home / "DELEGATION.md").write_text("## Do\n- send: *\n- ask_user: *\n")
    (home / "schedule.yaml").write_text("learn: false\n")
    (home / "agents" / "writer.md").write_text(AGENT)
    phone(home)
    return Project.at(str(home))


def phone(home, **more):
    (home / "notify.json").write_text(json.dumps({"ntfy": "https://ntfy.example/t", **more}))


@pytest.fixture()
def pushed(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "send", lambda home, title, text, **kw: out.append((title, text)) or 1)
    return out


def log(project, *runs, ago=60):
    with open(project.home + "/schedule_log.jsonl", "a", encoding="utf-8") as f:
        for job, ok, text in runs:
            ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago))
            f.write(json.dumps({"ts": ts, "job": job, "ok": ok, "seconds": 1,
                                ("result" if ok else "error"): text}) + "\n")


def run(project, monkeypatch, *script, job="@writer"):
    class Model:
        cfg = ModelConfig(name="fake", provider="ollama", model="f", base_url="http://x")

        def activate(self):
            pass

        def complete(self, messages, tools=None):
            r = script.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
    script = list(script)
    monkeypatch.setattr(Project, "client", lambda self, model=None: Model())
    return next(j for j in load_prompt_jobs(project) if j.name == job).fn()


def send_to_user(when):
    return Response(tool_calls=[ToolCall("send", {"to": "you", "text": "the draft is done", "when": when})])


# ── what rings the phone ─────────────────────────────────────────────────────
def test_results_and_failures_wait_for_the_digest(project, monkeypatch, pushed):
    run(project, monkeypatch, Response(text="wrote a page"))
    with pytest.raises(OSError):
        run(project, monkeypatch, OSError("model is down"))
    assert pushed == []


def test_without_a_digest_every_result_is_pushed(project, monkeypatch, pushed, tmp_path):
    phone(tmp_path / "home", digest=False)
    run(project, monkeypatch, Response(text="wrote a page"))
    with pytest.raises(OSError):
        run(project, monkeypatch, OSError("model is down"))
    assert [t for t, _ in pushed] == ["@writer", "@writer failed"]
    assert "digest" not in [j.name for j in load_prompt_jobs(project)]


def test_questions_and_urgent_messages_ring_at_once(project, monkeypatch, pushed):
    run(project, monkeypatch, send_to_user("next_run"), Response(text="ok"))
    assert pushed == []
    run(project, monkeypatch, send_to_user("now"), Response(text="ok"))
    run(project, monkeypatch, Response(tool_calls=[ToolCall("ask_user", {"question": "Which tone?"})]), Response(text="ok"))
    assert [t.split(" (")[0] for t, _ in pushed] == ["message from @writer", "question from @writer"]
    assert len(digest.waiting(project.home)) == 3                  # ringing does not take it off the list


def test_the_heartbeat_and_push_now_jobs_ring_at_once(project, monkeypatch, pushed, tmp_path):
    (tmp_path / "home" / "HEARTBEAT.md").write_text("- is the disk full?\n")
    (tmp_path / "home" / "schedule.yaml").write_text(
        "learn: false\njobs:\n- {name: quiet, every: 1d, prompt: x}\n- {name: loud, every: 1d, prompt: x, push: now}\n")
    for name in ("heartbeat", "quiet", "loud"):
        run(project, monkeypatch, Response(text="look at this"), job=name)
    assert [t for t, _ in pushed] == ["heartbeat", "loud"]
    (tmp_path / "home" / "schedule.yaml").write_text("jobs:\n- {name: a, every: 1d, prompt: x, push: later}\n")
    with pytest.raises(ValueError, match="push is now or digest"):
        load_prompt_jobs(project)


@pytest.mark.parametrize("cfg, at", [
    ({}, ""), ({"digest": "09:00"}, ""), ({"ntfy": "u"}, "08:00"), ({"ntfy": "u", "digest": True}, "08:00"),
    ({"ntfy": "u", "digest": "18:30"}, "18:30"), ({"ntfy": "u", "digest": False}, ""),
    ({"ntfy": "u", "digest": "25:00"}, "08:00"), ({"ntfy": "u", "digest": 8}, "08:00")])
def test_digest_time(tmp_path, cfg, at):
    (tmp_path / "notify.json").write_text(json.dumps(cfg))
    assert notify.digest_at(str(tmp_path)) == at


# ── what is in it ────────────────────────────────────────────────────────────
def test_runs_are_grouped_per_job_with_failures_and_recovery(project):
    log(project, ("@old", False, "too old"), ago=2 * DAY)
    log(project, ("@writer", False, "OSError: down"), ("@writer", True, "done: wrote **two** pages"),
        ("@scout", True, "done: HEARTBEAT_OK"), ("@poster", True, "step_cap: stopped after 60 steps"),
        ("learn", True, "reviewed 3 session(s); nothing new"), ("digest", True, "0 waiting, 0 failed, 1 done"))
    assert digest.render(digest.collect(project.home, time.time() - DAY)) == (
        "Failed: 2\n"
        "- @writer, 1 of 2 runs, working again: OSError: down\n"
        "- @poster, 1 of 1 run: stopped after 60 steps\n\n"
        "Done\n"
        "- @writer, 1 run: wrote two pages\n"
        "- nothing to report: @scout (1 run), learn (1 run)")


def test_one_damaged_run_does_not_block_the_digest(project):
    log(project, ("@writer", True, "done: good news"))
    with open(project.home + "/schedule_log.jsonl", "a") as f:
        f.write('{"job":"bad","ts":"broken"}\n{}\n')
    assert "good news" in digest.render(digest.collect(project.home, time.time() - DAY))


def test_a_run_cut_short_says_why(project, monkeypatch):
    refused = Response(tool_calls=[ToolCall("send", {"to": "nobody"})])
    (_, says) = "", run(project, monkeypatch, *[Response(tool_calls=[ToolCall("read_file", {"path": "C:/x"})])] * 6, refused)
    assert says.startswith("blocked: 6 refused actions in a row")


def test_waiting_items_are_cut_last_and_every_cut_is_counted(project):
    d = {"waiting": [{"kind": "question", "from": "writer", "text": f"{i} " + "q" * 300} for i in range(30)],
         "failed": [{"job": f"@f{i}", "runs": 1, "failures": 1, "ok": False, "why": "e" * 300, "said": ""} for i in range(5)],
         "done": [{"job": f"@d{i}", "runs": 1, "failures": 0, "ok": True, "why": "", "said": "s" * 300} for i in range(5)]}
    text = digest.render(d)
    assert len(text) <= notify.MAX
    shown = text.count("question from @writer")
    assert shown >= 5 and "Waiting for you: 30\n- question from @writer: 0 q" in text
    assert f"- {30 - shown} more in the app" in text and text.count("- 5 more in the app") == 2


# ── once a day, until it is delivered ────────────────────────────────────────
def test_next_at():
    at = lambda *t: time.mktime((2026, 12, *t, 0, 0, 0, -1))  # noqa: E731
    assert next_at("08:00", at(19, 7, 59)) == at(19, 8, 0)
    assert next_at("08:00", at(19, 8, 0)) == at(20, 8, 0)
    assert next_at("08:00", at(31, 9, 0)) == at(32, 8, 0)                 # into January


def test_it_goes_out_at_its_time_and_not_after_an_interval(tmp_path):
    now = [time.mktime((2026, 12, 19, 22, 0, 0, 0, 0, -1))]
    s = Scheduler([Job("digest", DAY, lambda: None, at="08:00")], str(tmp_path / "s.json"), clock=lambda: now[0])
    assert len(s.tick()) == 1                                              # a new install: right away
    now[0] += 9.9 * 3600
    assert s.tick() == []
    now[0] += 0.2 * 3600
    assert len(s.tick()) == 1 and s.tick() == []
    s.run_soon("digest")
    assert len(s.tick()) == 1


def test_an_undelivered_digest_loses_nothing(project, monkeypatch, pushed):
    log(project, ("@writer", False, "OSError: down"))
    job = next(j for j in load_prompt_jobs(project) if j.name == "digest")
    with monkeypatch.context() as m:
        m.setattr(notify, "send", lambda *a, **k: 0)
        with pytest.raises(RuntimeError, match="no phone service"):
            job.fn()
    job.fn()
    assert "OSError: down" in pushed[0][1]
    inbox.Mailbox(project.home, "writer", lambda: project.agents()[0]).send("you", "look")
    job.fn()
    job.fn()                                                               # a failure is told once, a message until read
    assert [("OSError" in t, "message from @writer: look" in t) for _, t in pushed] == [(True, False), (False, True), (False, True)]
    inbox.mark_read(project.home, "you", [m["id"] for m in inbox.unread(project.home, "you")])
    job.fn()
    assert len(pushed) == 3                                                # nothing to say: no message


# ── in the app and in Telegram ───────────────────────────────────────────────
def test_the_app_also_shows_open_approvals(project):
    gw = Gateway(project)
    gw._pending["p1"] = Pending("p1", "20261219-080000-abcd", time.monotonic() + 60, {"tool": "bash", "arguments": {}})
    log(project, ("@writer", True, "done: wrote a page"))
    d = gw.digest()
    assert [(a["tool"], a["session"]) for a in d["approvals"]] == [("bash", "20261219-080000-abcd")]
    assert d["done"][0]["said"] == "wrote a page"


def test_telegram_digest_command(project, monkeypatch):
    from harness.gateway.telegram import TelegramBridge
    b, said = TelegramBridge(Gateway(project), "T", "42"), []
    monkeypatch.setattr(b, "say", said.append)
    b.handle("/digest")
    log(project, ("@writer", True, "done: wrote a page"))
    b.handle("/digest")
    assert said == ["nothing in the last 24 hours", "Done\n- @writer, 1 run: wrote a page"]


def test_no_tool_can_rewrite_when_the_last_digest_went_out(project):
    assert os.path.join(project.home, "digest.json") in project.own_data()
    assert project.gate().check("write_file", {"path": os.path.join(project.home, "digest.json")}) == "never"
