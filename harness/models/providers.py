"""Wire adapters. Each provider turns the neutral message list + tool specs
into its own request and the reply back into a Response. No retries, no
validation, no fallback here — that is client.py's job."""
from __future__ import annotations

import json

import httpx

from .parse import split_think_tags
from .types import ModelConfig, ModelError, Response, ToolCall


def _args_dict(a):
    if isinstance(a, str):
        try:
            return json.loads(a)
        except json.JSONDecodeError:
            return a                      # leave malformed for validation
    return a


class Provider:
    def __init__(self, cfg: ModelConfig, http: httpx.Client | None = None):
        self.cfg = cfg
        self.http = http or httpx.Client(timeout=httpx.Timeout(cfg.timeout, connect=10.0))

    def complete(self, messages: list[dict], tools: list[dict] | None) -> Response:
        raise NotImplementedError

    def activate(self) -> None:
        """Make this the only loaded model, where the server can tell us."""

    def unload(self) -> None:
        pass

    def stream(self, messages: list[dict], on_delta) -> Response:
        """Tool-less completion that calls on_delta(text) as text arrives.
        Default (providers without streaming): one chunk when it is done."""
        r = self.complete(messages, None)
        if r.text and not r.error:
            on_delta(r.text)
        return r

    def _stream_lines(self, url: str, body: dict, headers: dict | None = None):
        try:
            with self.http.stream("POST", url, json=body, headers=headers or {}) as r:
                if r.status_code >= 400:
                    r.read()
                    raise ModelError(f"{self.cfg.name}: HTTP {r.status_code}: {r.text[:500]}")
                for line in r.iter_lines():
                    if line.strip():
                        yield line
        except httpx.HTTPError as e:
            raise ModelError(f"{self.cfg.name}: request failed: {e}") from e

    def _post(self, url: str, body: dict, headers: dict | None = None) -> dict:
        try:
            r = self.http.post(url, json=body, headers=headers or {})
        except httpx.HTTPError as e:
            raise ModelError(f"{self.cfg.name}: request failed: {e}") from e
        if r.status_code >= 400:
            raise ModelError(f"{self.cfg.name}: HTTP {r.status_code}: {r.text[:500]}")
        try:
            return r.json()
        except ValueError as e:
            raise ModelError(f"{self.cfg.name}: non-JSON reply: {r.text[:200]}") from e

    def _finish(self, text: str, thinking: str, calls, usage, raw=None) -> Response:
        if self.cfg.thinking == "think_tags":
            text, tagged = split_think_tags(text)
            thinking = "\n\n".join(x for x in (thinking, tagged) if x)
        elif self.cfg.thinking == "none":
            thinking = ""
        return Response(text=(text or "").strip(), tool_calls=calls, thinking=thinking or "",
                        usage=usage, raw_content=raw)


def _ollama_usage(d: dict) -> dict:
    """Token counts plus Ollama's own timings (nanoseconds) as seconds."""
    u = {"input_tokens": d.get("prompt_eval_count"), "output_tokens": d.get("eval_count")}
    if d.get("eval_duration"):
        u["gen_seconds"] = d["eval_duration"] / 1e9
    if d.get("prompt_eval_duration"):
        u["prompt_seconds"] = d["prompt_eval_duration"] / 1e9
    return u


