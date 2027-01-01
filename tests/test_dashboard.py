"""The phone dashboard: agents, their runs/memory/files/media, run-now, and
that editing an agent on the phone never drops what the form doesn't show."""
import json
import os
from pathlib import Path

import pytest

from harness.gateway import agent_editor, dashboard
from harness.scheduler import Job, Scheduler
from tests.test_gateway import project, server  # noqa: F401  (fixtures)


def _agent(home, name, text):
    d = home / "agents"
    d.mkdir(exist_ok=True)
    (d / f"{name}.md").write_text(text, encoding="utf-8")


INCOME = """---
model: m
mode: agent
permissions: auto
tools: [read_file, write_file, web_search, web_fetch, browse, generate_image, make_ad]
workspace: {ws}
memory: [income/STATE.md]
every: 6h
task: Work shift.
---
You are the income agent.
"""

SEALED = """---
mode: agent
permissions: auto
isolated: true
memory: [self.md]
every: 4h
task: Free time.
---
A sealed agent.
"""


def test_editing_on_the_phone_keeps_what_the_form_does_not_show(project, tmp_path):
    reg = project.registry()
    model = next(iter(reg.models))
    _agent(Path(project.home), "income",
           INCOME.format(ws=str(tmp_path).replace("\\", "/")).replace("model: m", f"model: {model}"))
    _agent(Path(project.home), "hermit", SEALED)
    agents, warn = project.agents()
    assert not warn
    for name in ("income", "hermit"):
        v = agent_editor.view(agents[name])
        form = {**v, "original": name, "every": v["every"]}          # the phone sends back what it was shown
        agent_editor.save(project, reg, form)
    agents, warn = project.agents()
    assert not warn
    inc, hermit = agents["income"], agents["hermit"]
    assert inc.memory == ("income/STATE.md",) and inc.every == "6h" and "make_ad" in inc.tools
    assert hermit.isolated and hermit.memory == ("self.md",) and hermit.every == "4h"     # still sealed


def test_media_items_read_sidecars_and_pair_posters(tmp_path):
    m = tmp_path / "media"
    m.mkdir()
    (m / "a-ad.mp4").write_bytes(b"x" * 10)
    (m / "a-ad.jpg").write_bytes(b"j")
    (m / "a-ad.json").write_text(json.dumps({"tool": "make_ad", "lines": ["hook"]}), encoding="utf-8")
    (m / "b.png").write_bytes(b"p")
    os.utime(m / "b.png", (1, 1))
    items = dashboard.media_items(str(tmp_path))
    assert [i["file"] for i in items] == ["a-ad.mp4", "b.png"]          # the poster is not its own item
    assert items[0]["poster"] == "a-ad.jpg" and items[0]["meta"]["lines"] == ["hook"] and items[1]["meta"] == {}
    with pytest.raises(dashboard.NotFound):
        dashboard.media_path(str(tmp_path), "../secret.png")


def test_media_limit_keeps_older_hooks_but_skips_unshown_sidecars(tmp_path, monkeypatch):
    m = tmp_path / "media"
    m.mkdir()
    for ts, name in enumerate(("a", "b", "a-hook2"), 100):
        clip = m / f"{name}.mp4"
        clip.touch()
        os.utime(clip, (ts, ts))
        (m / f"{name}.json").write_text(json.dumps({"hook": name}))
    expected = dashboard.media_items(str(tmp_path))
    reads, read = [], Path.read_text

    def record(path, **kw):
        reads.append(path.name)
        return read(path, **kw)
    monkeypatch.setattr(Path, "read_text", record)
    assert dashboard.media_items(str(tmp_path), 1) == expected[:1]
    assert [v["hook"] for v in expected[0]["versions"]] == ["a", "a-hook2"]
    assert sorted(reads) == ["a-hook2.json", "a.json"]


def test_files_never_leave_the_workspace_or_show_secrets(tmp_path):
    (tmp_path / "notes.md").write_text("hello", encoding="utf-8")
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    (tmp_path.parent / "outside.txt").write_text("no", encoding="utf-8")
    assert dashboard.read_text(str(tmp_path), "notes.md")["text"] == "hello"
    assert all(not f["path"].startswith(".env") for f in dashboard.recent_files(str(tmp_path)))
    with pytest.raises(PermissionError):
        dashboard.read_text(str(tmp_path), ".env")
    with pytest.raises(dashboard.NotFound):
        dashboard.read_text(str(tmp_path), "../outside.txt")
    with pytest.raises(dashboard.NotFound):
        dashboard.write_text(str(tmp_path), "../outside.txt", "x")
    dashboard.write_text(str(tmp_path), "income/STATE.md", "new")
    assert (tmp_path / "income" / "STATE.md").read_text(encoding="utf-8") == "new"


