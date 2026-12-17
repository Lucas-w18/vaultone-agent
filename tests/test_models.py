import json

import httpx
import pytest

from harness.models import ModelClient, ModelConfig, Registry
from harness.models.parse import parse_prompted_tool_calls, split_think_tags, validate_args

ADD = {"name": "add", "description": "add", "parameters": {
    "type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
    "required": ["a", "b"], "additionalProperties": False}}


def cfg(**kw):
    base = dict(name="m", provider="ollama", model="x", base_url="http://h", native_tools=True,
                thinking="separate_field")
    base.update(kw)
    return ModelConfig(**base)


def scripted(replies, seen):
    """MockTransport that returns `replies` in order and records request bodies."""
    it = iter(replies)

    def handler(req: httpx.Request):
        seen.append((req.url.path, json.loads(req.content or b"{}"), dict(req.headers)))
        return httpx.Response(200, json=next(it))
    return httpx.Client(transport=httpx.MockTransport(handler))


def ollama_msg(content="", calls=None, thinking=""):
    m = {"role": "assistant", "content": content, "thinking": thinking}
    if calls:
        m["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
    return {"message": m, "prompt_eval_count": 1, "eval_count": 2}


# ── parsing ──────────────────────────────────────────────────────────────────
def test_think_tags():
    assert split_think_tags("<think>plan</think>Hello") == ("Hello", "plan")
    assert split_think_tags("half a thought</think> Answer") == ("Answer", "half a thought")
    assert split_think_tags("plain") == ("plain", "")


def test_prompted_parse_fenced_and_bare():
    text, calls = parse_prompted_tool_calls('Sure.\n```tool_call\n{"name":"add","arguments":{"a":1,"b":2}}\n```')
    assert text == "Sure." and calls[0].name == "add" and calls[0].arguments == {"a": 1, "b": 2}
    _, calls = parse_prompted_tool_calls('{"name": "add", "arguments": "{\\"a\\": 1, \\"b\\": 2}"}')
    assert calls[0].arguments == {"a": 1, "b": 2}
    _, calls = parse_prompted_tool_calls('```json\n{"name": "add", "arguments": {"a": 1,}\n```')
    assert calls and isinstance(calls[0].arguments, str)          # malformed kept for validation
    assert parse_prompted_tool_calls("no calls here {not json}")[1] == []


def test_validate_args():
    s = ADD["parameters"]
    assert validate_args(s, {"a": 1, "b": 2}) == []
    assert any("missing" in e for e in validate_args(s, {"a": 1}))
    assert any("must be integer" in e for e in validate_args(s, {"a": "1", "b": 2}))
    assert any("must be integer" in e for e in validate_args(s, {"a": True, "b": 2}))
    assert any("unknown argument" in e for e in validate_args(s, {"a": 1, "b": 2, "c": 3}))
    assert validate_args(s, "nope")


# ── providers ────────────────────────────────────────────────────────────────
def test_ollama_native_tools_and_thinking_dropped_from_history():
    seen = []
    c = ModelClient(cfg(think=False, temperature=0.1, context_length=1234),
                    http=scripted([ollama_msg(calls=[("add", {"a": 2, "b": 3})], thinking="hmm")], seen))
    r = c.complete([{"role": "user", "content": "hi"}], [ADD])
    assert r.tool_calls[0].arguments == {"a": 2, "b": 3} and r.thinking == "hmm"
    path, body, _ = seen[0]
    assert path == "/api/chat" and body["think"] is False and body["options"]["num_ctx"] == 1234
    assert body["tools"][0]["function"]["name"] == "add"
    msg = r.assistant_message()
    assert "thinking" not in json.dumps(msg) and msg["tool_calls"][0]["name"] == "add"


def test_ollama_string_arguments_are_parsed():
    seen = []
    c = ModelClient(cfg(), http=scripted([ollama_msg(calls=[("add", '{"a": 1, "b": 1}')])], seen))
    assert c.complete([{"role": "user", "content": "x"}], [ADD]).tool_calls[0].arguments == {"a": 1, "b": 1}


def test_think_tags_mode_strips_text():
    seen = []
    c = ModelClient(cfg(thinking="think_tags"), http=scripted([ollama_msg("<think>secret</think>Hi")], seen))
    r = c.complete([{"role": "user", "content": "x"}])
    assert r.text == "Hi" and r.thinking == "secret"


def test_openai_compatible_roundtrip(monkeypatch):
    monkeypatch.setenv("K", "sk-test")
    seen = []
    reply = {"choices": [{"message": {"content": None, "reasoning_content": "r", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "add", "arguments": '{"a":2,"b":3}'}}]}}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 4}}
    c = ModelClient(cfg(provider="openai", base_url="http://h/v1", api_key_env="K"), http=scripted([reply], seen))
    history = [{"role": "user", "content": "q"},
               {"role": "assistant", "content": "", "tool_calls": [{"id": "c0", "name": "add", "arguments": {"a": 1, "b": 1}}]},
               {"role": "tool", "tool_call_id": "c0", "name": "add", "content": "2"}]
    r = c.complete(history, [ADD])
    assert r.tool_calls[0].id == "c1" and r.tool_calls[0].arguments == {"a": 2, "b": 3} and r.thinking == "r"
    path, body, headers = seen[0]
    assert path == "/v1/chat/completions" and headers["authorization"] == "Bearer sk-test"
    assert body["messages"][1]["tool_calls"][0]["function"]["arguments"] == '{"a": 1, "b": 1}'
    assert body["messages"][2]["tool_call_id"] == "c0"


