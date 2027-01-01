import json
import os

import httpx
import pytest

from harness.models import ModelClient, ModelConfig, Registry
from harness.models.parse import parse_prompted_tool_calls, split_think_tags, validate_args
from harness.models.types import ModelError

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


def test_unclosed_thinking_cannot_call_tools():
    thought = '{"name":"add","arguments":{"a":1,"b":2}}'
    reply = ollama_msg("visible<THINK>" + thought)
    c = ModelClient(cfg(thinking="think_tags", native_tools=False), http=scripted([reply], []))
    r = c.complete([{"role": "user", "content": "x"}], [ADD])
    assert not r.tool_calls and r.text == "visible" and r.thinking == thought


def test_ollama_eof_discards_calls():
    reply = dict(ollama_msg(calls=[("add", {"a": 1, "b": 2})]), done=False)
    c = ModelClient(cfg(), http=scripted([reply], []))
    r = c.complete([{"role": "user", "content": "x"}], [ADD], on_delta=lambda t: None)
    assert r.error and not r.tool_calls


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_vision_sends_images_with_media_types(provider):
    c = ModelClient(cfg(provider=provider, vision=True), http=scripted([], []))
    images = ["iVBORw0KGgo=", "/9j/4A=="]
    messages = c.provider._msgs([{"role": "user", "content": "look", "images": images}])
    if provider == "anthropic":
        _, messages = messages
    text, png, jpeg = messages[0]["content"]
    assert text == {"type": "text", "text": "look"}
    for part, mime, data in zip((png, jpeg), ("image/png", "image/jpeg"), images):
        if provider == "openai":
            assert part == {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}
        else:
            assert part == {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}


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
    assert path == "/v1/messages" and headers["x-api-key"] == "k" and body["system"][0]["text"] == "sys"
    assert "temperature" not in body and "thinking" not in body
    assert body["tools"][0]["input_schema"]["required"] == ["a", "b"]
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert [b["type"] for b in body["messages"][2]["content"]] == ["tool_result", "tool_result"]
    assert r.text == "ok" and r.thinking == "t" and r.tool_calls[0].id == "tu1"
    replay = r.assistant_message(keep_thinking=True)
    assert replay["provider_raw"][0]["type"] == "thinking"