def test_dashboard_endpoints_and_run_now(server, tmp_path, monkeypatch):
    home = server.gw.project.home
    model = next(iter(server.gw.registry.models))
    ws = tmp_path / "ws"
    (ws / "income").mkdir(parents=True)
    (ws / "income" / "STATE.md").write_text("pipeline", encoding="utf-8")
    (ws / "media").mkdir()
    (ws / "media" / "x.png").write_bytes(b"\x89PNG")
    _agent(Path(home), "income",
           INCOME.format(ws=str(ws).replace("\\", "/")).replace("model: m", f"model: {model}"))
    with open(os.path.join(home, "schedule_log.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": "2026-12-11T01:10:49", "job": "@income", "ok": True, "seconds": 220,
                            "result": "done: wrote 9 products"}) + "\n")
    ran = []
    sch = Scheduler([Job("@income", 21600, lambda: ran.append(1))], os.path.join(home, "s.json"))
    server.gw.scheduler = sch

    d = json.loads(server.authed("GET", "/api/contacts").body)
    inc = next(a for a in d["contacts"] if a["who"] == "@income")
    assert inc["line"] == inc["run"]["text"] == "wrote 9 products" and inc["run"]["ok"] and inc["next"] is not None
    a = json.loads(server.authed("GET", "/api/agents/income").body)
    assert a["memory"][0]["text"] == "pipeline" and a["runs"][0]["ok"] and a["media_items"][0]["file"] == "x.png"
    r = server.authed("GET", "/api/agents/income/media/x.png")
    assert r.status == 200 and r.body == b"\x89PNG"
    assert server.authed("GET", "/api/agents/income/media/..%2F..%2Fsecret.png").status == 404
    assert server.authed("GET", "/api/agents/nobody").status == 404
    f = server.authed("POST", "/api/agents/income/file", {"path": "income/STATE.md", "text": "edited"})
    assert f.status == 200 and (ws / "income" / "STATE.md").read_text(encoding="utf-8") == "edited"
    assert server.authed("POST", "/api/agents/income/file", {"path": ".env", "text": "x"}).status == 403
    assert server.req("GET", "/api/contacts").status == 401                         # login required

    assert server.authed("POST", "/api/agents/income/run", {}).status == 200
    assert sch.next_run(sch.jobs[0]) == 0.0 and sch.tick() and ran == [1]           # due now, and it runs
    assert server.authed("POST", "/api/agents/nobody/run", {}).status == 404
    s = json.loads(server.authed("GET", "/api/system").body)
    assert "disk" in s and s["jobs"][0]["name"] == "@income"
    assert s["paused"] is None and s["using"] is None
    monkeypatch.setattr("harness.gateway.core.Gateway._empty_gpu", lambda self: None)     # not this PC's real models
    assert json.loads(server.authed("POST", "/api/gpu/pause", {"on": True}).body)["paused"]
    assert json.loads(server.authed("POST", "/api/gpu/pause", {"on": False}).body)["paused"] is None
    m = json.loads(server.authed("GET", "/api/media").body)
    assert any(i["file"] == "x.png" and i["agent"] == "income" for i in m["items"])


def test_contacts_skip_a_broken_run(server, temp_home):
    (temp_home / "schedule_log.jsonl").write_text('null\n{"job":"@income","ts":"today"}\n')
    assert server.authed("GET", "/api/contacts").status == 200
    assert len(dashboard.runs(str(temp_home))) == 1


def test_hook_versions_of_one_ad_are_one_card(tmp_path):
    import json as _json

    from harness.gateway.dashboard import media_items
    m = tmp_path / "media"
    m.mkdir()
    for k, suf in enumerate(("", "-hook2", "-hook3")):
        base = m / f"20261211-1-raincoat-ad{suf}"
        base.with_suffix(".mp4").write_bytes(b"v")
        base.with_suffix(".jpg").write_bytes(b"j")
        base.with_suffix(".json").write_text(_json.dumps({"lines": [f"hook {k + 1}", "rest"]}))
    (m / "other.png").write_bytes(b"p")
    items = media_items(str(tmp_path))
    ads = [i for i in items if i["kind"] == "video"]
    assert len(ads) == 1 and ads[0]["file"] == "20261211-1-raincoat-ad.mp4"
    assert [v["hook"] for v in ads[0]["versions"]] == ["hook 1", "hook 2", "hook 3"]
    assert any(i["file"] == "other.png" for i in items)


