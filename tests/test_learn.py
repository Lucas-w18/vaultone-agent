"""What VaultOne learns from its work, and the lessons it can write for training."""
import json
import os
import time

import pytest

from harness import learn, lessons
from harness.app import Project
from harness.loop import CUT_TEXT
from harness.models.types import ModelConfig, Response, ToolCall
from tests.test_loop import FakeClient


def msg(role, text, **more):
    return {"type": "message", "message": {"role": role, "content": text, **more}}


def add(home, sid, *rows, model="m", age=0):
    p = home / "sessions" / f"{sid}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r) + "\n" for r in ([{"type": "meta", "model": model}] if new else []) + list(rows))
    os.utime(p, (time.time() - age,) * 2)
    return p


WORK = [msg("tool", "x", name="grep")] * 3


def test_a_chat_that_goes_on_is_read_from_where_the_last_review_stopped(tmp_path):
    # it was read from its first line each time and cut at 12,000 characters: in a long chat nothing new was ever seen (12-31)
    add(tmp_path, "a", msg("user", "OLD " + "x" * 700), *WORK * 30, msg("assistant", "done"))
    state = {}
    while todo := learn.pending(str(tmp_path), state):
        assert len(todo[0][2]) < learn.DIGEST_CHARS + 1000
        state[todo[0][0]] = todo[0][1]
    add(tmp_path, "a", msg("user", "NEW wish"), *WORK)
    [(_, _, text)] = learn.pending(str(tmp_path), state)
    assert "NEW wish" in text and "OLD" not in text


def test_a_long_first_read_goes_on_in_pieces_and_skips_nothing(tmp_path):
    add(tmp_path, "a", *(row for i in range(60) for row in (msg("user", f"wish {i} " + "x" * 700), *WORK)))
    state, seen = {}, ""
    while todo := learn.pending(str(tmp_path), state):
        seen += todo[0][2]
        state["a"] = todo[0][1]
    assert all(f"wish {i} " in seen for i in range(60))


def test_a_line_still_being_written_waits_for_the_next_read(tmp_path):
    p = add(tmp_path, "a", msg("user", "one"), *WORK)
    with open(p, "a", encoding="utf-8") as f:
        f.write('{"type": "message", "mess')
    [(_, end, _)] = learn.pending(str(tmp_path), {})
    with open(p, "a", encoding="utf-8") as f:
        f.write('age": {"role": "user", "content": "two"}}\n')
    assert "two" in learn._digest(str(p), end)[2]


def test_a_talk_without_tools_counts_and_the_harness_is_not_the_user(tmp_path):
    add(tmp_path, "talk", msg("user", "I sell candles"), msg("assistant", "ok"), msg("user", "and hate red"))
    add(tmp_path, "cut", msg("user", "hi"), msg("assistant", "a"), msg("user", CUT_TEXT))
    [(sid, _, text)] = learn.pending(str(tmp_path), {})
    assert sid == "talk" and "candles" in text and "cut off" not in text


def test_a_review_comes_ten_minutes_after_your_chat_and_not_after_an_agents_run(tmp_path):
    now, home = time.time(), str(tmp_path)
    assert not learn.talk_ended(home, now - 3600)                          # no sessions yet
    add(tmp_path, "agent", *WORK, model="@poster", age=700)
    assert not learn.talk_ended(home, now - 3600)
    add(tmp_path, "mine", *WORK, age=60)
    assert not learn.talk_ended(home, now - 3600)                          # still talking
    assert learn.pending(home, {}, learn.SETTLED)[0][0] == "agent"
    assert learn.talk_ended(home, now - 3600, now + learn.SETTLED)
    assert not learn.talk_ended(home, now + learn.SETTLED, now + learn.SETTLED + 60)      # reviewed since: once is enough


def test_the_review_keeps_the_picture_of_you_and_the_last_version_of_it(tmp_path, monkeypatch):
    p = Project.at(str(tmp_path))
    (tmp_path / "USER.md").write_text("Likes red ads.\n", encoding="utf-8")
    add(tmp_path, "a", msg("user", "no more red ads"), *WORK, age=700)
    fc = FakeClient([Response(tool_calls=[ToolCall("memory_read", {"target": "user"})]), Response(tool_calls=[ToolCall("memory_write", {"target": "user", "action": "replace", "old_text": "Likes red ads.", "content": "No red ads."})]),
                     Response(text="No red ads any more.")])
    monkeypatch.setattr(Project, "client", lambda self, model=None: fc)
    fc.activate = lambda: None
    job = learn.learn_job(p)
    assert "reviewed 1 session(s); No red ads" in job.fn()
    assert (tmp_path / "USER.md").read_text(encoding="utf-8") == "No red ads.\n"
    assert (tmp_path / "USER.md.bak").read_text(encoding="utf-8") == "Likes red ads.\n"
    assert "of 3000 characters" in fc.seen[0][1]["content"] and "Likes red ads." in fc.seen[1][-1]["content"]
    assert job.fn() == "reviewed 0 session(s); nothing new" and not fc.script


