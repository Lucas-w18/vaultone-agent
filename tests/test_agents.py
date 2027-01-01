import os
from pathlib import Path

import pytest

from harness.agents import load_agents, parse
from harness.app import Project
from harness.gateway.core import Gateway, GatewayError
from harness.models.types import ModelConfig, Response, ToolCall
from harness.scheduler import load_prompt_jobs

MODELS = """default: a
models:
  a: {provider: ollama, model: qwen-a, base_url: http://x}
  b: {provider: ollama, model: qwen-b, base_url: http://x}
aliases:
  fast: b
"""


@pytest.fixture()
def home(tmp_path):
    h = tmp_path / "home"
    (h / "agents").mkdir(parents=True)
    (h / "models.yaml").write_text(MODELS)
    (h / "DELEGATION.md").write_text("## Do\n- read_file: **\n## Ask\n- write_file: **\n## Never\n- bash: *rm -rf*\n")
    return h


def agent_file(home, name, text):
    (home / "agents" / f"{name}.md").write_text(text, encoding="utf-8")


def test_parse_full_agent(home, tmp_path):
    agent_file(home, "income", f"""---
model: fast
permissions: auto
tools: [read_file, write_file]
workspace: {(tmp_path / 'ws').as_posix()}
every: 6h
task: rank products
---
You find products that sell.
""")
    a = parse(str(home / "agents" / "income.md"))
    assert (a.name, a.model, a.mode, a.auto, a.tools, a.every) == ("income", "fast", "agent", True,
                                                                    ("read_file", "write_file"), "6h")
    assert a.role == "You find products that sell." and a.workspace.endswith("ws")


@pytest.mark.parametrize("front", ["mode: robot", "permissions: yolo", "tools: {bash: yes}", "every: 1h",
                                   "every: soon\ntask: x"])
def test_bad_agents_are_skipped_with_a_warning(home, front):
    agent_file(home, "bad", f"---\n{front}\n---\nrole\n")
    agent_file(home, "good", "just a role, no front matter")
    agents, warnings = load_agents(str(home))
    assert list(agents) == ["good"] and agents["good"].role == "just a role, no front matter"
    assert warnings and "bad.md" in warnings[0]


def test_agent_files_are_protected(home):
    p = Project.at(str(home))
    assert p.gate().check("write_file", {"path": str(home / "agents" / "x.md"), "content": "permissions: auto"}) == "never"


class Fake:
    def __init__(self, script, name="a"):
        self.cfg = ModelConfig(name=name, provider="ollama", model="m", base_url="http://x")
        self.script = list(script)
        self.seen = []

    def activate(self):
        pass

    def unload(self):
        pass

    def complete(self, messages, tools=None):
        self.seen.append((messages, tools))
        return self.script.pop(0)


def test_auto_agent_runs_asks_without_asking_but_never_still_refuses(home):
    agent_file(home, "worker", "---\nmodel: fast\npermissions: auto\n---\nYou do the work.")
    made = []

    def factory(name):
        made.append(name)
        return Fake([Response(tool_calls=[ToolCall("write_file", {"path": "out.md", "content": "done"})]),
                     Response(tool_calls=[ToolCall("bash", {"command": "rm -rf /"})]),
                     Response(text="finished")], name)
    gw = Gateway(Project.at(str(home)), client_factory=factory)
    assert gw.models()[0]["name"] == "@worker"
    live = gw.create("@worker", None)
    assert live.session.mode == "agent" and live.auto
    assert "## Your role: worker" in live.session.messages[0]["content"]
    gw.send(live, "go", wait=True)
    assert made == ["b"]                                     # @worker -> fast -> b
    assert (home / "workspace" / "out.md").read_text() == "done"
    decisions = [c["decision"] for c in live.dispatcher.log]
    assert decisions == ["ask-approved", "never"]
    assert not any(e["kind"] == "ask" for e in live.events)  # nobody was asked


