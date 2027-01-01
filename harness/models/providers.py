"""Wire adapters. Each provider turns the neutral message list + tool specs
into its own request and the reply back into a Response. The only retry here is
waiting out a server that is loading a model, or a connection that broke; other retries,
validation and fallback are client.py's job."""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time

import httpx

from ..state import _atomic_write
from .parse import split_think_tags
from .types import ModelConfig, ModelError, Response, ToolCall

BUSY_WAIT = 180.0       # seconds to wait for a server that is loading or swapping a model
BUSY_POLL = 3.0
DROPPED_WAITS = (2.0, 5.0, 15.0)        # seconds before a request whose connection broke is sent again
DROPPED = (httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)
PASSING = (429, 502, 504)               # too many requests, or a gateway whose server is away for a moment


def _image_type(data: str) -> str:
    for prefix, kind in (("/9j/", "jpeg"), ("UklGR", "webp"), ("R0lGOD", "gif"), ("Qk0", "bmp")):
        if data.startswith(prefix):
            return "image/" + kind
    return "image/png"


def _args_dict(a):
    if isinstance(a, str):
        try:
            return json.loads(a)
        except json.JSONDecodeError:
            return a                      # leave malformed for validation
    return a


def _sent_args(a) -> dict:
    """Arguments as history may carry them. A call that was cut off is kept as text, and a server answers every later
    request with an error as long as it is sent back like that."""
    return a if isinstance(a, dict) else {"unreadable": str(a)[:300]}