# ── Ollama native /api/chat ─────────────────────────────────────────────────
class OllamaProvider(Provider):
    def _msgs(self, messages):
        out = []
        for m in messages:
            o = {"role": m["role"], "content": m.get("content") or ""}
            if m.get("tool_calls"):
                o["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}}
                                   for c in m["tool_calls"]]
            if m["role"] == "tool" and m.get("name"):
                o["tool_name"] = m["name"]
            if m.get("images"):
                if self.cfg.vision:
                    o["images"] = m["images"]
                else:
                    o["content"] += f"\n[{len(m['images'])} image(s) not shown: this model has no vision]"
            out.append(o)
        return out

    def _body(self, messages, tools, stream=False):
        opts = {"num_ctx": self.cfg.context_length, "num_predict": self.cfg.max_tokens}
        if self.cfg.temperature is not None:
            opts["temperature"] = self.cfg.temperature
        body = {"model": self.cfg.model, "stream": stream, "options": opts,
                "messages": self._msgs(messages)}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        if self.cfg.think is not None:
            body["think"] = self.cfg.think
        return body

    def stream(self, messages, on_delta):
        if self.cfg.thinking == "think_tags":       # would stream the <think> block as text
            return super().stream(messages, on_delta)
        text, thinking, usage = [], [], {}
        for line in self._stream_lines(f"{self.cfg.base_url}/api/chat", self._body(messages, None, True)):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("error"):
                raise ModelError(f"{self.cfg.name}: {d['error']}")
            m = d.get("message") or {}
            thinking.append(m.get("thinking") or "")
            if m.get("content"):
                text.append(m["content"])
                on_delta(m["content"])
            if d.get("done"):
                usage = _ollama_usage(d)
        return self._finish("".join(text), "".join(thinking), [], usage)

    def complete(self, messages, tools):
        d = self._post(f"{self.cfg.base_url}/api/chat", self._body(messages, tools))
        msg = d.get("message") or {}
        calls = [ToolCall(c["function"]["name"], _args_dict(c["function"].get("arguments", {})),
                          c.get("id") or ToolCall("", {}).id)
                 for c in msg.get("tool_calls") or []]
        return self._finish(msg.get("content", ""), msg.get("thinking", ""), calls, _ollama_usage(d))

    def loaded(self) -> list[str]:
        try:
            r = self.http.get(f"{self.cfg.base_url}/api/ps", timeout=10)
            return [m["name"] for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError, KeyError):
            return []

    def activate(self):
        for name in self.loaded():
            if name != self.cfg.model:
                self._unload(name)

    def unload(self):
        self._unload(self.cfg.model)

    def _unload(self, name):
        try:
            self.http.post(f"{self.cfg.base_url}/api/generate",
                           json={"model": name, "keep_alive": 0}, timeout=60)
        except httpx.HTTPError:
            pass