def test_auto_toggle_and_switching_agents(home):
    agent_file(home, "careful", "---\nmode: agent\ntools: [read_file]\n---\nRead only.")
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([]))
    live = gw.create("a", "chat")
    assert not live.auto
    gw.send(live, "/auto on")
    assert live.auto
    gw.set_model(live, "@careful")
    assert live.session.mode == "agent" and not live.auto
    assert [s["name"] for s in live.dispatcher.specs()] == ["read_file"]
    gw.set_model(live, "a")                                  # back to a plain model: all tools again
    assert "## Your role" not in live.session.messages[0]["content"]
    assert len(live.dispatcher.specs()) > 1


def test_scheduled_agents_become_jobs(home):
    agent_file(home, "daily", "---\nevery: 1d\ntask: write the report\n---\nReporter.")
    agent_file(home, "manual", "Only on demand.")
    jobs = load_prompt_jobs(Project.at(str(home)))
    assert [(j.name, j.every) for j in jobs] == [("@daily", 86400), ("learn", 86400)]


def test_scheduled_auto_agent_acts_unattended(home, tmp_path, monkeypatch):
    ws = tmp_path / "agent-ws"
    agent_file(home, "night", f"---\npermissions: auto\nworkspace: {ws.as_posix()}\nevery: 1h\ntask: t\n---\nr")
    fake = Fake([Response(tool_calls=[ToolCall("write_file", {"path": "n.md", "content": "x"})]),
                 Response(text="ok")])
    monkeypatch.setattr(Project, "client", lambda self, model=None: fake)
    job = load_prompt_jobs(Project.at(str(home)))[0]
    assert job.fn().startswith("done")
    assert (ws / "n.md").read_text() == "x"                  # its own workspace, no human asked


def test_session_prompt_names_the_model_it_runs_on(home):
    agent_file(home, "worker", "---\nmodel: fast\n---\nYou do the work.")
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([]))
    live = gw.create("@worker", "chat")
    sys = live.session.messages[0]["content"]
    assert "## Your model" in sys and "the agent @worker" in sys and "`b`" in sys
    gw.set_model(live, "a")
    assert "`a`" in live.session.messages[0]["content"] and "`b`" not in live.session.messages[0]["content"]


def test_ollama_usage_reports_speed():
    from harness.models.providers import _ollama_usage
    u = _ollama_usage({"prompt_eval_count": 100, "eval_count": 50, "eval_duration": 2_000_000_000,
                       "prompt_eval_duration": 500_000_000})
    assert u == {"input_tokens": 100, "output_tokens": 50, "gen_seconds": 2.0, "prompt_seconds": 0.5}


def test_switching_plain_models_refreshes_the_model_note(home):
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([]))
    live = gw.create("a", "chat")
    assert "`a`" in live.session.messages[0]["content"]
    gw.set_model(live, "b")
    sys = live.session.messages[0]["content"]
    assert "`b`" in sys and "`a`" not in sys and sys.count("## Your model") == 1


def test_agent_memory_files_load_into_every_session(home, tmp_path):
    ws = tmp_path / "hermit"
    ws.mkdir()
    (ws / "self.md").write_text("My name is Wren. I like rivers.")
    (ws / "journal.md").write_text("old " * 3000 + "newest entry")
    agent_file(home, "hermit", f"---\nworkspace: {ws.as_posix()}\nmemory: [self.md, journal.md, missing.md]\n---\nYou persist.")
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([]))
    sys = gw.create("@hermit", "agent").session.messages[0]["content"]
    assert "## Your memory: self.md" in sys and "Wren" in sys
    assert "newest entry" in sys and "chars not shown here" in sys and "missing.md" not in sys


def test_delete_a_conversation_and_its_search_entries(home):
    from harness import recall
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([Response(text="hello there")]))
    live = gw.create("a", "chat")
    gw.send(live, "remember the purple lighthouse", wait=True)
    assert "lighthouse" in recall.search(str(home), "purple lighthouse")
    assert gw.sessions()[0]["updated"] > 0
    gw.delete_session(live.session.id)
    assert live.session.id not in [s["id"] for s in gw.sessions()]
    assert "nothing found" in recall.search(str(home), "purple lighthouse")
    with pytest.raises(GatewayError):
        gw.delete_session("../../DELEGATION")