def test_the_system_page_names_the_model_llama_cpp_has_loaded(tmp_path, monkeypatch):
    import httpx

    from harness.gateway import dashboard

    def get(_, url):
        if ":8080/v1/models" not in url:
            raise httpx.ConnectError("off")
        return httpx.Response(200, json={"data": [{"id": "muse", "status": {"value": "loaded"}},
                                                  {"id": "qwen", "status": {"value": "unloaded"}}]})
    monkeypatch.setattr(httpx.Client, "get", get)
    s = dashboard.system(str(tmp_path), llama=["http://h:8080"])
    assert s["engine"] and s["loaded_models"] == [{"name": "muse"}] and not s["comfyui"]


def test_a_video_without_a_cover_gets_one_when_it_is_asked_for(tmp_path, monkeypatch):
    m = tmp_path / "media"
    m.mkdir()
    (m / "film.mp4").write_bytes(b"x")
    (m / "own.mp4").write_bytes(b"x")
    (m / "own.jpg").write_bytes(b"mine")
    made = []
    monkeypatch.setattr(dashboard.subprocess, "run", lambda cmd, **k: (made.append(cmd), Path(cmd[-1]).write_bytes(b"jpg")))
    assert {i["file"]: i["poster"] for i in dashboard.media_items(str(tmp_path))} == {"film.mp4": "film.jpg", "own.mp4": "own.jpg"}
    for name in ("film.jpg", "film.jpg", "own.jpg", "../film.jpg", "nothing.jpg"):
        dashboard.cover(str(tmp_path), name, "ffmpeg")
    assert len(made) == 1 and (m / "film.jpg").read_bytes() == b"jpg" and (m / "own.jpg").read_bytes() == b"mine" and len(list(m.iterdir())) == 4


def test_gallery_preserves_custom_tools(project):
    from tests.test_gateway import make_gw
    _agent(Path(project.home), "reader", "---\ntools: [read_file]\n---\nRead.")
    gw, _ = make_gw(project, [])
    detail = gw.agent_detail("reader")
    assert detail["media"] is False and detail["media_items"] == []
    saved = gw.save_agent(dict(detail, original="reader", role="Read carefully."))
    assert saved["tools"] == ["read_file"]


def test_isolated_edit_validates_before_replacing(project, monkeypatch):
    _agent(Path(project.home), "hermit", SEALED)
    reg = project.registry()
    form = dict(agent_editor.view(project.agents()[0]["hermit"]), original="hermit", web=False)
    a = agent_editor.save(project, reg, form)
    assert a.isolated and "web_fetch" not in a.tools and "read_file" in a.tools
    before = Path(a.path).read_bytes()
    monkeypatch.setattr(agent_editor, "_keep_hidden", lambda front, old: front.update(isolated=True, tools=["bash"]))
    with pytest.raises(agent_editor.FormError):
        agent_editor.save(project, reg, dict(form, role="Invalid"))
    assert Path(a.path).read_bytes() == before


def test_role_edit_preserves_description(project):
    _agent(Path(project.home), "reader", "---\ndescription: Reads receipts\n---\nRead.")
    form = agent_editor.view(project.agents()[0]["reader"])
    saved = agent_editor.save(project, project.registry(), dict(form, original="reader", role="Read carefully."))
    assert saved.description == "Reads receipts"


def test_system_runs_exact_job(server):
    from tests.test_gateway import _phone
    names = ["report", "@report", "nightly"]
    jobs = [Job(name, 3600, lambda: None) for name in names]
    server.gw.scheduler = Scheduler(jobs, os.path.join(server.gw.project.home, "jobs.json"))
    calls = _phone("""
      showRules=watchGpu=setTimeout=toast=()=>{}; gpuCard=modelsCard=()=>node("div");
      const calls=[];
      api=async(m,path,body)=>{
        if(m==="POST") calls.push([path,body||{}]);
        return {jobs:input.names.map(name=>({name,every:3600})),runs:[]};
      };
      await loadSystem();
      const card=$("system-page").children.find(x=>x.children[0]?.textContent==="Schedule");
      for(const row of card.children.slice(1)) row.children[2].onclick({stopPropagation(){}});
      return calls;
    """, names=names)
    assert [json.loads(server.authed("POST", path, body).body)["job"] for path, body in calls] == names
