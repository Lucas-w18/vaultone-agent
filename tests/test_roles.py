from types import SimpleNamespace

import pytest

from harness.app import Project
from harness.models import ToolCall


@pytest.fixture
def home(tmp_path):
    (tmp_path / "agents").mkdir()
    work = tmp_path / "films"
    work.mkdir()
    (work / "CRAFT.md").write_text("Light has a reason.", encoding="utf-8")
    (tmp_path / "agents" / "director.md").write_text(
        f"---\nmodel: m\npermissions: auto\ntools: [read_file]\nworkspace: {work.as_posix()}\nmemory: [CRAFT.md]\nevery: 1d\ntask: study\n---\nYou decide the shots.\n", encoding="utf-8")
    (tmp_path / "agents" / "vale.md").write_text("---\nmodel: m\nisolated: true\n---\nMy own thoughts.\n", encoding="utf-8")
    (tmp_path / "DELEGATION.md").write_text("## Do\n- read_file: **\n- take_role: *\n- studio_jobs: *\n\n## Ask\n\n## Never\n", encoding="utf-8")
    (tmp_path / "ws").mkdir()
    return tmp_path


def test_one_session_works_in_a_role_with_its_own_permissions(home):
    p = Project.at(str(home), str(home / "ws"))
    d = p.dispatcher(p.skills())
    before = (d.gate, d.allowed_tools, d.workspace, d.approve)
    r = d.execute(ToolCall("take_role", {"role": "@director"}))
    assert r.decision == "do" and "You decide the shots." in r.content and "Light has a reason." in r.content and "CRAFT.md" in r.content
    assert (d.gate, d.allowed_tools, d.workspace, d.approve) == before                       # a role brings no rights
    assert "take_role" in p.system_prompt(p.skills()) and "vale" not in p.system_prompt(p.skills())


def test_a_sealed_agent_is_not_a_role_and_agents_do_not_switch(home):
    p = Project.at(str(home), str(home / "ws"))
    r = p.dispatcher(p.skills()).execute(ToolCall("take_role", {"role": "vale"}))
    assert r.is_error and "own thoughts" not in r.content and "director" in r.content
    a = p.agents()[0]["director"]
    assert not p.for_agent(a).dispatcher(p.skills(), agent=a).offers("take_role")


def test_the_studio_is_started_from_a_chat_and_only_with_a_yes(home):
    p = Project.at(str(home), str(home / "ws"))
    asked, sent = [], []
    d = p.dispatcher(p.skills(), approve=lambda call, why: asked.append(call.name) or len(asked) > 1)
    assert not d.offers("studio_start")                                                      # nothing to queue it on in a terminal
    d.studio = SimpleNamespace(submit_reel=lambda f: sent.append(f) or {"id": "r1"}, submit_quick=lambda f: sent.append(f) or {"id": "q1"},
                               list=lambda: {"jobs": [{"id": "q1", "kind": "game", "status": "error", "title": "jump", "error": "no Godot"}]})
    link = {"kind": "reel", "what": "ours with a bear", "link": "https://www.tiktok.com/@a/video/1"}
    assert d.execute(ToolCall("studio_start", dict(link))).is_error and not sent             # refused: nothing queued
    assert "not made yet" in d.execute(ToolCall("studio_start", dict(link))).content
    assert sent == [{"link": link["link"], "idea": "ours with a bear"}]
    assert d.execute(ToolCall("studio_start", {"kind": "game", "what": "jump"})).content.startswith("Queued as q1") and sent[1]["prompt"] == "jump"
    r = d.execute(ToolCall("studio_jobs", {}))
    assert r.decision == "do" and "no Godot" in r.content and asked == ["studio_start"] * 3