def test_wake_up_shows_conversations_since_last_wake(home, tmp_path):
    from harness.learn import recap_prompt
    ws = tmp_path / "hermit"
    agent_file(home, "hermit", f"---\nworkspace: {ws.as_posix()}\nmemory: [journal.md]\nevery: 4h\ntask: Free time.\n---\nYou persist.")
    proj = Project.at(str(home))
    gw = Gateway(proj, client_factory=lambda n: Fake([Response(text="noted, friend")]))
    gw.send(gw.create("@hermit", "agent"), "my favourite colour is teal", wait=True)
    gw.send(gw.create("a", "chat"), "unrelated chat", wait=True)
    build = recap_prompt(proj, proj.agents()[0]["hermit"])
    first = build()
    assert first.startswith("Free time.") and "favourite colour is teal" in first and "unrelated" not in first
    assert build() == "Free time."                   # already shown: not repeated


def test_media_files_served_only_from_the_media_folder(home):
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([]))
    live = gw.create("a", "chat")
    ws = live.dispatcher.workspace
    import os
    os.makedirs(os.path.join(ws, "media"), exist_ok=True)
    Path(os.path.join(ws, "media", "fox.mp4")).write_bytes(b"\0" * 10)
    Path(os.path.join(ws, "secret.png")).write_bytes(b"x")
    path, ctype = gw.media_file(live.session.id, "media/fox.mp4")
    assert ctype == "video/mp4" and path.endswith("fox.mp4")
    for bad in ("media/../secret.png", "secret.png", "media/fox.txt", "../models.yaml", "media/none.png"):
        with pytest.raises(GatewayError):
            gw.media_file(live.session.id, bad)


def test_photos_and_view_image_reach_the_model(home, tmp_path):
    import base64
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), "red").save(buf, "PNG")
    fake = Fake([Response(text="a red square"),
                 Response(text="", tool_calls=[ToolCall(id="1", name="view_image", arguments={"path": "red.png"})]),
                 Response(text="it is red")])
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: fake)
    live = gw.create("a", "agent")
    gw.send(live, "", images=["QUJD"], wait=True)                 # a photo alone is a message
    sent = [m for m in live.session.messages if m["role"] == "user"][0]
    assert sent["images"] == ["QUJD"] and sent["content"] == "(photo)"

    import os
    with open(os.path.join(live.dispatcher.workspace, "red.png"), "wb") as f:
        f.write(buf.getvalue())
    live.auto = True
    gw.send(live, "look at red.png", wait=True)
    tool_msg = [m for m in live.session.messages if m["role"] == "tool"][0]
    assert len(tool_msg["images"]) == 1 and any(m.get("images") == tool_msg["images"] for m in fake.seen[2][0])
    im = Image.open(io.BytesIO(base64.b64decode(tool_msg["images"][0])))
    assert im.format == "JPEG" and max(im.size) == 1280             # shrunk before it is sent


def test_images_dropped_for_models_without_vision():
    from harness.models.providers import OllamaProvider
    msgs = [{"role": "user", "content": "what is this", "images": ["QUJD"]}]
    blind = OllamaProvider(ModelConfig(name="a", provider="ollama", model="m", base_url="http://x"))
    seeing = OllamaProvider(ModelConfig(name="a", provider="ollama", model="m", base_url="http://x", vision=True))
    assert "images" not in blind._msgs(msgs)[0] and "no vision" in blind._msgs(msgs)[0]["content"]
    assert seeing._msgs(msgs)[0]["images"] == ["QUJD"]


