"""Shared types for the model layer.

Internal message format (provider-neutral, OpenAI-like):
    {"role": "system" | "user" | "assistant" | "tool",
     "content": str,
     "tool_calls": [{"id", "name", "arguments": dict}],   # assistant only
     "tool_call_id": str, "name": str,                     # tool only
     "provider_raw": ...}                                  # optional, see Response.raw_content
Tool spec: {"name", "description", "parameters": <JSON schema object>}.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Any

THINKING_MODES = ("none", "think_tags", "separate_field")
THINK_LEVELS = ("low", "medium", "high", "xhigh", "max")    # Ollama `think` levels (e.g. Qwen4, gpt-oss)
PROVIDERS = ("ollama", "openai", "llamacpp", "anthropic")

# What an entry gets for keys it leaves out, so `provider` + `model` is enough.
PROVIDER_PRESETS: dict[str, dict] = {
    "ollama": {"base_url": "http://localhost:11434", "context_length": 32768},
    "openai": {"base_url": "https://api.openai.com/v1", "context_length": 128000},
    "llamacpp": {"base_url": "http://localhost:8080/v1", "context_length": 32768},
    "anthropic": {"base_url": "https://api.anthropic.com", "api_key_env": "ANTHROPIC_API_KEY",
                  "context_length": 200000, "thinking": "separate_field", "thinking_in_history": True,
                  "max_tokens": 16000, "vision": True},
}
_ALIASES = {"key_env": "api_key_env", "context": "context_length"}   # common spellings of our keys


@dataclass
class ToolCall:
    name: str
    arguments: Any                     # dict when well-formed; anything when malformed
    id: str = field(default_factory=lambda: "call_" + uuid.uuid4().hex[:12])

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}


@dataclass
class Response:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    thinking: str = ""
    error: str | None = None
    attempts: int = 1
    usage: dict = field(default_factory=dict)
    raw_content: Any = None            # provider-native assistant content (Anthropic blocks)
    cut: bool = False                  # it ran into max_tokens: half an answer, not an answer
    fragment: str = ""                # untrimmed visible text for joining length-limited replies

    def assistant_message(self, keep_thinking: bool = False) -> dict:
        """The message to append to history. With keep_thinking it carries what the model thought, in the provider's
        own blocks where it has them: without it a model forgets, step by step, why it did something."""
        m: dict = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            m["tool_calls"] = [tc.as_dict() for tc in self.tool_calls]
        if keep_thinking and self.raw_content is not None:
            m["provider_raw"] = self.raw_content
        elif keep_thinking and self.thinking:
            m["thinking"] = self.thinking
        return m


@dataclass
class ModelConfig:
    name: str
    provider: str
    model: str
    base_url: str
    api_key_env: str | None = None
    context_length: int = 8192
    native_tools: bool = True
    thinking: str = "none"
    vision: bool = False
    temperature: float | None = None
    sampling: dict = field(default_factory=dict)   # the rest of what the model card asks for (top_p, top_k, min_p), sent as it stands
    enabled: bool = True
    think: bool | str | None = None    # Ollama `think`: true/false or a level in THINK_LEVELS; None = server default
    thinking_in_history: bool = False  # send the model's own earlier thinking back to it
    max_tokens: int = 4096
    timeout: float = 600.0
    notes: str = ""

    def __post_init__(self):
        if self.provider not in PROVIDERS:
            raise ValueError(f"{self.name}: provider must be one of {PROVIDERS}")
        if self.thinking not in THINKING_MODES:
            raise ValueError(f"{self.name}: thinking must be one of {THINKING_MODES}")
        if isinstance(self.think, str) and self.think not in THINK_LEVELS:
            raise ValueError(f"{self.name}: think must be true/false/null or one of {THINK_LEVELS}")
        if not isinstance(self.sampling, dict):
            raise ValueError(f"{self.name}: sampling must be a mapping such as {{top_p: 0.95, top_k: 64}}")
        for key in ("context_length", "max_tokens"):
            if type(getattr(self, key)) is not int or getattr(self, key) < 1:
                raise ValueError(f"{self.name}: {key} must be a number such as 32768")
        self.base_url = self.base_url.rstrip("/")

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) if self.api_key_env else None

    @classmethod
    def from_dict(cls, name: str, d: dict) -> ModelConfig:
        if not isinstance(d, dict):
            raise ValueError(f"{name}: model entry must be a mapping, got {type(d).__name__}")
        values = {k: v for k, v in d.items() if k not in _ALIASES}
        for alias, key in _ALIASES.items():
            if alias in d:
                values.setdefault(key, d[alias])
        unknown = set(values) - (set(cls.__dataclass_fields__) - {"name"})
        if unknown:
            raise ValueError(f"{name}: unknown keys {sorted(unknown)}")
        provider = values.get("provider")
        if provider not in PROVIDERS:
            raise ValueError(f"{name}: provider must be one of {PROVIDERS}")
        preset = PROVIDER_PRESETS[provider]
        if provider == "openai" and "base_url" not in values:   # other servers: name your own key, or none
            preset = {**preset, "api_key_env": "OPENAI_API_KEY"}
        values = {**preset, **values}
        for key in ("model", "base_url"):
            if not isinstance(values.get(key), str) or not values[key]:
                raise ValueError(f"{name}: {key} must be a non-empty string")
        base = values["base_url"].rstrip("/")
        if provider in ("openai", "llamacpp") and "/" not in base.partition("://")[2]:
            base += "/v1"                       # a bare host; a URL with a path is used as written
        elif provider == "anthropic":
            base = base.removesuffix("/v1")     # the provider adds /v1/messages
        return cls(name=name, **{**values, "base_url": base})


class ConfigError(ValueError):
    """A settings file that can't be used. The message says which one and what to do: it is all the user sees."""


class ModelError(RuntimeError):
    pass
