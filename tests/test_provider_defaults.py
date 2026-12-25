"""Provider presets: a stranger points models.yaml at any OpenAI-compatible
or Anthropic provider (or a local server) with just `provider` + `model`.
Pins the defaults and URL normalisation in ModelConfig.from_dict — the single
load path for Registry.load and setup's write-back check."""
import pytest

from harness.models import ModelConfig, Registry


@pytest.mark.parametrize("provider,base_url,key_env,context,max_tokens", [
    ("ollama", "http://localhost:11434", None, 32768, 4096),
    ("openai", "https://api.openai.com/v1", "OPENAI_API_KEY", 128000, 4096),
    ("llamacpp", "http://localhost:8080/v1", None, 32768, 4096),
    ("anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY", 200000, 16000),
])
def test_provider_and_model_are_enough(provider, base_url, key_env, context, max_tokens):
    cfg = ModelConfig.from_dict("main", {"provider": provider, "model": "x"})
    assert (cfg.base_url, cfg.api_key_env, cfg.context_length, cfg.max_tokens) == (base_url, key_env, context, max_tokens)
    assert cfg.temperature is None and cfg.thinking_in_history is (provider == "anthropic")


def test_the_openai_key_is_not_sent_to_other_servers():
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "x", "base_url": "https://openrouter.ai/api/v1"})
    assert cfg.api_key_env is None


def test_explicit_values_override_presets():
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "x",
                                      "base_url": "https://openrouter.ai/api/v1",
                                      "context_length": 64000, "temperature": None,
                                      "enabled": False, "api_key_env": None})
    assert cfg.base_url == "https://openrouter.ai/api/v1"
    assert cfg.context_length == 64000 and cfg.temperature is None
    assert cfg.enabled is False and cfg.api_key_env is None


@pytest.mark.parametrize("raw,expected", [
    ("http://localhost:8080", "http://localhost:8080/v1"),
    ("http://localhost:8080/", "http://localhost:8080/v1"),
    ("http://localhost:8080/v1", "http://localhost:8080/v1"),
    ("https://api.openai.com", "https://api.openai.com/v1"),
    ("https://generativelanguage.googleapis.com/v1beta/openai/", "https://generativelanguage.googleapis.com/v1beta/openai"),
])
def test_openai_bare_host_gets_v1(raw, expected):
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "x", "base_url": raw})
    assert cfg.base_url == expected


@pytest.mark.parametrize("raw,expected", [
    ("https://api.anthropic.com", "https://api.anthropic.com"),
    ("https://api.anthropic.com/v1", "https://api.anthropic.com"),
    ("https://api.anthropic.com/v1/", "https://api.anthropic.com"),
])
def test_anthropic_trailing_v1_is_stripped(raw, expected):
    cfg = ModelConfig.from_dict("m", {"provider": "anthropic", "model": "x", "base_url": raw})
    assert cfg.base_url == expected


def test_llamacpp_bare_host_gets_v1():
    cfg = ModelConfig.from_dict("m", {"provider": "llamacpp", "model": "x", "base_url": "http://host:8080"})
    assert cfg.base_url == "http://host:8080/v1"


def test_alias_keys_translate_and_canonical_wins():
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "x",
                                     "key_env": "MY_KEY", "context": 999})
    assert cfg.api_key_env == "MY_KEY" and cfg.context_length == 999
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "x",
                                     "key_env": "MY_KEY", "api_key_env": "CANONICAL",
                                     "context": 999, "context_length": 111})
    assert cfg.api_key_env == "CANONICAL" and cfg.context_length == 111


def test_alias_order_does_not_matter():
    cfg = ModelConfig.from_dict("m", {"provider": "openai", "model": "x",
                                     "api_key_env": "CANONICAL", "key_env": "MY_KEY"})
    assert cfg.api_key_env == "CANONICAL"


def test_missing_provider_or_model_is_an_error():
    with pytest.raises(ValueError, match="provider"):
        ModelConfig.from_dict("m", {"model": "x"})
    with pytest.raises(ValueError, match="provider"):
        ModelConfig.from_dict("m", {"provider": "bedrock", "model": "x"})
    with pytest.raises(ValueError, match="model"):
        ModelConfig.from_dict("m", {"provider": "openai"})
    with pytest.raises(ValueError, match="model"):
        ModelConfig.from_dict("m", {"provider": "openai", "model": ""})


def test_non_mapping_entry_is_an_error():
    with pytest.raises(ValueError, match="mapping"):
        ModelConfig.from_dict("m", "ollama")


def test_unknown_key_still_rejected():
    with pytest.raises(ValueError, match="unknown keys"):
        ModelConfig.from_dict("m", {"provider": "openai", "model": "x", "colour": "red"})


def test_registry_loads_bare_openai_and_anthropic_entries(tmp_path):
    p = tmp_path / "models.yaml"
    p.write_text(
        "default: chat\n"
        "models:\n"
        "  chat:\n"
        "    provider: openai\n"
        "    model: gpt-5\n"
        "  claude:\n"
        "    provider: anthropic\n"
        "    model: claude-opus-4-5\n"
        "    base_url: https://api.anthropic.com/v1\n")
    reg = Registry.load(str(p))
    assert reg.get("chat").base_url == "https://api.openai.com/v1"
    assert reg.get("chat").api_key_env == "OPENAI_API_KEY"
    assert reg.get("claude").base_url == "https://api.anthropic.com"
    assert reg.get("claude").max_tokens == 16000
