"""ModelClient: the one interface the rest of the harness uses.

    client.complete(messages, tools) -> Response(text, tool_calls, thinking, error)

Adds, on top of the wire adapters:
- prompted-tools fallback for models with native_tools=false (tools described
  in the system prompt, calls parsed from JSON blocks; same Response shape);
- schema validation of every tool call, with up to 2 retries feeding the
  error back, then a clean failure (Response.error set, no tool calls).
"""
from __future__ import annotations

import contextlib
import json
import os
import time

import httpx
import yaml

from ..gpu import StepAside, breakable, chat_waits, give_way, interruptible
from .parse import parse_prompted_tool_calls, validate_calls
from .providers import PROVIDER_CLASSES, Provider
from .types import ConfigError, ModelConfig, ModelError, Response

MAX_RETRIES = 2
# HTTP 500 bodies that mean the model wrote a broken tool call: retried like a bad call
BROKEN_CALL_ERRORS = ("error parsing tool call",                 # Ollama
                      "does not match the expected peg-native format")  # llama.cpp

PROMPTED_TOOLS_TEMPLATE = """You can call tools. Available tools (JSON schema for arguments):

{tools}

To call a tool, reply with a fenced block and nothing else, exactly like:

```tool_call
{{"name": "<tool name>", "arguments": {{...}}}}
```

You may include several tool_call blocks in one reply. Tool results come back
in the next user message. When you are finished, reply in plain text with no
tool_call block."""


def _prompted_messages(messages: list[dict], tools: list[dict]) -> list[dict]:
    """Rewrite a native-format history so a model without tool support sees
    tool calls and results as text."""
    desc = "\n".join(json.dumps({"name": t["name"], "description": t.get("description", ""),
                                 "parameters": t.get("parameters", {})}) for t in tools)
    addendum = PROMPTED_TOOLS_TEMPLATE.format(tools=desc)
    out, has_system = [], False
    for m in messages:
        role = m["role"]
        if role == "system":
            out.append({"role": "system", "content": (m.get("content") or "") + "\n\n" + addendum})
            has_system = True
        elif role == "assistant" and m.get("tool_calls"):
            blocks = "\n".join("```tool_call\n" + json.dumps({"name": c["name"], "arguments": c["arguments"]})
                               + "\n```" for c in m["tool_calls"])
            out.append({"role": "assistant", "content": ((m.get("content") or "") + "\n" + blocks).strip()})
        elif role == "tool":
            out.append({"role": "user", "content": f"[tool result: {m.get('name', '')} ({m.get('tool_call_id', '')})]\n"
                                                    f"{m.get('content', '')}"})
        else:
            out.append({k: v for k, v in m.items() if k in ("role", "content", "images")})
    if not has_system:
        out.insert(0, {"role": "system", "content": addendum})
    return out