def test_claude_reads_the_earlier_steps_from_its_cache(monkeypatch):
    monkeypatch.setenv("AK", "k")
    seen = []
    reply = {"content": [{"type": "text", "text": "ok"}],
             "usage": {"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 95}}
    c = ModelClient(cfg(provider="anthropic", base_url="https://api", api_key_env="AK"), http=scripted([reply, reply], seen))
    ask = [{"role": "system", "content": "sys"}, {"role": "user", "content": "q"}]
    r = c.complete(ask, [ADD])
    assert seen[0][1]["cache_control"] == seen[0][1]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert (r.usage["input_tokens"], r.usage["cached_tokens"]) == (1000, 900)      # the size of the context is the sum
    c.complete(ask)
    assert "cache_control" not in seen[1][1] and seen[1][1]["system"] == "sys"              # nothing would read it again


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


def test_prompted_tool_with_half_an_emoji_can_be_saved():
    reply = ollama_msg(r'{"name":"write","arguments":{"text":"hello \ud83d"}}')
    c = ModelClient(cfg(native_tools=False), http=scripted([reply], []))
    r = c.complete([{"role": "user", "content": "write"}], [{"name": "write", "parameters": {"type": "object"}}])
    json.dumps(r.assistant_message(), ensure_ascii=False).encode()
    assert r.tool_calls[0].arguments["text"] == "hello \ufffd"


def test_malformed_call_retried_then_succeeds():
    seen = []
    c = ModelClient(cfg(), http=scripted([ollama_msg(calls=[("add", {"a": "two", "b": 3})]),
                                          ollama_msg(calls=[("add", {"a": 2, "b": 3})])], seen))
    r = c.complete([{"role": "user", "content": "q"}], [ADD])
    assert r.error is None and r.attempts == 2 and r.tool_calls[0].arguments == {"a": 2, "b": 3}
    assert "must be integer" in seen[1][1]["messages"][-1]["content"]


def test_a_call_still_wrong_after_two_retries_goes_on_to_be_explained_by_the_tool():
    seen = []
    bad = ollama_msg(calls=[("nonexistent", {})])
    c = ModelClient(cfg(), http=scripted([bad, bad, bad], seen))
    r = c.complete([{"role": "user", "content": "q"}], [ADD])
    assert len(seen) == 3 and r.error is None and r.tool_calls[0].name == "nonexistent"


@pytest.mark.parametrize("body", [
    {"error": "error parsing tool call: raw='{...'"},                                     # Ollama
    {"error": {"code": 500, "message": "The model produced output that does not match "
                                       "the expected peg-native format"}},                # llama.cpp
])
def test_server_side_tool_call_parse_error_is_retried(body):
    """Ollama and llama.cpp answer HTTP 500 when the model writes a broken tool call: retry it like a bad call."""
    seen, replies = [], iter([httpx.Response(500, json=body),
                              httpx.Response(200, json=ollama_msg(calls=[("add", {"a": 2, "b": 3})]))])

    def handler(req):
        seen.append(json.loads(req.content))
        return next(replies)
    c = ModelClient(cfg(), http=httpx.Client(transport=httpx.MockTransport(handler)))
    r = c.complete([{"role": "user", "content": "q"}], [ADD])
    assert r.error is None and r.attempts == 2 and r.tool_calls[0].arguments == {"a": 2, "b": 3}
    assert "malformed and was NOT executed" in seen[1]["messages"][-1]["content"]


def test_http_error_is_clean():
    c = ModelClient(cfg(), http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom"))))
    r = c.complete([{"role": "user", "content": "q"}])
    assert r.error and "500" in r.error


# ── registry ─────────────────────────────────────────────────────────────────
def test_registry_loads_repo_models_yaml():
    import os

    from harness import REPO_DIR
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
    import os

    from harness import REPO_DIR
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
        "models:\n  build_model: {provider: llamacpp, base_url: 'http://h:8080/v1', model: qwen4-35b-uncensored}\n")
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    seen = []
    http = scripted([{"choices": [{"message": {"content": '{"ok": true}'}}]}], seen)
    monkeypatch.setattr(media, "image_b64", lambda data, side=1280: "QUJD")
    assert media.see("build_model", "check", [b"img"], http=http) == '{"ok": true}'
    assert seen[0][0] == "/v1/chat/completions" and seen[0][1]["model"] == "qwen4-35b-uncensored"
    assert seen[0][1]["chat_template_kwargs"] == {"enable_thinking": False} and seen[0][1]["max_tokens"] == 1500
    assert media.local_model("unknown-alias")["provider"] == "ollama"


def test_a_new_install_looks_at_pictures_with_the_model_it_has(tmp_path, monkeypatch):
    """Setup writes one model, named main: the studio, the checks and `vaultone clip` asked Ollama for a model nobody had."""
    from harness import engine, media, qa
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    def has(text):
        (tmp_path / "models.yaml").write_text("default: main\nmodels:\n  main: " + text)
    started, seen = [], []
    monkeypatch.setattr(engine, "ensure", started.append)
    has("{provider: llamacpp, base_url: 'http://127.0.0.1:8090/v1', model: gemma}")
    http = scripted([{"choices": [{"message": {"content": "a cat"}}]}], seen)
    assert media.see(qa.VLM, "what is it", [], http=http) == "a cat"
    assert seen[0][1]["model"] == "gemma" and started == ["http://127.0.0.1:8090/v1"]
    has("{provider: ollama, model: 'qwen:4b'}")
    assert media.local_model(qa.VLM)["model"] == "qwen:4b" and media.local_model("qwen4:35b")["model"] == "qwen4:35b"
    has("{provider: openai, base_url: 'https://openrouter.ai/api/v1', model: paid}")          # pictures of yours don't go to a service unasked
    assert media.local_model(qa.VLM)["provider"] == "ollama"


def test_vision_helper_lets_a_reasoning_model_think(tmp_path, monkeypatch):
    """Muse told not to think reasons inside its answer until the tokens run out, and QA passes what it can't read."""
    from harness import media
    (tmp_path / "models.yaml").write_text(
        "models:\n  build_model: {provider: llamacpp, base_url: 'http://h:8080/v1', model: muse, think: low}\n")
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    seen = []
    http = scripted([{"choices": [{"message": {"content": "ok", "reasoning_content": "hmm"}}]}], seen)
    assert media.see("build_model", "check", [], max_tokens=900, http=http) == "ok"
    assert seen[0][1]["chat_template_kwargs"] == {"enable_thinking": True, "reasoning_effort": "low"}
    assert seen[0][1]["max_tokens"] == 900 + media.THINK_ROOM


def test_validate_args_checks_the_items_of_a_list():
    item = {"type": "object", "properties": {"text": {"type": "string"}, "status": {"enum": ["pending", "done"]}},
            "required": ["text", "status"]}
    s = {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"]}
    assert validate_args(s, {"items": [{"text": "a", "status": "done"}]}) == []
    errs = validate_args(s, {"items": [{"text": "a", "status": "done"}, {"text": "b", "status": "completed"}, "c"]})
    assert "items[1]" in errs[0] and "completed" in errs[0] and "items[2]" in errs[1]


def test_a_server_swapping_models_is_waited_for(monkeypatch):
    from harness.models import providers
    monkeypatch.setattr(providers, "BUSY_POLL", 0)
    replies = [httpx.Response(503, text="server is shutting down"), httpx.Response(503, text="loading model"),
               httpx.Response(200, json={"choices": [{"message": {"content": "here"}}]})]
    http = httpx.Client(transport=httpx.MockTransport(lambda _r: replies.pop(0)))
    c = ModelClient(cfg(provider="openai", base_url="http://h/v1"), http=http)
    assert c.complete([{"role": "user", "content": "x"}]).text == "here"


def test_a_server_that_stays_busy_is_an_error(monkeypatch):
    from harness.models import providers
    monkeypatch.setattr(providers, "BUSY_WAIT", 0)
    monkeypatch.setattr(providers, "BUSY_POLL", 0)
    http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(503, text="busy")))
    r = ModelClient(cfg(provider="openai", base_url="http://h/v1"), http=http).complete([{"role": "user", "content": "x"}])
    assert "503" in r.error


def test_llamacpp_reads_the_vision_file_ahead_of_a_load(tmp_path):
    from harness.models.providers import LlamaCppProvider
    vision = tmp_path / "vision.gguf"
    vision.write_bytes(b"x" * 100)
    state, asked = {"value": "unloaded", "args": ["-m", "a.gguf", "--mmproj", str(vision)]}, []

    def handler(req):
        asked.append(req.url.path)
        return httpx.Response(200, json={"data": [{"id": "muse", "status": state}]})
    p = LlamaCppProvider(cfg(provider="llamacpp", base_url="http://h:8080/v1", model="muse"),
                         httpx.Client(transport=httpx.MockTransport(handler)))
    p._read_ahead()
    vision.unlink()
    p._read_ahead()                                 # gone, or on another machine: loading goes on without it
    state.update(value="loaded")
    asked.clear()
    p.activate()
    assert asked == ["/models"]                     # already loaded: nothing to read


def test_a_model_squeezed_out_of_the_gpu_is_given_room_once(monkeypatch):
    os.makedirs(os.environ["VAULTONE_HOME"], exist_ok=True)
    from harness import media
    from harness.models.providers import LlamaCppProvider
    did = []
    monkeypatch.setattr(media, "config", lambda home: {"url": "x"})
    monkeypatch.setattr(media, "close_idle", lambda cfg: did.append("closed ComfyUI"))
    monkeypatch.setattr(LlamaCppProvider, "unload", lambda self: did.append("loaded afresh"))
    monkeypatch.setattr(LlamaCppProvider, "best", {})
    monkeypatch.setattr(LlamaCppProvider, "eased", -1e9)
    p = LlamaCppProvider(cfg(provider="llamacpp", base_url="http://127.0.0.1:8080/v1", model="muse"))
    read = lambda tokens, sec: p._watch_speed({"read_tokens": tokens, "read_seconds": sec})                 # noqa: E731
    read(20000, 10)                                      # 2,000 a second: its best
    read(300, 1)                                         # too short to say anything
    read(20000, 15)                                      # slower, not squeezed
    assert did == []
    read(40000, 120)                                     # 333 a second
    read(40000, 120)                                     # not again so soon
    assert did == ["closed ComfyUI", "loaded afresh"]
    did.clear()
    monkeypatch.setattr(LlamaCppProvider, "eased", -1e9)
    p._watch_speed({"output_tokens": 200, "gen_seconds": 5})
    p._watch_speed({"output_tokens": 200, "gen_seconds": 50})
    assert did == ["closed ComfyUI", "loaded afresh"]

    did.clear()                                          # a new process knows the speed from the last one
    monkeypatch.setattr(LlamaCppProvider, "best", {})
    monkeypatch.setattr(LlamaCppProvider, "eased", -1e9)
    p._watch_speed({"output_tokens": 1000, "guessed_tokens": 900, "gen_seconds": 2.5})      # copied text: 40 a second of its own
    p._watch_speed({"output_tokens": 200, "gen_seconds": 5})
    p.pictures = True
    read(3000, 60)                                       # two pictures, read on the CPU
    assert did == []
    p.pictures = False
    read(3000, 60)
    assert did == ["closed ComfyUI", "loaded afresh"]


def test_a_call_that_times_out_gets_a_fresh_model_and_one_more_try(monkeypatch):
    from harness import media
    from harness.models.providers import LlamaCppProvider
    did, fail = [], [True]
    monkeypatch.setattr(media, "config", lambda home: {"url": "x"})
    monkeypatch.setattr(media, "after_render", lambda cfg: did.append("waited for the render"))
    monkeypatch.setattr(media, "close_idle", lambda cfg: did.append("closed ComfyUI"))
    monkeypatch.setattr(LlamaCppProvider, "unload", lambda self: did.append("loaded afresh"))
    monkeypatch.setattr(LlamaCppProvider, "eased", -1e9)

    def answer(request):
        if fail and fail.pop():
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})
    p = LlamaCppProvider(cfg(provider="llamacpp", base_url="http://127.0.0.1:8080/v1", model="muse"),
                         httpx.Client(transport=httpx.MockTransport(answer)))
    ask = [{"role": "user", "content": "hello"}]
    assert p.complete(ask, None).text == "hi"
    assert did == ["waited for the render", "closed ComfyUI", "loaded afresh"]
    fail[:] = [True, True]                               # still no answer: say so, don't go round again
    with pytest.raises(ModelError):
        p.complete(ask, None)