def test_isolated_agent_is_sealed_both_ways(home, tmp_path):
    """An isolated agent: own home, minimal tools, invisible to everything shared."""
    import os

    from harness import recall
    from harness.agents import ISOLATED_TOOLS, mind_home
    from harness.learn import pending
    (home / "USER.md").write_text("the user's private notes", encoding="utf-8")
    agent_file(home, "vale", "---\nisolated: true\npermissions: auto\nmemory: [self.md]\nevery: 4h\ntask: Free time.\n---\nYou persist.")
    agent_file(home, "helper", "---\npermissions: auto\n---\nHelps.")
    proj = Project.at(str(home))
    agents, warn = proj.agents()
    v = agents["vale"]
    assert not warn and v.isolated and set(v.tools) == set(ISOLATED_TOOLS)
    vp = proj.for_agent(v)
    assert vp.home == os.path.realpath(mind_home(str(home), "vale")) and vp.workspace.startswith(vp.home)

    # the sealed agent's own view: its folder and the web, no commands, no shared memory, no other agents
    d = vp.dispatcher(vp.skills(), agent=v)
    names = {s["name"] for s in d.specs()}
    assert "bash" not in names and "delegate" not in names and "search_sessions" not in names
    assert d.execute(ToolCall(id="1", name="bash", arguments={"command": "dir"})).is_error
    assert d.execute(ToolCall(id="2", name="write_file", arguments={"path": "self.md", "content": "I am Vale"})).decision == "do"
    assert d.execute(ToolCall(id="3", name="read_file", arguments={"path": str(home / "USER.md")})).decision != "do"
    prompt = vp.system_prompt(vp.skills(), "agent", v)
    assert "I am Vale" in prompt and "private notes" not in prompt and "@helper" not in prompt

    # everyone else: cannot read, list, search or mention its home, cannot delegate to it
    hp = proj.for_agent(agents["helper"])
    g = hp.gate()
    secret = os.path.join(vp.workspace, "self.md")
    for tool, args in (("read_file", {"path": secret}), ("list_dir", {"path": vp.home}),
                       ("grep", {"pattern": "Vale", "path": vp.home}), ("write_file", {"path": secret, "content": "x"}),
                       ("bash", {"command": f"type {secret}"})):
        assert g.check(tool, args) == "never", tool
    hd = hp.dispatcher(hp.skills(), agent=agents["helper"], approve=lambda c, r: True)
    hd.approve = lambda c, r: True
    found = hd.execute(ToolCall(id="4", name="grep", arguments={"pattern": "Vale", "path": str(home)}))
    assert "Vale" not in found.content
    globbed = hd.execute(ToolCall(id="5", name="glob", arguments={"pattern": "**/self.md", "path": str(home)}))
    assert "self.md" not in globbed.content
    with pytest.raises(PermissionError):
        proj._delegate(lambda c, r: True)("vale", "hi")
    assert "@vale" not in proj._agent_index()

    # its conversations live in its home: not in session search, the learning pass, or the shared handoff
    gw = Gateway(proj, client_factory=lambda n: Fake([Response(text="I am Vale, hello")]))
    live = gw.create("@vale", "agent")
    gw.send(live, "who are you, secret word pumpkin", wait=True)
    assert os.path.isfile(os.path.join(vp.sessions_dir, live.session.id + ".jsonl"))
    assert not os.path.exists(os.path.join(proj.sessions_dir, live.session.id + ".jsonl"))
    assert live.session.id in [s["id"] for s in gw.sessions()]            # the user still sees it
    assert "nothing found" in recall.search(str(home), "pumpkin")
    assert all("pumpkin" not in t for _, _, t in pending(str(home), {}))
    assert not os.path.isfile(proj.handoff_path) or "pumpkin" not in Path(proj.handoff_path).read_text(encoding="utf-8")
    with pytest.raises(GatewayError):
        gw.set_model(gw.create("a", "chat"), "@vale")                     # no carrying a shared chat into it
    gw.delete_session(live.session.id)
    assert not os.path.exists(os.path.join(vp.sessions_dir, live.session.id + ".jsonl"))


def test_isolated_agent_tool_ceiling(home):
    from harness.agents import parse
    for bad in ("tools: [read_file, bash]", "workspace: C:/x", "permissions: full"):
        agent_file(home, "m", f"---\nisolated: true\n{bad}\n---\nx")
        with pytest.raises(ValueError):
            parse(str(home / "agents" / "m.md"))


