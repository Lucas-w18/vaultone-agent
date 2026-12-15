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
THINK_LEVELS = ("low", "medium", "high", "xhigh")    # Ollama `think` levels (e.g. Qwen4, gpt-oss)
PROVIDERS = ("ollama", "openai", "llamacpp", "anthropic")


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

    def assistant_message(self, keep_thinking: bool = False) -> dict:
        """The message to append to history. Thinking is dropped unless the
        model requires it back (keep_thinking -> provider_raw replay)."""
        m: dict = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            m["tool_calls"] = [tc.as_dict() for tc in self.tool_calls]
        if keep_thinking and self.raw_content is not None:
            m["provider_raw"] = self.raw_content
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
    enabled: bool = True
    think: bool | str | None = None    # Ollama `think`: true/false or a level in THINK_LEVELS; None = server default
    thinking_in_history: bool = False  # replay provider-native thinking (e.g. Anthropic)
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
        self.base_url = self.base_url.rstrip("/")

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) if self.api_key_env else None

    @classmethod
    def from_dict(cls, name: str, d: dict) -> "ModelConfig":
        known = set(cls.__dataclass_fields__) - {"name"}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"{name}: unknown keys {sorted(unknown)}")
        return cls(name=name, **d)


class ModelError(RuntimeError):
    pass