def test_the_effort_level_reaches_any_openai_compatible_server():
    from harness.models.providers import OpenAIProvider
    body = lambda think: OpenAIProvider(cfg(provider="openai", base_url="http://h/v1", think=think))._request([], None)[0]     # noqa: E731
    assert body("high")["reasoning_effort"] == "high" and "reasoning_effort" not in body(None) and "reasoning_effort" not in body(True)


def test_a_model_that_finds_no_room_is_loaded_once_more(monkeypatch):
    from harness import media
    from harness.models import providers
    left, did = [1], []
    monkeypatch.setattr(media, "config", lambda home: {"url": "x"})
    monkeypatch.setattr(media, "after_render", lambda cfg: None)
    monkeypatch.setattr(media, "close_idle", lambda cfg: did.append("made room"))
    monkeypatch.setattr(providers.LlamaCppProvider, "unload", lambda self: None)
    monkeypatch.setattr(providers, "LOAD_AGAIN", 0)

    def answer(request):
        if left:
            left.pop()
            return httpx.Response(500, json={"error": {"message": "model name=muse failed to load"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})
    p = providers.LlamaCppProvider(cfg(provider="llamacpp", base_url="http://127.0.0.1:8080/v1", model="muse"),
                                   httpx.Client(transport=httpx.MockTransport(answer)))
    assert p.complete([{"role": "user", "content": "x"}], None).text == "hi" and did == ["made room"]


def test_the_sampling_of_the_model_card_goes_out_with_every_request(tmp_path, monkeypatch):
    from harness import media
    from harness.models.providers import OllamaProvider, OpenAIProvider
    card = {"top_p": .95, "top_k": 64, "min_p": 0}
    body = OpenAIProvider(cfg(provider="llamacpp", base_url="http://h", sampling=card))._request([], None)[0]
    assert card.items() <= body.items()
    assert card.items() <= OllamaProvider(cfg(sampling=card))._body([], None)["options"].items()
    with pytest.raises(ValueError, match="sampling"):
        cfg(sampling="top_k 64")
    (tmp_path / "models.yaml").write_text(json.dumps({"models": {"eyes": {"provider": "llamacpp", "model": "m", "base_url": "http://h/v1", "think": "low", "sampling": card}}}))
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    seen = []
    media.see("eyes", "what is it?", [], temperature=.8, http=scripted([{"choices": [{"message": {"content": "a cup"}}]}], seen))
    assert card.items() <= seen[0][1].items() and seen[0][1]["temperature"] == .8
    monkeypatch.setattr(media, "image_b64", lambda i, side: "aW1n")
    media.see("eyes", "what is it?", [b"img"], system="You name objects.", effort="high", http=scripted([{"choices": [{"message": {"content": "a cup"}}]}], seen))
    first, second = seen[1][1]["messages"]                  # as Meta's guide has it: the job in the system message, the picture before the text
    assert first == {"role": "system", "content": "You name objects."} and [x["type"] for x in second["content"]] == ["image_url", "text"]
    assert seen[1][1]["chat_template_kwargs"]["reasoning_effort"] == "high" and seen[1][1]["max_tokens"] > 9000


@pytest.mark.parametrize("provider, whole, torn", [
    ("openai", {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}]}, 'data: {"choices": [{"delta": {"content": "hel"}}]}\n\n'),
    ("ollama", {"message": {"content": "hello"}}, '{"message": {"content": "hel"}, "done": false}\n')])
