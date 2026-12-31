"""Drive the installed CLI entry point over pipes. Only the model is scripted."""
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from harness.sessions import Session

SCRIPT = """
import os
import runpy
import time
from pathlib import Path
from harness import acp
from harness.models import Registry, Response, ToolCall

class Script:
    def activate(self):
        print("model ready")
        os.write(1, b"native log")

    def stream(self, messages, on_delta):
        return Response("chat only", [ToolCall("write_file", dict(path="note", content="bad"))])

    def complete(self, messages, tools, on_delta=None):
        if messages[-1]["role"] == "user":
            task = messages[-1]["content"]
            write = ToolCall("write_file", dict(path="note", content="one"))
            if task == "pause":
                on_delta("waiting")
                deadline = time.monotonic() + 5
                while not Path("continue").exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                return Response(tool_calls=[ToolCall("edit_file", dict(path="other", old_string="a", new_string="b"))])
            calls = {
                "write": [write],
                "never": [ToolCall("write_file", dict(path="AGENTS.md", content="bad"))],
                "plan": [ToolCall("todo_write", dict(items=[dict(text="Read", status="done"),
                                                           dict(text="Edit", status="in_progress")]))],
                "edit": [ToolCall("edit_file", dict(path="note", old_string="one", new_string="two"))],
                "batch": [write, ToolCall("edit_file", dict(path="other", old_string="a", new_string="b"))],
                "connector": [ToolCall("find_tools", {"from":"demo", "need":"read_file"})],
                "ask": [ToolCall("write_file", dict(path="wild[1]", content="one"))],
            }.get(task)
            if calls:
                return Response(tool_calls=calls)
            if task == "history":
                return Response("|".join(m["content"] for m in messages if m["role"] == "user"))
        on_delta("hi ")
        on_delta(chr(9749))
        return Response("hi " + chr(9749))

def client(self, name=None):
    model = Script()
    model.cfg = self.get(name)
    return model

Registry.client = client
acp.APPROVAL_SECONDS = 1
runpy.run_module("harness", run_name="__main__")
"""


class Editor:
    def __init__(self, process, cwd):
        self.process, self.cwd = process, cwd
        self.lines = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()
        self.init = self.request("initialize", protocolVersion=99)["result"]
        self.new = self.request("session/new", cwd=str(cwd), mcpServers=[])["result"]
        self.sid = self.new["sessionId"]

    def read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, **fields):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **fields}).encode() + b"\n")
        self.process.stdin.flush()

    def receive(self):
        line = self.lines.get(timeout=12)
        assert line is not None
        msg = json.loads(line)
        assert msg["jsonrpc"] == "2.0"
        return msg

    def request(self, method, **params):
        self.send(id=1, method=method, params=params)
        self.updates = []
        return self.until_reply()

    def until_reply(self):
        while (msg := self.receive()).get("method") == "session/update":
            assert msg["params"]["sessionId"] == self.sid
            self.updates.append(msg["params"]["update"])
        return msg

    def prompt(self, text):
        return self.request("session/prompt", sessionId=self.sid, prompt=[dict(type="text", text=text)])

    def answer(self, question, option):
        assert question["method"] == "session/request_permission"
        self.send(id=question["id"], result=dict(outcome=dict(outcome="selected", optionId=option)))
        return self.until_reply()


