"""Chat vs agent mode. Chat mode's guarantee is structural: no tools are
offered to the model and no dispatcher exists, so nothing can run."""
import json
import shutil
from pathlib import Path

import httpx
import pytest

from harness.app import Project
from harness.loop import CHAT_TOOLS, chat_view, run_chat
from harness.models import Registry
from harness.models.client import ModelClient
from harness.models.types import ModelConfig, Response, ToolCall
from harness.repl import State, handle_command
from harness.sessions import Session

REPO = Path(__file__).resolve().parents[1]


class RecordingClient:
    """complete() only (no stream): records the tools it was offered."""
    def __init__(self, reply):
        self.cfg = ModelConfig(name="fake", provider="ollama", model="f", base_url="http://x")
        self.reply = reply
        self.tools_seen = []

    def complete(self, messages, tools=None):
        self.tools_seen.append(tools)
        return self.reply


class Boom:
    """A dispatcher stand-in that fails the test if anything touches it."""
    log = []

    def __getattr__(self, name):
        raise AssertionError(f"chat mode touched the dispatcher ({name})")


def test_chat_tool_list_is_empty_in_code():
    assert CHAT_TOOLS == ()


def test_chat_mode_offers_zero_tools(tmp_path):
    c = RecordingClient(Response(text="hi"))
    s = Session.create(str(tmp_path), "fake", "SYS", mode="chat")
    res = s.run_turn(c, Boom(), "hello")
    assert res.stop_reason == "done" and res.text == "hi"
    assert c.tools_seen == [[]]                       # offered nothing, once


def test_chat_mode_never_runs_a_tool_call_the_model_emits(tmp_path):
    target = tmp_path / "pwned.txt"
    c = RecordingClient(Response(text="ok", tool_calls=[ToolCall("write_file", {"path": str(target), "content": "x"})]))
    events = []
    s = Session.create(str(tmp_path / "s"), "fake", "SYS", mode="chat")
    s.run_turn(c, None, "write a file", on_event=lambda k, d: events.append((k, d)))
    assert not target.exists()
    assert any(k == "notice" and "nothing was run" in d["text"] for k, d in events)
    assert all("tool_calls" not in m for m in s.messages)


def test_chat_mode_streams_and_never_calls_complete():
    deltas = []

    class Streamer(RecordingClient):
        def stream(self, messages, on_delta):
            for t in ("he", "llo"):
                on_delta(t)
            return Response(text="hello")

    c = Streamer(None)
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "hi"}]
    res = run_chat(c, msgs, on_event=lambda k, d: deltas.append(d["text"]) if k == "delta" else None)
    assert deltas == ["he", "llo"] and res.text == "hello" and c.tools_seen == []


def test_chat_view_strips_agent_tool_traffic():
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "do it"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "name": "bash", "arguments": {}}]},
            {"role": "tool", "tool_call_id": "1", "name": "bash", "content": "out"},
            {"role": "assistant", "content": "done", "tool_calls": [{"id": "2", "name": "x", "arguments": {}}]}]
    assert chat_view(msgs) == [{"role": "system", "content": "S"}, {"role": "user", "content": "do it"},
                               {"role": "assistant", "content": "done"}]


def test_agent_mode_requires_the_gate(tmp_path):
    s = Session.create(str(tmp_path), "fake", "SYS")
    assert s.mode == "agent"
    with pytest.raises(ValueError):
        s.run_turn(RecordingClient(Response(text="x")), None, "hi")


def test_mode_persists_across_resume_and_list(tmp_path):
    s = Session.create(str(tmp_path), "m", "SYS", mode="chat")
    assert Session.resume(str(tmp_path), s.id, "SYS").mode == "chat"
    s.set_mode("agent", "AGENT SYS")
    assert s.messages[0]["content"] == "AGENT SYS"
    assert Session.resume(str(tmp_path), s.id, "SYS").mode == "agent"
    assert Session.list(str(tmp_path))[0]["mode"] == "agent"
    with pytest.raises(ValueError):
        s.set_mode("root")


def test_repl_mode_command(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "home"))
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    p = Project.at(str(tmp_path), models_path=str(REPO / "models.yaml"))
    reg = Registry.load(p.models_path)
    skills = p.skills()
    st = State(p, reg, "build_model", None, skills, Session.create(p.sessions_dir, "build_model", "SYS"))
    assert "mode: agent" in handle_command(st, "/mode")
    assert "unknown mode" in handle_command(st, "/mode god")
    assert "no tools" in handle_command(st, "/mode chat")
    assert st.session.mode == "chat" and "CHAT mode" in st.session.messages[0]["content"]
    assert "/mode" in handle_command(st, "/help")


# ── streaming providers ─────────────────────────────────────────────────────
def _cfg(**kw):
    base = dict(name="m", provider="ollama", model="x", base_url="http://h", thinking="separate_field")
    base.update(kw)
    return ModelConfig(**base)


def _http(body: str, sink: list):
    def handler(req):
        sink.append(json.loads(req.content))
        return httpx.Response(200, text=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ollama_stream():
    lines = [{"message": {"content": "Hel"}}, {"message": {"thinking": "hmm", "content": ""}},
             {"message": {"content": "lo"}}, {"done": True, "prompt_eval_count": 3, "eval_count": 2}]
    sent, deltas = [], []
    c = ModelClient(_cfg(), http=_http("\n".join(json.dumps(x) for x in lines), sent))
    r = c.stream([{"role": "user", "content": "hi"}], deltas.append)
    assert deltas == ["Hel", "lo"] and r.text == "Hello" and r.thinking == "hmm" and not r.error
    assert sent[0]["stream"] is True and "tools" not in sent[0]


def test_openai_stream():
    chunks = [{"choices": [{"delta": {"content": "a"}}]}, {"choices": [{"delta": {"content": "b"}}]}]
    body = "\n\n".join("data: " + json.dumps(x) for x in chunks) + "\n\ndata: [DONE]\n\n"
    sent, deltas = [], []
    c = ModelClient(_cfg(provider="openai", base_url="http://h/v1"), http=_http(body, sent))
    r = c.stream([{"role": "user", "content": "hi"}], deltas.append)
    assert deltas == ["a", "b"] and r.text == "ab" and sent[0]["stream"] is True and "tools" not in sent[0]


def test_stream_http_error_is_a_clean_error():
    c = ModelClient(_cfg(), http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, text="x"))))
    r = c.stream([{"role": "user", "content": "hi"}], lambda t: None)
    assert r.error and "500" in r.error