def test_anthropic_shapes(monkeypatch):
    monkeypatch.setenv("AK", "k")
    seen = []
    reply = {"content": [{"type": "thinking", "thinking": "t", "signature": "s"},
                         {"type": "text", "text": "ok"},
                         {"type": "tool_use", "id": "tu1", "name": "add", "input": {"a": 2, "b": 3}}],
             "stop_reason": "tool_use", "usage": {"input_tokens": 1, "output_tokens": 2}}
    c = ModelClient(cfg(provider="anthropic", base_url="https://api", api_key_env="AK",
                        thinking_in_history=True), http=scripted([reply], seen))
    history = [{"role": "system", "content": "sys"}, {"role": "user", "content": "q"},
               {"role": "assistant", "content": "", "tool_calls": [{"id": "tu0", "name": "add", "arguments": {"a": 1, "b": 1}}]},
               {"role": "tool", "tool_call_id": "tu0", "name": "add", "content": "2"},
               {"role": "tool", "tool_call_id": "tu9", "name": "add", "content": "3"}]
    r = c.complete(history, [ADD])
    path, body, headers = seen[0]
    assert path == "/v1/messages" and headers["x-api-key"] == "k" and body["system"] == "sys"
    assert "temperature" not in body and "thinking" not in body
    assert body["tools"][0]["input_schema"]["required"] == ["a", "b"]
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert [b["type"] for b in body["messages"][2]["content"]] == ["tool_result", "tool_result"]
    assert r.text == "ok" and r.thinking == "t" and r.tool_calls[0].id == "tu1"
    replay = r.assistant_message(keep_thinking=True)
    assert replay["provider_raw"][0]["type"] == "thinking"


def test_anthropic_missing_key_fails_cleanly(monkeypatch):
    monkeypatch.delenv("NOPE", raising=False)
    c = ModelClient(cfg(provider="anthropic", base_url="https://api", api_key_env="NOPE"))
    r = c.complete([{"role": "user", "content": "q"}])
    assert r.error and "NOPE" in r.error


# ── fallback + retries ───────────────────────────────────────────────────────
def test_prompted_fallback_same_downstream_format():
    seen = []
    c = ModelClient(cfg(native_tools=False),
                    http=scripted([ollama_msg('```tool_call\n{"name":"add","arguments":{"a":2,"b":3}}\n```')], seen))
    history = [{"role": "user", "content": "q"},
               {"role": "assistant", "content": "", "tool_calls": [{"id": "c0", "name": "add", "arguments": {"a": 1, "b": 1}}]},
               {"role": "tool", "tool_call_id": "c0", "name": "add", "content": "2"}]
    r = c.complete(history, [ADD])
    assert r.tool_calls[0].name == "add" and r.tool_calls[0].arguments == {"a": 2, "b": 3} and r.text == ""
    body = seen[0][1]
    assert "tools" not in body
    assert body["messages"][0]["role"] == "system" and '"name": "add"' in body["messages"][0]["content"]
    assert "```tool_call" in body["messages"][2]["content"]
    assert body["messages"][3]["role"] == "user" and "[tool result: add" in body["messages"][3]["content"]


def test_malformed_call_retried_then_succeeds():
    seen = []
    c = ModelClient(cfg(), http=scripted([ollama_msg(calls=[("add", {"a": "two", "b": 3})]),
                                          ollama_msg(calls=[("add", {"a": 2, "b": 3})])], seen))
    r = c.complete([{"role": "user", "content": "q"}], [ADD])
    assert r.error is None and r.attempts == 2 and r.tool_calls[0].arguments == {"a": 2, "b": 3}
    assert "must be integer" in seen[1][1]["messages"][-1]["content"]


def test_malformed_call_fails_cleanly_after_two_retries():
    seen = []
    bad = ollama_msg(calls=[("nonexistent", {})])
    c = ModelClient(cfg(), http=scripted([bad, bad, bad], seen))
    r = c.complete([{"role": "user", "content": "q"}], [ADD])
    assert len(seen) == 3 and r.tool_calls == [] and "after 3 attempts" in r.error