def test_an_answer_in_one_piece_is_whole_and_a_torn_one_is_not(provider, whole, torn):
    def ask(reply):
        said = []
        http = httpx.Client(transport=httpx.MockTransport(lambda r: reply))
        return ModelClient(cfg(provider=provider, base_url="http://h"), http=http).complete([{"role": "user", "content": "hi"}], None, said.append), said
    r, said = ask(httpx.Response(200, json=whole))
    assert (r.text, r.error, "".join(said)) == ("hello", None, "hello")
    assert "cut off" in ask(httpx.Response(200, text=torn))[0].error


ODD = {"openai": [[1], None, {"choices": None}, {"choices": [{"message": None}]}, {"choices": [{"message": {"content": 5}}]},
                  {"choices": [{"message": {"tool_calls": [{"id": "1"}]}}]}, {"choices": [{"message": {"tool_calls": {"a": 1}}}]}],
       "ollama": [[1], None, {"message": "hi", "done": True}, {"message": {"tool_calls": [None]}, "done": True}],
       "anthropic": [[1], {"content": "hi"}, {"content": [{"type": "tool_use", "name": "x"}]}, {"content": [{"type": "text", "text": None}]}]}


@pytest.mark.parametrize("provider, body", [(p, b) for p, bodies in ODD.items() for b in bodies])
@pytest.mark.parametrize("stream", [False, True])
def test_a_reply_in_a_strange_shape_is_an_error_in_words(monkeypatch, provider, body, stream):
    monkeypatch.setenv("ODD_KEY", "k")
    cfg = ModelConfig.from_dict("m", {"provider": provider, "model": "m", "base_url": "http://odd.test/v1", "api_key_env": "ODD_KEY"})
    client = ModelClient(cfg, http=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=json.dumps(body)))))
    assert client.complete([{"role": "user", "content": "x"}], [], (lambda _: None) if stream else None).error.startswith("m: ")