# ── OpenAI-compatible /v1/chat/completions ──────────────────────────────────
class OpenAIProvider(Provider):
    def _msgs(self, messages):
        out = []
        for m in messages:
            o = {"role": m["role"], "content": m.get("content") or ""}
            if m.get("tool_calls"):
                o["tool_calls"] = [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"],
                                                 "arguments": json.dumps(c["arguments"])
                                                 if not isinstance(c["arguments"], str) else c["arguments"]}}
                                   for c in m["tool_calls"]]
                if not o["content"]:
                    o["content"] = None
            if m["role"] == "tool":
                o["tool_call_id"] = m.get("tool_call_id", "")
            out.append(o)
        return out

    def _request(self, messages, tools):
        body = {"model": self.cfg.model, "messages": self._msgs(messages),
                "max_tokens": self.cfg.max_tokens}
        if self.cfg.temperature is not None:
            body["temperature"] = self.cfg.temperature
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        headers = {}
        key = self.cfg.api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return body, headers

    def stream(self, messages, on_delta):
        if self.cfg.thinking == "think_tags":
            return super().stream(messages, on_delta)
        body, headers = self._request(messages, None)
        body["stream"] = True
        text, thinking = [], []
        for line in self._stream_lines(f"{self.cfg.base_url}/chat/completions", body, headers):
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                delta = json.loads(data)["choices"][0].get("delta") or {}
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                continue
            thinking.append(delta.get("reasoning_content") or delta.get("reasoning") or "")
            if delta.get("content"):
                text.append(delta["content"])
                on_delta(delta["content"])
        return self._finish("".join(text), "".join(thinking), [], {})

    def complete(self, messages, tools):
        body, headers = self._request(messages, tools)
        d = self._post(f"{self.cfg.base_url}/chat/completions", body, headers)
        try:
            msg = d["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise ModelError(f"{self.cfg.name}: unexpected reply shape: {str(d)[:300]}") from e
        calls = [ToolCall(c["function"]["name"], _args_dict(c["function"].get("arguments") or "{}"),
                          c.get("id") or ToolCall("", {}).id)
                 for c in msg.get("tool_calls") or []]
        thinking = msg.get("reasoning_content") or msg.get("reasoning") or ""
        u = d.get("usage") or {}
        return self._finish(msg.get("content") or "", thinking, calls,
                            {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")})


    # When the OpenAI-compatible server is Ollama's /v1, keep the one-model rule.
    def _ollama(self):
        if self.cfg.base_url.endswith("/v1") and ":11434" in self.cfg.base_url:
            from dataclasses import replace
            return OllamaProvider(replace(self.cfg, base_url=self.cfg.base_url[:-3]), self.http)
        return None

    def activate(self):
        o = self._ollama()
        if o:
            o.activate()

    def unload(self):
        o = self._ollama()
        if o:
            o.unload()


# ── llama.cpp router (llama-server --models-preset): runs owned GGUFs, no Ollama ──
class LlamaCppProvider(OpenAIProvider):
    """llama-server in router mode. base_url is http://host:port/v1; the model is a
    preset name. Sends images as data URLs, turns thinking on or off per role
    (chat template switch), and keeps one model loaded like the Ollama provider."""

    def _msgs(self, messages):
        out = super()._msgs(messages)
        for o, m in zip(out, messages):
            if m.get("images"):
                if self.cfg.vision:
                    o["content"] = [{"type": "text", "text": o["content"] or ""}] + [
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + i}}
                        for i in m["images"]]
                else:
                    o["content"] = (o["content"] or "") + f"\n[{len(m['images'])} image(s) not shown: this model has no vision]"
        return out

    def _request(self, messages, tools):
        body, headers = super()._request(messages, tools)
        if self.cfg.think is not None:
            body["chat_template_kwargs"] = {"enable_thinking": self.cfg.think is not False}
            if isinstance(self.cfg.think, str):
                body["reasoning_effort"] = self.cfg.think       # gpt-oss: low | medium | high
        return body, headers

    def _root(self):
        return self.cfg.base_url[:-3] if self.cfg.base_url.endswith("/v1") else self.cfg.base_url

    def loaded(self) -> list[str]:
        try:
            d = self.http.get(f"{self._root()}/models", timeout=10).json().get("data", [])
            return [m["id"] for m in d if (m.get("status") or {}).get("value") == "loaded"]
        except (httpx.HTTPError, ValueError, KeyError, AttributeError):
            return []

    def activate(self):
        for name in self.loaded():
            if name != self.cfg.model:
                self._unload(name)

    def unload(self):
        self._unload(self.cfg.model)

    def _unload(self, name):
        try:
            self.http.post(f"{self._root()}/models/unload", json={"model": name}, timeout=60)
        except httpx.HTTPError:
            pass


# ── Anthropic Messages API ──────────────────────────────────────────────────
class AnthropicProvider(Provider):
    VERSION = "2023-06-01"

    def _msgs(self, messages):
        system_parts, out = [], []

        def push(role, blocks):
            if out and out[-1]["role"] == role:
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": role, "content": list(blocks)})

        for m in messages:
            role = m["role"]
            if role == "system":
                system_parts.append(m.get("content") or "")
            elif role == "user":
                push("user", [{"type": "text", "text": m.get("content") or ""}])
            elif role == "tool":
                push("user", [{"type": "tool_result", "tool_use_id": m.get("tool_call_id", ""),
                               "content": m.get("content") or "",
                               **({"is_error": True} if m.get("is_error") else {})}])
            elif role == "assistant":
                if m.get("provider_raw") and self.cfg.thinking_in_history:
                    push("assistant", m["provider_raw"])   # replay unchanged (thinking blocks)
                    continue
                blocks = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for c in m.get("tool_calls") or []:
                    args = c["arguments"] if isinstance(c["arguments"], dict) else {}
                    blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": args})
                push("assistant", blocks or [{"type": "text", "text": ""}])
        return "\n\n".join(p for p in system_parts if p), out

    def complete(self, messages, tools):
        key = self.cfg.api_key()
        if not key:
            raise ModelError(f"{self.cfg.name}: set {self.cfg.api_key_env} to use this model")
        system, msgs = self._msgs(messages)
        body = {"model": self.cfg.model, "max_tokens": self.cfg.max_tokens, "messages": msgs}
        if system:
            body["system"] = system
        if self.cfg.temperature is not None:
            body["temperature"] = self.cfg.temperature
        if tools:
            body["tools"] = [{"name": t["name"], "description": t.get("description", ""),
                              "input_schema": t.get("parameters") or {"type": "object", "properties": {}}}
                             for t in tools]
        d = self._post(f"{self.cfg.base_url}/v1/messages", body,
                       {"x-api-key": key, "anthropic-version": self.VERSION})
        if d.get("stop_reason") == "refusal":
            det = d.get("stop_details") or {}
            return Response(error=f"refusal ({det.get('category')}): {det.get('explanation', '')}",
                            raw_content=d.get("content"))
        text, thinking, calls = [], [], []
        for b in d.get("content") or []:
            if b.get("type") == "text":
                text.append(b.get("text", ""))
            elif b.get("type") == "thinking":
                thinking.append(b.get("thinking", ""))
            elif b.get("type") == "tool_use":
                calls.append(ToolCall(b["name"], b.get("input", {}), b["id"]))
        u = d.get("usage") or {}
        return self._finish("".join(text), "\n".join(t for t in thinking if t), calls,
                            {"input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens")},
                            raw=d.get("content"))


PROVIDER_CLASSES = {"ollama": OllamaProvider, "openai": OpenAIProvider, "llamacpp": LlamaCppProvider,
                    "anthropic": AnthropicProvider}