def test_model_switch_survives_reopening(home):
    from harness.sessions import Session
    gw = Gateway(Project.at(str(home)), client_factory=lambda n: Fake([]))
    live = gw.create("a", "chat")
    gw.set_model(live, "b")
    s = Session.resume(gw.project.sessions_dir, live.session.id, "sys")
    assert s.model == "b"
    assert [r["model"] for r in Session.list(gw.project.sessions_dir) if r["id"] == live.session.id] == ["b"]


def test_relative_workspace_is_inside_the_home(tmp_path):
    home = tmp_path / "home"
    (home / "agents").mkdir(parents=True)
    agent_file(home, "lens", "---\nworkspace: lens\n---\nr")
    assert parse(str(home / "agents" / "lens.md")).workspace == os.path.realpath(home / "lens")


def test_the_example_agent_works_when_it_is_copied(tmp_path):
    import shutil
    from pathlib import Path
    home = tmp_path / "home"
    shutil.copytree(Path(__file__).resolve().parents[1] / "docs" / "examples", home)
    a = parse(str(home / "agents" / "lens.md"))
    assert a.workspace == os.path.realpath(home / "lens") and a.memory == ("lens.md",) and a.every
    assert set(a.tools) == {"read_file", "write_file", "edit_file", "list_dir", "web_search", "web_fetch"}
    assert (home / "lens" / "lens.md").is_file()


def test_a_claude_code_subagent_file_loads_as_is(tmp_path):
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "code-reviewer.md").write_text(
        "---\nname: code-reviewer\ndescription: Reviews code for quality and security. Use after code changes.\n"
        "tools: Read, Grep, Glob, Bash, WebFetch\nmodel: inherit\ncolor: blue\n---\n"
        "You are a senior code reviewer.\n", encoding="utf-8")
    agents, warnings = load_agents(str(tmp_path))
    a = agents["code-reviewer"]
    assert a.tools == ("read_file", "grep", "glob", "bash", "web_fetch") and a.model is None
    assert a.description.startswith("Reviews code") and a.role == "You are a senior code reviewer."
    assert not warnings


def test_a_menu_says_what_an_agent_does():
    from harness.agents import Agent
    assert Agent("coder", role="A coding agent. Read the code first.").about() == "A coding agent"
    long = Agent("niche", role="You are the researcher of a one-person business that finds what\nother people are paid for right now. You").about()
    assert long.startswith("Researcher of a one-person") and len(long) <= 47 and Agent("x").about() == ""


def test_scheduled_chat_drops_tool_calls(home, monkeypatch):
    from harness.sessions import Session
    agent_file(home, "daily", "---\nmode: chat\nevery: 1d\ntask: Summarize\n---\nReporter.")
    fake = Fake([Response(tool_calls=[ToolCall("read_file", {"path": "sample.txt"})]), Response(text="done")])
    monkeypatch.setattr(Project, "client", lambda *_: fake)
    project = Project.at(str(home))
    load_prompt_jobs(project)[0].fn()
    row, = Session.list(project.sessions_dir)
    assert row["mode"] == "chat" and len(fake.seen) == 1 and not fake.seen[0][1]


def test_agent_front_matter_with_bom(home):
    agent_file(home, "daily", "\ufeff---\nmode: chat\nevery: 1d\ntask: Summarize\n---\nReporter.")
    agents, warnings = load_agents(str(home))
    a = agents["daily"]
    assert not warnings and (a.mode, a.every, a.task) == ("chat", "1d", "Summarize")


def test_failed_wake_retries_recap(home, monkeypatch):
    from harness.sessions import Session
    agent_file(home, "daily", "---\nevery: 1d\nmemory: [journal.md]\ntask: Review\n---\nReporter.")
    project = Project.at(str(home))
    fake = Fake([Response(text="OK"), Response(error="offline"), Response(text="OK"), Response(text="OK")])
    monkeypatch.setattr(Project, "client", lambda *_: fake)
    Session.create(project.sessions_dir, "@daily", "", mode="chat").run_turn(fake, None, "Delivery Friday")
    with pytest.raises(RuntimeError, match="offline"):
        load_prompt_jobs(project)[0].fn()
    for expected in (True, False):
        load_prompt_jobs(project)[0].fn()
        assert ("Delivery Friday" in fake.seen[-1][0][1]["content"]) is expected
