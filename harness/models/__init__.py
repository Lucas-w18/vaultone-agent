"""Model layer: one interface, three wire shapes (Ollama, OpenAI-compatible, Anthropic)."""
from .client import ModelClient, Registry
from .types import ModelConfig, ModelError, Response, ToolCall

__all__ = ["ModelClient", "Registry", "ModelConfig", "ModelError", "Response", "ToolCall"]
