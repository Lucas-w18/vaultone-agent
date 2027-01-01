"""A real pipe and a fake ACP v1 agent, including callbacks during a prompt."""
import json
import sys
from pathlib import Path

import pytest

from harness import wall
from harness.gateway import Gateway, cloud_chat
from tests.test_cloud import turn, until
from tests.test_gateway import ev, project  # noqa: F401

AGENT = r'''
import json
import os
import sys
from pathlib import Path

def send(**message):
    print(json.dumps(dict(jsonrpc="2.0", **message)), flush=True)

def receive():
    msg = json.loads(sys.stdin.readline())
    assert msg["jsonrpc"] == "2.0"
    return msg

def reply(**result):
    send(id=msg["id"], result=result)

def update(event, **data):
    send(method="session/update", params=dict(sessionId=sid, update=dict(sessionUpdate=event, **data)))

def request(method, **data):
    send(id=8, method=method, params=dict(sessionId=sid, **data))
    result = receive()
    assert result["id"] == 8
    return result

def chunk(text):
    update("agent_message_chunk", content=dict(type="text", text=text))

assert "CUSTOM_BEARER" not in os.environ and "OPENAI_API_KEY" not in os.environ
if "--wall" in sys.argv:
    assert Path(sys.argv[2]).is_absolute() and sys.argv[3:5] == ["-I", __file__]
root = Path.cwd()
sid = "conversation:1"
(root / "started").touch()
msg = receive()
assert msg["method"] == "initialize" and msg["params"]["protocolVersion"] == 1
caps = msg["params"]["clientCapabilities"]
assert not caps.get("terminal") and caps["fs"] == dict(readTextFile=True, writeTextFile=True)
legacy = (root / "legacy").exists()
reply(protocolVersion=1, agentCapabilities=dict(loadSession=not legacy))
msg = receive()
assert msg["params"]["cwd"] == str(root) and msg["params"]["mcpServers"] == []
if msg["method"] == "session/load":
    assert not legacy and msg["params"]["sessionId"] == sid
    chunk("old replay")
    prefix = "loaded "
else:
    assert msg["method"] == "session/new"
    prefix = "new "
config = [dict(id="engine", category="model", type="select", name="Model", currentValue="x",
               options=[dict(group="a", name="A", options=[dict(value="org/y:1", name="Y")])])]
if legacy:
    reply(sessionId=sid, models=dict(availableModels=[dict(modelId="old", name="Old")]))
else:
    reply(sessionId=sid, configOptions=config)
msg = receive()
if msg["method"] == "session/set_config_option":
    assert msg["params"] == dict(configId="engine", sessionId=sid, value="org/y:1")
    reply(configOptions=config)
    prefix += "Y "
    msg = receive()
elif msg["method"] == "session/set_model":
    assert msg["params"] == dict(modelId="old", sessionId=sid)
    reply()
    prefix += "Old "
    msg = receive()
assert msg["method"] == "session/prompt" and msg["params"]["sessionId"] == sid
text = msg["params"]["prompt"][0]["text"]
if text == "die":
    sys.exit(4)
if text in ("refusal", "max_tokens", "max_turn_requests"):
    chunk("partial")
    reply(stopReason=text)
    sys.exit()
if text == "partial":
    chunk("answer so far")
    sys.exit(4)
if text == "garbage":
    print("{bad", flush=True)
    receive()
if text in ("wait", "stuck"):
    (root / "busy").touch()
    assert receive() == dict(jsonrpc="2.0", method="session/cancel", params=dict(sessionId=sid))
    (root / "cancelled").touch()
    if text == "stuck":
        receive()
    reply(stopReason="cancelled")
    sys.exit()
if text.startswith("write "):
    path = str((root / text[6:]).resolve())
    result = request("fs/write_text_file", path=path, content="a\nb\nc\n")
    text = result["error"]["message"] if "error" in result else request(
        "fs/read_text_file", path=path, line=2, limit=1)["result"]["content"]
elif text.startswith("run "):
    details = {} if text == "run forbidden" else dict(kind="execute")
    update("tool_call", toolCallId="job", title="Shell", rawInput=dict(command=text[4:]), status="pending", **details)
    choices = [dict(kind=k, optionId=str(i), name=k) for i, k in enumerate(["allow_always", "allow_once", "reject_once"])]
    result = request("session/request_permission", toolCall=dict(toolCallId="job"), options=choices)
    text = result["result"]["outcome"]["optionId"]
    update("tool_call_update", toolCallId="job", status="completed" if text=="1" else "failed",
           content=[dict(type="content", content=dict(type="text", text="result"))])
elif text == "usage":
    update("agent_thought_chunk", content=dict(type="text", text="thinking"))
    update("usage_update", used=23, size=500)
elif text == "where":
    text = "inside" if "--wall" in sys.argv else "outside"
elif text == "terminal":
    text = str(request("terminal/create", command="no")["error"]["code"])
chunk(prefix)
chunk(text)
reply(stopReason="end_turn")
'''