def test_two_skills_for_one_job_become_one(tmp_path):
    home = str(tmp_path)
    learn.write_skill(home, "post-reel", "posting", "1")
    learn.write_skill(home, "reel-posting", "posting", "2")
    with pytest.raises(ValueError, match="no learned skill named nope"):
        learn.write_skill(home, "post-reel", "posting", "3", ["nope"])
    assert "takes over from reel-posting" in learn.write_skill(home, "post-reel", "posting", "both", ["reel-posting", "post-reel"])
    assert list(learn.last_used(home)) == ["post-reel"]
    assert [n.startswith("reel-posting-") for n in os.listdir(tmp_path / "learned-skills" / ".archive")] == [True]


def test_a_skill_the_review_opens_does_not_count_as_used(tmp_path):
    p = Project.at(str(tmp_path))
    learn.write_skill(str(tmp_path), "post-reel", "posting", "1")
    d = p.dispatcher(p.skills(), approve=lambda _c, _r: True)
    d.reviewing = True
    d.execute(ToolCall("load_skill", {"name": "post-reel"}))
    assert not (tmp_path / "learned-skills" / ".usage.json").exists()
    d.reviewing = False
    d.execute(ToolCall("load_skill", {"name": "post-reel"}))
    assert (tmp_path / "learned-skills" / ".usage.json").exists()


def test_lessons_hold_your_verdicts_and_nothing_a_cloud_model_wrote(tmp_path, monkeypatch):
    p = Project.at(str(tmp_path))
    talk = [msg("user", "write a hook"), msg("assistant", "Buy now!"), msg("user", CUT_TEXT), msg("assistant", "Buy it now!"),
            msg("user", "too salesy"), msg("assistant", "She waited all year."), msg("user", "yes that one"),
            {"type": "wish", "tool": "queue_post", "words": "tomorrow"}]
    add(tmp_path, "a", *talk, model="here")
    add(tmp_path, "b", *talk, model="away")
    add(tmp_path, "c", *talk, model="gone")
    add(tmp_path, "d", msg("user", "scheduled task"), *WORK, msg("assistant", "done"), model="@poster")
    reg = p.registry()
    reg.models = {"here": ModelConfig(name="here", provider="llamacpp", model="q", base_url="http://localhost:8080/v1"),
                  "away": ModelConfig(name="away", provider="anthropic", model="c", base_url="https://api.anthropic.com")}
    monkeypatch.setattr(Project, "registry", lambda self: reg)
    said = []
    assert lessons.write(p, str(tmp_path / "out.jsonl"), said.append) == 0
    rows = [json.loads(x) for x in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()]
    mine = [r for r in rows if r["session"] == "a"]
    assert [(r["answer"], r["then"]) for r in mine if r["kind"] == "reply"] == [("Buy it now!", "too salesy"), ("She waited all year.", "yes that one")]
    assert [r["wants"] for r in mine if r["kind"] == "refused"] == ["tomorrow"]
    others = [r for r in rows if r["session"] in "bc" and r["kind"] == "reply"]
    assert len(others) == 4 and all(r["answer"] is None and r["then"] for r in others)
    assert not [r for r in rows if r["session"] == "d"] and "4 answers came from a model that does not run here" in said[0]


def test_rewound_answer_is_not_judged_by_the_replacement_prompt(tmp_path):
    p = add(tmp_path, "chat", msg("user", "draft"), msg("assistant", "discarded"),
            {"type": "snapshot", "messages": [], "points": [], "reason": "rewound"},
            msg("user", "new task"), msg("assistant", "kept"), msg("user", "good"))
    assert [r["answer"] for r in lessons.of_session(str(p), lambda _: True)] == ["kept"]


def test_lesson_keeps_answering_model(tmp_path):
    for first, second in (("remote", "local"), ("local", "remote")):
        p = add(tmp_path, first, msg("user", "draft"), msg("assistant", "answer"),
                {"type": "model", "model": second}, msg("user", "shorter"), model=first)
        row, = lessons.of_session(str(p), lambda name: name == "local")
        assert (row["model"], row["answer"]) == (first, "answer" if first == "local" else None)


def test_locked_session_waits_for_next_poll(tmp_path, monkeypatch):
    add(tmp_path, "busy", age=learn.SETTLED + 10)
    with monkeypatch.context() as patch:
        def locked(path):
            raise PermissionError(path)
        patch.setattr(learn, "_model", locked)
        assert not learn.talk_ended(str(tmp_path), 0)
    assert learn.talk_ended(str(tmp_path), 0)


def test_recap_follows_agent_switches(tmp_path):
    from harness.agents import Agent
    add(tmp_path, "chat", msg("user", "train"), {"type": "model", "model": "@garden"},
        msg("user", "carrots"), {"type": "model", "model": "@travel"}, msg("assistant", "ticket"), model="@travel")
    project = Project.at(str(tmp_path))
    travel, garden = (learn.recap_prompt(project, Agent(name, task="Review"))() for name in ("travel", "garden"))
    assert "train" in travel and "ticket" in travel and "carrots" not in travel
    assert "carrots" in garden and "train" not in garden and "ticket" not in garden