class ModelClient:
    def __init__(self, cfg: ModelConfig, provider: Provider | None = None,
                 http: httpx.Client | None = None):
        self.cfg = cfg
        self.provider = provider or PROVIDER_CLASSES[cfg.provider](cfg, http)

    def activate(self) -> None:
        self.provider.activate()

    def unload(self) -> None:
        self.provider.unload()

    def _make_room(self) -> None:
        if not chat_waits():
            self.provider.unload()

    @contextlib.contextmanager
    def _readable(self):
        """A reply in a shape no server should send ended the run with a bare KeyError."""
        try:
            yield
        except (AttributeError, IndexError, KeyError, TypeError) as e:
            raise ModelError(f"{self.cfg.name}: the server's reply can't be read ({type(e).__name__}: {e})") from e

    def _once(self, messages, tools, on_delta=None) -> Response:
        if tools and not self.cfg.native_tools:
            r = self.provider.complete(_prompted_messages(messages, tools), None)
            text, calls = parse_prompted_tool_calls(r.text)
            r.text, r.tool_calls = text, calls
            return r
        if on_delta:
            return self.provider.stream(messages, on_delta, tools or None)
        return self.provider.complete(messages, tools or None)

    def stream(self, messages: list[dict], on_delta) -> Response:
        """A plain-text reply with NO tools offered (chat mode), streamed
        through on_delta(text). Never returns tool calls."""
        t0 = time.monotonic()
        try:
            with self._readable():
                r = self.provider.stream(list(messages), on_delta)
        except ModelError as e:
            return Response(error=str(e))
        r.tool_calls = []
        r.usage = dict(r.usage or {}, seconds=round(time.monotonic() - t0, 2))
        return r

    def complete(self, messages: list[dict], tools: list[dict] | None = None, on_delta=None) -> Response:
        """One reply. With on_delta its text is also passed on as it arrives (not for prompted tools, whose
        calls are written as text)."""
        if give_way(self._make_room):               # paused between two steps; the owner may have used another model
            self.activate()
        tools = tools or []
        msgs = list(messages)
        last_errs: list[str] = []
        for attempt in range(1, MAX_RETRIES + 2):
            t0 = time.monotonic()
            try:
                heard = on_delta or ((lambda _: None) if interruptible() else None)
                with self._readable():
                    r = breakable(lambda m=msgs, h=heard: self._once(m, tools, h), self.provider.hang_up)      # the owner's message doesn't wait for a long thought of an agent
            except StepAside:
                give_way(self._make_room)
                self.activate()
                return self.complete(messages, tools, on_delta)
            except ModelError as e:
                if not any(m in str(e) for m in BROKEN_CALL_ERRORS) or attempt > MAX_RETRIES:
                    return Response(error=str(e), attempts=attempt)
                last_errs = ["the tool call was malformed"]
                msgs = msgs + [{"role": "user", "content": "Your last tool call was malformed and was NOT executed. "
                                          "Call the tool again with valid JSON arguments, or answer in plain text."}]
                continue
            r.attempts = attempt
            r.usage = dict(r.usage or {}, seconds=round(time.monotonic() - t0, 2))
            if r.error or not r.tool_calls:
                return r
            last_errs = validate_calls(r.tool_calls, tools)
            if not last_errs or attempt > MAX_RETRIES:       # still wrong: the tool says so in the conversation, and
                return r                                     # the model works on from there. A run never ends on it
            msgs = msgs + [{"role": "user", "content":
                            "Your last tool call was invalid and was NOT executed:\n- "
                            + "\n- ".join(last_errs)
                            + (f"\nThe reply was cut off at the limit of {self.cfg.max_tokens} tokens. Write a long file in parts: "
                               "write_file for the first, then write_file with append: true." if r.cut else "")
                            + "\nCall the tool again with arguments that match its schema exactly, "
                              "or answer in plain text without a tool call."}]
        return Response(text=r.text, error=f"malformed tool call after {MAX_RETRIES + 1} attempts: "
                                           + "; ".join(last_errs), attempts=MAX_RETRIES + 1)


# ── registry ────────────────────────────────────────────────────────────────
class Registry:
    def __init__(self, models: dict[str, ModelConfig], default: str | None, path: str | None = None,
                 roles: dict[str, str] | None = None, aliases: dict[str, str] | None = None):
        self.models, self.default, self.path = models, default, path
        self.roles = roles or {}
        self.aliases = aliases or {}

    @classmethod
    def load(cls, path: str) -> Registry:
        from ..instructions import read_text
        try:
            return cls._load(path, yaml.safe_load(read_text(path)) or {})
        except (yaml.YAMLError, ValueError, TypeError) as e:
            raise ConfigError(f"{path} can't be used: {e}\nCorrect it, or move it away and run `vaultone setup` for a new one.") from e

    @classmethod
    def _load(cls, path: str, data) -> Registry:
        if not isinstance(data, dict) or not isinstance(data.get("models") or {}, dict):
            raise ValueError("it needs a `models:` list of names, each with provider and model")
        models = {n: ModelConfig.from_dict(n, d or {}) for n, d in (data.get("models") or {}).items()}
        default = data.get("default")
        if default and default not in models:
            raise ValueError(f"default model {default!r} is not defined")
        roles = data.get("roles") or {}
        if not isinstance(roles, dict):
            raise ValueError("roles must be a mapping of role -> model name")
        for role, name in roles.items():
            if name is not None and name not in models:
                raise ValueError(f"role {role!r} names undefined model {name!r}")
        aliases = data.get("aliases") or {}
        if not isinstance(aliases, dict):
            raise ValueError("aliases must be a mapping of alias -> model name")
        for alias, name in aliases.items():
            if alias in models:
                raise ValueError(f"alias {alias!r} shadows a model of the same name")
            if name not in models:
                raise ValueError(f"alias {alias!r} names undefined model {name!r}")
        return cls(models, default, os.path.abspath(path), {k: v for k, v in roles.items() if v},
                   dict(aliases))

    def resolve(self, name: str | None = None) -> str | None:
        """Model entry name for `name`, following one alias (uncensored -> test_model)."""
        name = name or self.default
        return self.aliases.get(name, name)

    def get(self, name: str | None = None) -> ModelConfig:
        name = self.resolve(name)
        if not name or name not in self.models:
            raise KeyError(f"unknown model {name!r}; registered: {', '.join(self.models)}" if name else "no model is chosen yet: run `vaultone setup`")
        return self.models[name]

    def client(self, name: str | None = None, http: httpx.Client | None = None) -> ModelClient:
        cfg = self.get(name)
        if not cfg.enabled:
            raise ModelError(f"model {cfg.name!r} is disabled in {self.path}")
        return ModelClient(cfg, http=http)