def test_ollama_tool_call_parse_error_is_retried():
    """Ollama returns HTTP 500 when a small model writes broken tool-call JSON: retry it like a bad call."""
    seen, replies = [], iter([httpx.Response(500, json={"error": "error parsing tool call: raw='{...'"}),
                              httpx.Response(200, json=ollama_msg(calls=[("add", {"a": 2, "b": 3})]))])

    def handler(req):
        seen.append(json.loads(req.content))
        return next(replies)
    c = ModelClient(cfg(), http=httpx.Client(transport=httpx.MockTransport(handler)))
    r = c.complete([{"role": "user", "content": "q"}], [ADD])
    assert r.error is None and r.attempts == 2 and r.tool_calls[0].arguments == {"a": 2, "b": 3}
    assert "not valid JSON" in seen[1]["messages"][-1]["content"]


def test_http_error_is_clean():
    c = ModelClient(cfg(), http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom"))))
    r = c.complete([{"role": "user", "content": "q"}])
    assert r.error and "500" in r.error


# ── registry ─────────────────────────────────────────────────────────────────
def test_registry_loads_repo_models_yaml():
    from harness import REPO_DIR
    import os
    reg = Registry.load(os.path.join(REPO_DIR, "models.yaml"))
    assert reg.get().name == "build_model"
    assert "uncensored" in reg.get("test_model").model.lower()   # an abliterated build (local tag or public one)
    assert not reg.get("anthropic_example").enabled and not reg.get("openai_example").enabled


def test_registry_rejects_unknown_keys(tmp_path):
    p = tmp_path / "m.yaml"
    p.write_text("models:\n  a: {provider: ollama, model: x, base_url: http://h, colour: red}\n")
    with pytest.raises(ValueError):
        Registry.load(str(p))


@pytest.mark.live
def test_live_smoke_build_model():
    from harness import REPO_DIR
    import os
    from harness.models import smoke
    reg = Registry.load(os.path.join(REPO_DIR, "models.yaml"))
    row = smoke.run(ModelClient(reg.get("build_model")))
    assert row["plain"] and row["tool"] and row["recovery"]


# ── think levels (Ollama `think` accepts true/false or "low"/"high"/...) ─────
def test_think_level_is_sent_to_ollama():
    seen = []
    c = ModelClient(cfg(think="low"), http=scripted([{"message": ollama_msg("ok")}], seen))
    assert not c.complete([{"role": "user", "content": "hi"}]).error
    assert seen[0][1]["think"] == "low"


def test_think_rejects_unknown_level():
    import pytest
    with pytest.raises(ValueError):
        cfg(think="ultra")
    assert cfg(think=False).think is False and cfg(think="high").think == "high"


# ── llama.cpp router: owned GGUFs without Ollama ─────────────────────────────
def test_llamacpp_sends_images_thinking_switch_and_reads_tool_calls():
    seen = []
    reply = {"choices": [{"message": {"content": "", "reasoning_content": "hm", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "add", "arguments": "{\"a\": 1, \"b\": 2}"}}]}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 3}}
    c = ModelClient(cfg(provider="llamacpp", base_url="http://h:8080/v1", model="qwen4-35b", vision=True, think=False),
                    http=scripted([reply], seen))
    r = c.complete([{"role": "user", "content": "look", "images": ["QUJD"]}], [ADD])
    path, body, _ = seen[0]
    assert path == "/v1/chat/completions" and body["model"] == "qwen4-35b"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["messages"][0]["content"][1]["image_url"]["url"] == "data:image/png;base64,QUJD"
    assert r.tool_calls[0].name == "add" and r.tool_calls[0].arguments == {"a": 1, "b": 2}


def test_llamacpp_keeps_one_model_loaded_like_ollama():
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path, json.loads(req.content or b"{}")))
        if req.url.path == "/models":
            return httpx.Response(200, json={"data": [{"id": "gpt-oss-20b", "status": {"value": "loaded"}},
                                                      {"id": "qwen4-35b", "status": {"value": "unloaded"}}]})
        return httpx.Response(200, json={"success": True})
    from harness.models.providers import LlamaCppProvider
    p = LlamaCppProvider(cfg(provider="llamacpp", base_url="http://h:8080/v1", model="qwen4-35b"),
                         httpx.Client(transport=httpx.MockTransport(handler)))
    p.activate()
    assert ("POST", "/models/unload", {"model": "gpt-oss-20b"}) in calls


def test_vision_helper_follows_the_backend_in_models_yaml(tmp_path, monkeypatch):
    from harness import media
    (tmp_path / "models.yaml").write_text(
        "models:\n  stack-agent: {provider: llamacpp, base_url: 'http://h:8080/v1', model: qwen4-35b-uncensored}\n")
    monkeypatch.setattr(media.os.path, "expanduser", lambda p: str(tmp_path) if p == "~/.vaultone" else p)
    seen = []
    http = scripted([{"choices": [{"message": {"content": '{"ok": true}'}}]}], seen)
    monkeypatch.setattr(media, "image_b64", lambda data, side=1280: "QUJD")
    assert media.see("stack-agent", "check", [b"img"], http=http) == '{"ok": true}'
    assert seen[0][0] == "/v1/chat/completions" and seen[0][1]["model"] == "qwen4-35b-uncensored"
    assert media.local_model("unknown-alias")["provider"] == "ollama"