def test_text_in_parts_and_a_tool_that_takes_anything():
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "m", "base_url": "http://odd.test/v1"})
    message = {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}], "tool_calls": [{"id": "1", "function": {"name": "t", "arguments": '{"x": 1}'}}]}
    client = ModelClient(cfg, http=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": [{"message": message}]}))))
    r = client.complete([{"role": "user", "content": "x"}], [{"name": "t", "parameters": {"type": "object", "properties": {"x": True}}}])
    assert not r.error and (r.text, r.tool_calls[0].arguments) == ("ab", {"x": 1})


def test_an_empty_reply_is_not_sent_back_to_anthropic():
    from harness.models.providers import AnthropicProvider
    cfg = ModelConfig.from_dict("m", {"provider": "anthropic", "model": "m", "base_url": "http://odd.test"})
    _, sent = AnthropicProvider(cfg)._msgs([{"role": "user", "content": "a"}, {"role": "assistant", "content": ""}, {"role": "user", "content": "go on"}])
    assert sent == [{"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "go on"}]}]


@pytest.mark.parametrize("status", [None, 404])
def test_without_a_model_that_sees_the_answer_is_one_sentence(tmp_path, monkeypatch, status):
    from harness import media
    from harness.gateway.studio import plainly
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))

    def answer(request):
        if not status:
            raise httpx.ConnectError("[WinError 10061]")
        return httpx.Response(status, json={"error": "model not found"})
    with pytest.raises(httpx.HTTPError) as e:
        media.see(media.EYES, "what is it", [], http=httpx.Client(transport=httpx.MockTransport(answer)))
    assert plainly(e.value).startswith("This needs a model on this PC that can look at pictures") and "vaultone setup" in plainly(e.value)