@pytest.fixture
def agent(project, tmp_path, monkeypatch):
    script = tmp_path / "fake agent.py"
    script.write_text(AGENT, encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    (work / "DELEGATION.md").write_text("## Never\n- bash: forbidden\n- write_file: locked\n"
                                        "## Ask\n- bash: review\n- write_file: confirm\n"
                                        "## Do\n- bash: safe\n- read_file: **\n")
    login = Path.home() / ".fake"
    login.mkdir()
    command = [sys.executable, "-I", str(script)]
    config = dict(fake=dict(name="Fake", command=command, needs=["~/.fake"]))
    (Path(project.home) / "agents.json").write_text(json.dumps(config))
    monkeypatch.setenv("CUSTOM_BEARER", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")

    def sandbox(codex, policy, home, folder):
        assert str(login) in policy["see"]
        return [*command, "--wall"]

    monkeypatch.setattr(wall, "sandbox", sandbox)
    return work


@pytest.fixture
def chat(project, agent):
    gw = Gateway(project, approval_timeout=5)
    return gw, gw.create("fake", "agent", folder=str(agent), permission="ask")


def contact(gw):
    return next(c for c in gw.contacts()["contacts"] if c["who"] == "fake")


def answer(gw, live, text, yes):
    gw.send(live, text)
    until(lambda: gw.describe(live)["pending"])
    question, = gw.describe(live)["pending"]
    gw.resolve(question["id"], yes)
    until(lambda: not live.working)
    return ev(live, "done")[-1]


def test_turn_stream_and_resume(chat, agent):
    gw, live = chat
    assert contact(gw)["brains"] == [] and not (agent / "started").exists()
    assert contact(gw)["name"] == "Fake" and contact(gw)["provider"] == "cloud"
    assert turn(gw, live, "usage") == dict(stop="done", reason="", text="new usage", usage=dict(used=23, size=500))
    assert ev(live, "delta") == [dict(text="new "), dict(text="usage")]
    assert len(ev(live, "thinking")) == 2
    assert ev(live, "assistant")[-1]["text"] == "new usage"
    assert contact(gw)["brains"] == [["org/y:1", "Y"]]
    cloud_chat.action(gw, live.session.id, "brain", {"brain": "org/y:1"})
    reopened = Gateway(gw.project)
    again = reopened.get(live.session.id)
    assert turn(reopened, again, "where")["text"] == "loaded Y inside"
    assert [m["text"] for m in reopened.transcript(again)] == ["usage", "new usage", "where", "loaded Y inside"]


def test_legacy_models_and_no_load(chat, agent):
    gw, live = chat
    (agent / "legacy").touch()
    assert turn(gw, live, "hello")["text"] == "new hello"
    assert contact(gw)["brains"] == [["old", "Old"]]
    cloud_chat.action(gw, live.session.id, "brain", {"brain": "old"})
    assert turn(gw, live, "again")["text"] == "new Old again"


def test_bad_model_never_weakens_the_sandbox(chat):
    gw, live = chat
    cloud_chat.action(gw, live.session.id, "brain", {"brain": "gone"})
    assert "Choose a model" in turn(gw, live, "hello")["reason"]
    assert not ev(live, "ask")


def test_missing_program(chat):
    gw, live = chat
    gw.apps["fake"]["command"] = ["missing-acp-test-program"]
    assert "Cannot find" in turn(gw, live, "hello")["reason"]
    assert not ev(live, "ask")


def test_client_files(chat, agent):
    gw, live = chat
    assert "denied" in answer(gw, live, "write confirm", False)["text"]
    assert not (agent / "confirm").exists()
    assert answer(gw, live, "write confirm", True)["text"] == "loaded b\n"
    cloud_chat.action(gw, live.session.id, "permission", {"permission": "full"})
    for path in ("../outside", "locked", str(Path.home() / ".fake" / "login")):
        assert turn(gw, live, "write " + path)["text"] != "loaded b\n"
        assert not (agent / path).exists()
    assert turn(gw, live, "terminal")["text"] == "loaded -32601"
    assert turn(gw, live, "write ok")["text"] == "loaded b\n"
    gw.set_mode(live, "chat")
    assert "disabled" in turn(gw, live, "write talk")["text"]
    assert not (agent / "talk").exists()


def test_edits_keeps_never_and_still_asks_for_commands(chat, agent):
    gw, live = chat
    cloud_chat.action(gw, live.session.id, "permission", {"permission": "edits"})
    assert turn(gw, live, "write confirm")["text"] == "new b\n"
    assert "Never" in turn(gw, live, "write locked")["text"]
    assert not ev(live, "ask") and not (agent / "locked").exists()
    assert answer(gw, live, "run review", True)["text"] == "loaded 1"


def test_permission_and_tool_history(chat):
    gw, live = chat
    assert turn(gw, live, "run safe")["text"] == "new 1"
    assert answer(gw, live, "run review", False)["text"] == "loaded 2"
    assert ev(live, "ask")[-1]["arguments"] == {"command": "review"}
    assert answer(gw, live, "run review", True)["text"] == "loaded 1"
    gw.set_bypass(live, True)
    assert turn(gw, live, "run forbidden")["text"] == "loaded 2"
    assert len(ev(live, "ask")) == 2 and ev(live, "notice")
    assert [e["decision"] for e in ev(live, "tool")] == ["do", "ask-denied", "ask-approved", "never"]
    assert ev(live, "tool")[0]["content"] == "result"
    other = Gateway(gw.project)
    assert other.transcript(other.get(live.session.id)) == gw.transcript(live)


@pytest.mark.parametrize("message", ["wait", "stuck"])
def test_cancel(chat, agent, message):
    gw, live = chat
    gw.send(live, message)
    until(lambda: (agent / "busy").exists())
    gw.send(live, "/stop")
    until(lambda: not live.working)
    assert (agent / "cancelled").exists()
    assert ev(live, "done")[-1]["stop"] == "stopped"


@pytest.mark.parametrize("bad,why", [("die", "exited"), ("garbage", "Invalid JSON")])
def test_broken_agent(chat, bad, why):
    gw, live = chat
    done = turn(gw, live, bad)
    assert done["stop"] == "error" and why in done["reason"]
    assert not ev(live, "ask")
    assert turn(gw, live, "again")["text"] == "loaded again"


@pytest.mark.parametrize("reason", ["refusal", "max_tokens", "max_turn_requests"])
def test_incomplete_acp_turn_is_not_done(chat, reason):
    gw, live = chat
    result = turn(gw, live, reason)
    assert result["stop"] != "done" and reason in result["reason"]
    assert result["text"] == "partial"


def test_partial_answer_survives_a_broken_pipe(chat):
    gw, live = chat
    assert turn(gw, live, "partial")["stop"] == "error"
    assert [m["text"] for m in gw.transcript(live)].count("answer so far") == 1


def test_removed_agent_can_finish_with_an_error(chat):
    gw, live = chat
    del gw.apps["fake"]
    live.cloud.tell("could not finish", "missing")


@pytest.mark.parametrize("prefix", [[], [sys.executable, "-I", "-c", "raise SystemExit(1)"]])
def test_unsandboxed_consent(chat, agent, monkeypatch, prefix):
    gw, live = chat
    monkeypatch.setattr(wall, "sandbox", lambda *_: prefix)
    gw.set_bypass(live, True)
    assert answer(gw, live, "where", False)["stop"] == "error"
    assert not (agent / "started").exists()
    assert "outside" in ev(live, "ask")[-1]["reason"]
    assert answer(gw, live, "where", True)["text"] == "new outside"
    other = Gateway(gw.project, approval_timeout=1)
    assert turn(other, other.get(live.session.id), "where")["text"] == "loaded outside"
    other.apps["fake"]["command"].append("--changed")
    assert answer(other, other.get(live.session.id), "where", False)["stop"] == "error"


def test_bad_config(project):
    config = Path(project.home) / "agents.json"
    for bad in ("{", "[]", '{"bad":null}', '{"bad":{"name":"Bad","command":"foo"}}'):
        config.write_text(bad)
        gw = Gateway(project)
        assert "agents.json" in gw.contacts()["warnings"][0] and not gw.apps
    good = dict(name="Good", command=[sys.executable])
    config.write_text(json.dumps(dict(good=good, claude=good, bad=dict(good, needs="~"))))
    gw = Gateway(project)
    assert list(gw.apps) == ["good"] and len(gw.contacts()["warnings"]) == 2


def test_an_agents_own_diff_reaches_the_card():
    from harness import acp_client
    call = acp_client.action(dict(toolCallId="1", kind="edit", title="Edit", locations=[dict(path="a")],
                                  content=[dict(type="diff", path="a", oldText=None, newText="new")]))
    assert call["arguments"] == dict(path="a", old_string="", new_string="new")


def test_an_installed_agent_joins_and_leaves_the_chats(monkeypatch, tmp_path, project):  # noqa: F811
    from harness import acp_client
    from harness.gateway import Gateway, GatewayError, cloud_chat
    monkeypatch.setattr(acp_client.shutil, "which", lambda name: name if name in ("gemini", "goose") else None)
    monkeypatch.setattr(acp_client.Path, "expanduser", lambda self: tmp_path / str(self).replace("~", "me").replace("\\", "/"))
    (tmp_path / "me/.gemini").mkdir(parents=True)
    gw = Gateway(project)
    assert cloud_chat.apps(gw) == {"found": [dict(id="gemini", name="Gemini"), dict(id="goose", name="goose")]}
    assert [a["id"] for a in cloud_chat.apps(gw, {"id": "gemini"})["found"]] == ["goose"]
    path = Path(project.home) / "agents.json"
    assert json.loads(path.read_bytes()) == {"gemini": dict(name="Gemini", command=["gemini", "--acp"], needs=["~/.gemini"])}
    assert gw.apps["gemini"]["name"] == "Gemini" and "gemini" in Gateway(project).apps and not gw.acp_warnings
    for bad in ({"id": "gemini"}, {"id": "cline"}, {"id": None}, {"id": "claude", "remove": True}, {"id": "goose", "remove": True}):
        with pytest.raises(GatewayError):
            cloud_chat.apps(gw, bad)
    cloud_chat.apps(gw, {"id": "gemini", "remove": True})
    assert "gemini" not in gw.apps and json.loads(path.read_bytes()) == {}
    path.write_text("{broken")
    with pytest.raises(GatewayError):
        cloud_chat.apps(gw, {"id": "goose"})
    assert path.read_text() == "{broken"


def test_discovery_does_not_overwrite_an_unloaded_agent(tmp_path, monkeypatch):
    from harness import acp_client
    path = tmp_path / "agents.json"
    custom = {"gemini": {"name": "Mine", "command": ["custom"], "needs": ["missing"]}}
    path.write_text(json.dumps(custom))
    monkeypatch.setattr(acp_client.shutil, "which", lambda name: name if name == "gemini" else None)
    apps = {}
    assert acp_client.register(tmp_path, apps, {}) and not apps
    with pytest.raises(ValueError):
        acp_client.change(tmp_path, apps, {}, "gemini")
    assert json.loads(path.read_text()) == custom