def _whole(data):
    """Without half emojis. A reply cut in the middle of one could not be saved, and its chat never opened again."""
    text = json.dumps(data, ensure_ascii=False)
    try:
        text.encode()
        return data
    except UnicodeEncodeError:
        return json.loads(text.encode("utf-16", "surrogatepass").decode("utf-16", "replace"))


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

    def hang_up(self) -> None:
        """End what is being answered, from another thread: the line closes and the server stops."""
        old, self.http = self.http, httpx.Client(timeout=self.http.timeout)
        old.close()

    def stream(self, messages: list[dict], on_delta, tools: list[dict] | None = None) -> Response:
        """complete(), calling on_delta(text) as text arrives.
        Default (providers without streaming): one chunk when it is done."""
        r = self.complete(messages, tools)
        if r.text and not r.error:
            on_delta(r.text)
        return r

    def _advice(self, what: Exception | int) -> str:
        """What a person can do about it: the first message of somebody without a model ended in `WinError 10061` (12-30)."""
        if isinstance(what, httpx.ConnectError):
            return f"\nNothing answers at {self.cfg.base_url}. Start the program that serves the model, or run `vaultone setup` to choose another."
        if what == 404:
            return f"\nThe server at {self.cfg.base_url} does not have the model {self.cfg.model}. Get it there, or run `vaultone setup` to choose another."
        if what in (401, 403):
            return "\nThe key was refused" + (f": check {self.cfg.api_key_env}, or run `vaultone setup`." if self.cfg.api_key_env else ".")
        return ""

    def _said(self, r: httpx.Response) -> str:
        """The server's own words, without the key: some repeat the one they refuse."""
        key = self.cfg.api_key()
        return (r.text.replace(key, "***") if key else r.text)[:500]

    @staticmethod
    def _again(tries: int, e: Exception | None = None, status: int = 0) -> bool:
        """Wait, and say whether to send the request once more. A connection that broke while the server restarted
        ended runs an hour long. One that was never there is an error at once, unless it was there a moment ago."""
        passing = isinstance(e, DROPPED) or status in PASSING or (tries > 0 and isinstance(e, httpx.ConnectError))
        if not passing or tries >= len(DROPPED_WAITS):
            return False
        time.sleep(DROPPED_WAITS[tries])
        return True

    def _stream_lines(self, url: str, body: dict, headers: dict | None = None):
        deadline, tries, begun, http = time.monotonic() + BUSY_WAIT, 0, False, self.http
        while True:
            try:
                with http.stream("POST", url, json=body, headers=headers or {}) as r:
                    status = r.status_code
                    if status >= 400:
                        r.read()
                    else:
                        for line in r.iter_lines():
                            if line.strip():
                                begun = True           # part of the answer is out: it can't be asked for again
                                yield line
                        return
            except httpx.HTTPError as e:
                if not begun and self._again(tries, e):
                    tries += 1
                    continue
                raise ModelError(f"{self.cfg.name}: request failed: {e}{self._advice(e)}") from e
            if status == 503 and time.monotonic() <= deadline:
                time.sleep(BUSY_POLL)          # as in _post
            elif self._again(tries, status=status):
                tries += 1
            else:
                raise ModelError(f"{self.cfg.name}: HTTP {status}: {self._said(r)}{self._advice(status)}")

    def _post(self, url: str, body: dict, headers: dict | None = None) -> dict:
        deadline, tries, http = time.monotonic() + BUSY_WAIT, 0, self.http
        while True:
            try:
                r = http.post(url, json=body, headers=headers or {})
            except httpx.HTTPError as e:
                if self._again(tries, e):
                    tries += 1
                    continue
                raise ModelError(f"{self.cfg.name}: request failed: {e}{self._advice(e)}") from e
            if r.status_code == 503 and time.monotonic() <= deadline:
                time.sleep(BUSY_POLL)          # the server is swapping models for another program: it comes back
            elif self._again(tries, status=r.status_code):
                tries += 1
            else:
                break
        if r.status_code >= 400:
            raise ModelError(f"{self.cfg.name}: HTTP {r.status_code}: {self._said(r)}{self._advice(r.status_code)}")
        try:
            return r.json()
        except ValueError as e:
            raise ModelError(f"{self.cfg.name}: non-JSON reply: {r.text[:200]}") from e

    def _finish(self, text: str, thinking: str, calls, usage, raw=None, cut: bool = False) -> Response:
        seen = set()
        for c in calls:
            if not isinstance(c.name, str):
                c.name = ""                                    # an unknown tool: the model is told and calls again
            if not isinstance(c.id, str) or not c.id or c.id in seen:
                c.id = ToolCall("", {}).id                     # two calls under one id: each result needs its own
            seen.add(c.id)
        if self.cfg.thinking == "think_tags":
            text, tagged = split_think_tags(text, strip=False)
            thinking = "\n\n".join(x for x in (thinking, tagged) if x)
        elif self.cfg.thinking == "none":
            thinking = ""
        text, thinking, raw = _whole([text or "", thinking or "", raw])
        for c in calls:
            c.arguments = _whole(c.arguments)
        return Response(text=text.strip(), tool_calls=calls, thinking=thinking,
                        usage=usage, raw_content=raw, cut=cut, fragment=text)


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
                o["tool_calls"] = [{"function": {"name": c["name"], "arguments": _sent_args(c["arguments"])}}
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
        opts = {**self.cfg.sampling, "num_ctx": self.cfg.context_length, "num_predict": self.cfg.max_tokens}
        if self.cfg.temperature is not None:
            opts["temperature"] = self.cfg.temperature
        body = {"model": self.cfg.model, "stream": stream, "options": opts,
                "messages": self._msgs(messages)}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        if self.cfg.think is not None:
            body["think"] = self.cfg.think
        return body

    def stream(self, messages, on_delta, tools=None):
        if self.cfg.thinking == "think_tags":       # would stream the <think> block as text
            return super().stream(messages, on_delta, tools)
        text, thinking, calls, pieces = [], [], [], []
        for line in self._stream_lines(f"{self.cfg.base_url}/api/chat", self._body(messages, tools, True)):
            try:
                d = json.loads(line)
            except ValueError as e:
                raise ModelError(f"{self.cfg.name}: invalid JSON in the reply stream") from e
            if d.get("error"):
                raise ModelError(f"{self.cfg.name}: {d['error']}")
            m = d.get("message") or {}
            thinking.append(m.get("thinking") or "")
            calls += self._calls(m)
            if m.get("content"):
                text.append(m["content"])
                on_delta(m["content"])
            pieces.append(d)
            if d.get("done") is True:
                return self._finish("".join(text), "".join(thinking), calls, _ollama_usage(d),
                                    cut=d.get("done_reason") == "length")
        if len(pieces) == 1 and "message" in pieces[0] and "done" not in pieces[0]:      # a server that can't stream sent all of it at once
            return self._finish("".join(text), "".join(thinking), calls, _ollama_usage(pieces[0]))
        raise ModelError(f"{self.cfg.name}: the reply was cut off")

    def complete(self, messages, tools):
        d = self._post(f"{self.cfg.base_url}/api/chat", self._body(messages, tools))
        if d.get("error"):
            raise ModelError(f"{self.cfg.name}: {d['error']}")
        msg = d.get("message") or {}
        return self._finish(msg.get("content", ""), msg.get("thinking", ""), self._calls(msg), _ollama_usage(d),
                            cut=d.get("done_reason") == "length")

    @staticmethod
    def _calls(msg: dict) -> list[ToolCall]:
        return [ToolCall(c["function"]["name"], _args_dict(c["function"].get("arguments", {})),
                         c.get("id") or ToolCall("", {}).id)
                for c in msg.get("tool_calls") or []]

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
        with contextlib.suppress(httpx.HTTPError):
            self.http.post(f"{self.cfg.base_url}/api/generate",
                           json={"model": name, "keep_alive": 0}, timeout=60)


# ── OpenAI-compatible /v1/chat/completions ──────────────────────────────────
class OpenAIProvider(Provider):
    def _msgs(self, messages):
        out = []
        for m in messages:
            o = {"role": m["role"], "content": m.get("content") or ""}
            if m.get("tool_calls"):
                o["tool_calls"] = [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"],
                                                 "arguments": json.dumps(_sent_args(c["arguments"]))}}
                                   for c in m["tool_calls"]]
                if not o["content"]:
                    o["content"] = None
            if self.cfg.thinking_in_history and m.get("thinking"):
                o["reasoning_content"] = m["thinking"]
            if m["role"] == "tool":
                o["tool_call_id"] = m.get("tool_call_id", "")
            if m.get("images"):
                if self.cfg.vision and (m["role"] == "user" or self.cfg.provider == "llamacpp"):
                    o["content"] = [{"type": "text", "text": o["content"] or ""}] + [
                        {"type": "image_url", "image_url": {"url": f"data:{_image_type(i)};base64,{i}"}}
                        for i in m["images"]]
                elif self.cfg.provider == "llamacpp":
                    o["content"] = (o["content"] or "") + f"\n[{len(m['images'])} image(s) not shown: this model has no vision]"
            out.append(o)
        return out

    def _request(self, messages, tools):
        body = {**self.cfg.sampling, "model": self.cfg.model, "messages": self._msgs(messages),
                "max_tokens": self.cfg.max_tokens}
        if self.cfg.temperature is not None:
            body["temperature"] = self.cfg.temperature
        if isinstance(self.cfg.think, str):
            body["reasoning_effort"] = self.cfg.think
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        headers = {}
        key = self.cfg.api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return body, headers

    def stream(self, messages, on_delta, tools=None):
        if self.cfg.thinking == "think_tags":
            return super().stream(messages, on_delta, tools)
        body, headers = self._request(messages, tools)
        body.update(stream=True, stream_options={"include_usage": True})
        text, thinking, parts, usage, timings, ended, plain = [], [], {}, {}, {}, "", []
        for line in self._stream_lines(f"{self.cfg.base_url}/chat/completions", body, headers):
            if not line.startswith("data:"):
                plain.append(line)
                continue
            data = line[5:].strip()
            if not data:
                continue
            if data == "[DONE]":
                ended = ended or "stop"
                break
            try:
                d = json.loads(data)
            except ValueError as e:
                raise ModelError(f"{self.cfg.name}: invalid JSON in the reply stream") from e
            if d.get("error"):
                raise ModelError(f"{self.cfg.name}: {str(d['error'])[:500]}")
            usage, timings = d.get("usage") or usage, d.get("timings") or timings
            choice = (d.get("choices") or [{}])[0]
            ended = ended or choice.get("finish_reason") or ""
            delta = choice.get("delta") or {}
            for c in delta.get("tool_calls") or []:        # a call arrives in pieces: its name, then its arguments
                part = parts.setdefault(c.get("index", len(parts)), {"id": "", "name": "", "arguments": ""})
                part["id"] = c.get("id") or part["id"]
                f = c.get("function") or {}
                part["name"] += f.get("name") or ""
                part["arguments"] += f.get("arguments") or ""
            thinking.append(delta.get("reasoning_content") or delta.get("reasoning") or "")
            if said := self._text(delta.get("content")):
                text.append(said)
                on_delta(said)
        if not ended:
            with contextlib.suppress(ValueError):          # a server that can't stream sends the whole answer as one JSON: that is no cut (12-31)
                r = self._one_json(json.loads("\n".join(plain)))
                if r.text:
                    on_delta(r.text)
                return r
            raise ModelError(f"{self.cfg.name}: the reply was cut off")
        calls = [ToolCall(p["name"], _args_dict(p["arguments"] or "{}"), p["id"] or ToolCall("", {}).id)
                 for p in parts.values()]
        return self._finish("".join(text), "".join(thinking), calls, self._usage(usage, timings), cut=ended == "length")

    @staticmethod
    def _text(content) -> str:
        """Some servers (Mistral) send the text in parts, as requests may."""
        if isinstance(content, list):
            return "".join(p.get("text") or "" for p in content if isinstance(p, dict))
        return content or ""

    @staticmethod
    def _usage(u: dict, timings: dict | None = None) -> dict:
        """Token counts, plus how long reading and writing took when the server says so (llama.cpp does)."""
        out = {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")}
        if cached := (u.get("prompt_tokens_details") or {}).get("cached_tokens"):
            out["cached_tokens"] = cached
        if timings and timings.get("predicted_ms"):
            out.update(gen_seconds=timings["predicted_ms"] / 1000, read_seconds=(timings.get("prompt_ms") or 0) / 1000,
                       read_tokens=timings.get("prompt_n") or 0, guessed_tokens=timings.get("draft_n_accepted") or 0)
        return out

    def complete(self, messages, tools):
        body, headers = self._request(messages, tools)
        return self._one_json(self._post(f"{self.cfg.base_url}/chat/completions", body, headers))

    def _one_json(self, d: dict) -> Response:
        try:
            msg = d["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise ModelError(f"{self.cfg.name}: unexpected reply shape: {str(d)[:300]}") from e
        calls = [ToolCall(c["function"]["name"], _args_dict(c["function"].get("arguments") or "{}"),
                          c.get("id") or ToolCall("", {}).id)
                 for c in msg.get("tool_calls") or []]
        thinking = msg.get("reasoning_content") or msg.get("reasoning") or ""
        return self._finish(self._text(msg.get("content")), thinking, calls, self._usage(d.get("usage") or {}, d.get("timings")),
                            cut=d["choices"][0].get("finish_reason") == "length")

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
LOAD_AGAIN = 20         # seconds before a model that found no room is loaded once more
EASE_EVERY = 600        # seconds: a game keeps the card full however often the model is loaded again


class LlamaCppProvider(OpenAIProvider):
    """llama-server in router mode. base_url is http://host:port/v1; the model is a
    preset name. Sends images as data URLs, turns thinking on or off per role
    (chat template switch), and keeps one model loaded like the Ollama provider."""

    best: dict[str, dict[str, float]] = {}      # model -> the fastest it has read and written here, tokens a second
    eased = float("-inf")                       # when a slow model was last given room
    pictures = False                            # whether this request shows the model pictures

    def _finish(self, *args, **kw) -> Response:
        r = super()._finish(*args, **kw)
        self._watch_speed(r.usage or {})
        return r

    def _watch_speed(self, u: dict) -> None:
        """A model that something pushed partly out of the GPU still answers, at a tenth of its speed, for hours.
        Well under its own best: load it afresh. The best is kept in the home, so a run of its own knows it too."""
        file = self._best_file()
        if self.cfg.model not in self.best and file:
            with contextlib.suppress(OSError, ValueError, TypeError), open(file, encoding="utf-8") as f:
                self.best[self.cfg.model] = {k: float(v) for k, v in json.load(f).get(self.cfg.model, {}).items()}
        best, slow = self.best.setdefault(self.cfg.model, {}), False
        before = dict(best)
        for what, n, sec, least in (("read", u.get("read_tokens"), u.get("read_seconds"), 1500),
                                    # copied text is guessed and comes at five times the speed: count only what the model wrote itself
                                    ("write", (u.get("output_tokens") or 0) - (u.get("guessed_tokens") or 0), u.get("gen_seconds"), 60)):
            if n and sec and n >= least and not (what == "read" and self.pictures):      # pictures are read on the CPU
                slow = slow or n / sec < 0.45 * best.get(what, 0)
                best[what] = max(best.get(what, 0), n / sec)
        if file and any(v > 1.05 * before.get(k, 0) for k, v in best.items()):
            with contextlib.suppress(OSError, ValueError):
                known = {}
                with contextlib.suppress(OSError, ValueError), open(file, encoding="utf-8") as f:
                    known = json.load(f)
                _atomic_write(file, json.dumps({**known, self.cfg.model: {k: round(v, 1) for k, v in best.items()}}))
        if slow and time.monotonic() - LlamaCppProvider.eased >= EASE_EVERY:
            self._ease()

    def _best_file(self) -> str:
        """Speeds of this machine's own models; none is kept for a server elsewhere."""
        if httpx.URL(self.cfg.base_url).host not in ("127.0.0.1", "localhost"):
            return ""
        from ..instructions import vaultone_home
        return os.path.join(vaultone_home(), "speed.json")

    def _ease(self) -> None:
        """Close an idle ComfyUI and unload the model; the next call loads it again, whole. Closing alone is not
        enough: what was pushed out stays out, and the model went on at 40 tokens a second beside an empty GPU."""
        LlamaCppProvider.eased = time.monotonic()
        self._media("close_idle")
        self.unload()

    def _media(self, what: str) -> None:
        if httpx.URL(self.cfg.base_url).host not in ("127.0.0.1", "localhost"):
            return                              # the model has a GPU of its own
        from .. import media
        from ..instructions import vaultone_home
        if cfg := media.config(vaultone_home()):
            getattr(media, what)(cfg)

    def _whole(self, call, again=lambda: True):
        """Run a call with the GPU to itself. One that times out is the worst kind of slow: give the model room, and
        try once more unless part of the answer is already out."""
        self._media("after_render")
        self._start()
        try:
            return call()
        except ModelError as e:
            full = "failed to load" in str(e)              # something else has the GPU's memory
            if not full and not isinstance(e.__cause__, httpx.ReadTimeout):
                raise
            self._ease()
            if not again():
                raise
            if full:
                time.sleep(LOAD_AGAIN)
            return call()

    def complete(self, messages, tools):
        return self._whole(lambda: super(LlamaCppProvider, self).complete(messages, tools))

    def stream(self, messages, on_delta, tools=None):
        said = []

        def pass_on(text):
            said.append(1)
            on_delta(text)
        return self._whole(lambda: super(LlamaCppProvider, self).stream(messages, pass_on, tools), lambda: not said)

    def _msgs(self, messages):
        self.pictures = any(m.get("images") for m in messages)
        return super()._msgs(messages)

    def _request(self, messages, tools):
        body, headers = super()._request(messages, tools)
        if self.cfg.think is not None:
            body["chat_template_kwargs"] = {"enable_thinking": self.cfg.think is not False}
        return body, headers

    def _root(self):
        return self.cfg.base_url[:-3] if self.cfg.base_url.endswith("/v1") else self.cfg.base_url

    def loaded(self) -> list[str]:
        try:
            d = self.http.get(f"{self._root()}/models", timeout=10).json().get("data", [])
            return [m["id"] for m in d if (m.get("status") or {}).get("value") == "loaded"]
        except (httpx.HTTPError, ValueError, KeyError, AttributeError):
            return []

    def _start(self) -> None:
        """The server that setup made is started when it is needed; one the person runs is left alone."""
        if httpx.URL(self.cfg.base_url).host == "127.0.0.1":
            from .. import engine
            engine.ensure(self.cfg.base_url)

    def activate(self):
        self._start()
        loaded = self.loaded()
        for name in loaded:
            if name != self.cfg.model:
                self._unload(name)
        if self.cfg.model not in loaded:
            self._media("close_idle")           # one left behind takes the room this model is about to need
            threading.Thread(target=self._read_ahead, daemon=True).start()

    def _read_ahead(self) -> None:
        """Bring the model's vision file into memory while the server is still loading the weights. llama.cpp reads
        that file in small pieces: 13 s for 1.6 GB from a disk that delivers it in 2."""
        try:
            models = self.http.get(f"{self._root()}/models", timeout=10).json()["data"]
            args = next(m["status"]["args"] for m in models if m["id"] == self.cfg.model)
            with open(args[args.index("--mmproj") + 1], "rb", buffering=0) as f:
                while f.read(1 << 24):
                    pass
        except (httpx.HTTPError, OSError, LookupError, StopIteration, TypeError, ValueError):
            pass                                    # no vision file, or the server is on another machine

    def unload(self):
        self._unload(self.cfg.model)

    def _unload(self, name):
        with contextlib.suppress(httpx.HTTPError):
            self.http.post(f"{self._root()}/models/unload", json={"model": name}, timeout=60)


# ── Anthropic Messages API ──────────────────────────────────────────────────
class AnthropicProvider(Provider):
    VERSION = "2023-06-01"

    def _msgs(self, messages):
        system_parts, out = [], []

        def push(role, blocks):
            if not blocks:                       # the API refuses empty text: after one empty reply every later request failed
                return
            if out and out[-1]["role"] == role:
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": role, "content": list(blocks)})

        for m in messages:
            role = m["role"]
            if role == "system":
                system_parts.append(m.get("content") or "")
            elif role == "user":
                blocks = [{"type": "text", "text": m["content"]}] if (m.get("content") or "").strip() else []
                if self.cfg.vision and m.get("images"):
                    blocks.extend({"type": "image", "source": {"type": "base64", "media_type": _image_type(i), "data": i}}
                                  for i in m["images"])
                push("user", blocks)
            elif role == "tool":
                push("user", [{"type": "tool_result", "tool_use_id": m.get("tool_call_id", ""),
                               "content": m.get("content") or "",
                               **({"is_error": True} if m.get("is_error") else {})}])
            elif role == "assistant":
                if m.get("provider_raw") and self.cfg.thinking_in_history:
                    push("assistant", m["provider_raw"])   # replay unchanged (thinking blocks)
                    continue
                blocks = []
                if (m.get("content") or "").strip():
                    blocks.append({"type": "text", "text": m["content"]})
                for c in m.get("tool_calls") or []:
                    args = c["arguments"] if isinstance(c["arguments"], dict) else {}
                    blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": args})
                push("assistant", blocks)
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
        if tools or any(m["role"] == "assistant" for m in msgs):      # an agent or a chat: each step sends all the earlier ones again,
            body["cache_control"] = {"type": "ephemeral"}             # at full price until 12-30. A single question pays only the surcharge
            if system:                                                # its own mark: the next run begins with the same rules and tools
                body["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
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
        cached, fresh = u.get("cache_read_input_tokens") or 0, u.get("cache_creation_input_tokens") or 0
        usage = {"input_tokens": (u.get("input_tokens") or 0) + cached + fresh, "output_tokens": u.get("output_tokens")}
        return self._finish("".join(text), "\n".join(t for t in thinking if t), calls,
                            {**usage, **({"cached_tokens": cached} if cached else {})},      # `input_tokens` of theirs leaves the cache out
                            raw=d.get("content"), cut=d.get("stop_reason") == "max_tokens")


PROVIDER_CLASSES = {"ollama": OllamaProvider, "openai": OpenAIProvider, "llamacpp": LlamaCppProvider,
                    "anthropic": AnthropicProvider}