@pytest.fixture
def editor(temp_home, tmp_path):
    temp_home.mkdir(exist_ok=True)
    (temp_home / "models.yaml").write_text("default: test\nmodels:\n  test: {provider: openai, model: test, base_url: 'http://unused'}")
    (temp_home / "DELEGATION.md").write_text("## Do\n- read_file: **\n- edit_file: **\n- todo_write: **\n- find_tools: **\n"
                                            "## Ask\n## Never\n")
    cwd = tmp_path / "work"
    cwd.mkdir()
    env = dict(os.environ, VAULTONE_CARD=str(temp_home), PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    with subprocess.Popen([sys.executable, "-c", SCRIPT, "acp"], env=env, cwd=tmp_path, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as process:
        try:
            yield Editor(process, cwd)
        finally:
            process.stdin.close()
            try:
                assert process.wait(timeout=12) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                raise


def test_negotiation(editor):
    assert editor.init["protocolVersion"] == 1
    caps = editor.init["agentCapabilities"]
    assert caps["loadSession"] and caps["mcpCapabilities"] == {"http": True, "sse": False}
    assert editor.new["modes"]["currentModeId"] == "agent"


def test_streamed_once_and_stdout_is_only_protocol(editor):
    assert editor.prompt("hello")["result"] == {"stopReason": "end_turn"}
    assert [u["content"]["text"] for u in editor.updates] == ["hi ", "\u2615"]


def test_edit_in_editor_folder(editor):
    path = editor.cwd / "note"
    path.write_bytes(b"one\r\n")
    assert editor.prompt("edit")["result"]["stopReason"] == "end_turn"
    start, end = editor.updates[:2]
    assert start["sessionUpdate"] == "tool_call" and start["kind"] == "edit" and "note" in start["title"]
    assert start["status"] == "in_progress" and start["locations"] == [{"path": str(path)}]
    assert end["toolCallId"] == start["toolCallId"] and end["status"] == "completed"
    assert end["content"] == [dict(type="diff", path=str(path), oldText="one\r\n", newText="two\r\n")]
    assert path.read_bytes() == b"two\r\n"


def test_plan(editor):
    editor.prompt("plan")
    assert editor.updates[2] == dict(sessionUpdate="plan", entries=[
        dict(content="Read", priority="medium", status="completed"),
        dict(content="Edit", priority="medium", status="in_progress")])


def test_allow_once_asks_again(editor):
    q = editor.prompt("write")
    assert q["params"]["toolCall"]["toolCallId"] == editor.updates[0]["toolCallId"]
    editor.answer(q, "allow_once")
    assert (editor.cwd / "note").read_text() == "one"
    assert editor.prompt("write")["method"] == "session/request_permission"


def test_always_uses_the_gate(editor):
    q = editor.prompt("write")
    assert "allow_always" in [o["kind"] for o in q["params"]["options"]]
    editor.answer(q, "allow_always")
    assert editor.prompt("write")["result"]["stopReason"] == "end_turn"
    assert editor.updates[1]["status"] == "completed"


def test_stricter_ask_stands(editor, temp_home):
    (temp_home / "DELEGATION.md").write_text("## Ask\n- write_file: **\n")
    q = editor.prompt("write")
    assert [o["kind"] for o in q["params"]["options"]] == ["allow_once", "reject_once"]


def test_no_always_for_a_pattern(editor):
    q = editor.prompt("ask")
    assert [o["kind"] for o in q["params"]["options"]] == ["allow_once", "reject_once"]
    editor.answer(q, "allow_always")
    assert not (editor.cwd / "wild[1]").exists()


def test_timeout_denies(editor):
    assert editor.prompt("write")["method"] == "session/request_permission"
    assert editor.until_reply()["result"]["stopReason"] == "refusal"
    assert not (editor.cwd / "note").exists()


def test_permission_error_denies(editor):
    q = editor.prompt("write")
    editor.send(id=q["id"], error={"code": -32603, "message": "closed"})
    assert editor.until_reply()["result"]["stopReason"] == "refusal"
    assert not (editor.cwd / "note").exists()


def test_reject(editor):
    assert editor.answer(editor.prompt("write"), "reject_once")["result"]["stopReason"] == "refusal"
    assert not (editor.cwd / "note").exists()


def test_never_does_not_ask(editor):
    assert editor.prompt("never")["result"]["stopReason"] == "refusal"
    assert editor.updates[1]["status"] == "failed"
    assert not (editor.cwd / "AGENTS.md").exists()


def test_cancel_interrupts_permission_and_skips_next_call(editor):
    path = editor.cwd / "other"
    path.write_text("a")
    q = editor.prompt("batch")
    assert q["method"] == "session/request_permission"
    editor.send(method="session/cancel", params=dict(sessionId=editor.sid))
    assert editor.until_reply()["result"] == {"stopReason": "cancelled"}
    assert path.read_text() == "a" and not (editor.cwd / "note").exists()
    assert editor.prompt("next")["result"]["stopReason"] == "end_turn"


def test_eof_denies(editor):
    assert editor.prompt("write")["method"] == "session/request_permission"
    editor.process.stdin.close()
    assert editor.process.wait(timeout=8) == 0
    assert not (editor.cwd / "note").exists()


def test_load_replays_then_continues_in_chat_mode(editor):
    editor.prompt("plan")
    editor.request("session/set_mode", sessionId=editor.sid, modeId="chat")
    result = editor.request("session/load", sessionId=editor.sid, cwd=str(editor.cwd), mcpServers=[])
    assert result["result"]["modes"]["currentModeId"] == "chat"
    assert [u["sessionUpdate"] for u in editor.updates] == [
        "user_message_chunk", "tool_call", "tool_call_update", "plan", "agent_message_chunk"]
    editor.prompt("write")
    assert editor.updates[0]["content"]["text"] == "chat only" and not (editor.cwd / "note").exists()
    editor.request("session/set_mode", sessionId=editor.sid, modeId="agent")
    editor.prompt("history")
    assert editor.updates[0]["content"]["text"] == "plan|write|history"


def test_load_is_bound_to_workspace(editor):
    assert "error" in editor.request("session/load", sessionId=editor.sid, cwd=str(editor.cwd.parent), mcpServers=[])


def test_replay_keeps_compacted_messages_but_drops_rewound_ones(tmp_path):
    s = Session.create(str(tmp_path), "test", "system")
    for text in ("first", "second"):
        s._write(dict(type="message", message=dict(role="user", content=text)))
    s._write(dict(type="snapshot", messages=[], reason="compact"))
    history = []
    Session.resume(str(tmp_path), s.id, "", history=history)
    assert [m["content"] for m in history[:2]] == ["first", "second"]
    s._write(dict(type="snapshot", messages=[], points=[], reason="rewound"))
    Session.resume(str(tmp_path), s.id, "", history=history)
    assert not history


def test_editor_connector_is_session_local(editor, temp_home):
    server = dict(name="demo", command=sys.executable, args=["-m", "harness", "mcp"], env=[])
    orig = editor.sid
    editor.sid = editor.request("session/new", cwd=str(editor.cwd), mcpServers=[server])["result"]["sessionId"]
    editor.prompt("connector")
    assert "mcp__demo__read_file" in editor.updates[1]["content"][0]["content"]["text"]
    editor.sid = orig
    editor.prompt("connector")
    assert editor.updates[1]["status"] == "failed"
    assert not (temp_home / "mcp.json").exists()


def test_prompt_resource_links_are_passed_without_fetching(editor):
    blocks = [dict(type="text", text="history"), dict(type="resource_link", name="ref", uri="file:///example")]
    editor.request("session/prompt", sessionId=editor.sid, prompt=blocks)
    editor.prompt("history")
    assert "file:///example" in editor.updates[0]["content"]["text"]


def test_bad_input_does_not_end_session(editor):
    editor.process.stdin.write(b"{bad\n")
    editor.process.stdin.flush()
    assert editor.receive()["error"]["code"] == -32700
    assert editor.request("session/unknown")["error"]["code"] == -32601
    assert editor.request("session/new", cwd=".", mcpServers=[])["error"]["code"] == -32602
    assert editor.prompt("hello")["result"]["stopReason"] == "end_turn"


def test_no_old_file_disclosed_when_read_is_forbidden(editor, temp_home):
    (temp_home / "DELEGATION.md").write_text("## Do\n- write_file: **\n## Never\n- read_file: **\n")
    (editor.cwd / "note").write_text("unreadable")
    editor.prompt("write")
    assert editor.updates[1]["status"] == "completed"
    assert "unreadable" not in str(editor.updates)


def test_cancel_during_model_step_prevents_tool_execution(editor):
    path = editor.cwd / "other"
    path.write_text("a")
    editor.send(id=1, method="session/prompt", params=dict(sessionId=editor.sid, prompt=[dict(type="text", text="pause")]))
    assert editor.receive()["params"]["update"]["content"]["text"] == "waiting"
    editor.send(method="session/cancel", params=dict(sessionId=editor.sid))
    # A parse error comes from the reader immediately, so we know it has seen the cancellation.
    editor.process.stdin.write(b"{bad\n")
    editor.process.stdin.flush()
    assert editor.receive()["error"]["code"] == -32700
    (editor.cwd.parent / "continue").touch()
    assert editor.receive()["result"]["stopReason"] == "cancelled"
    assert path.read_text() == "a"
