# Providers — one `models.yaml`, any model

VaultOne talks to four wire shapes and nothing else needs to change when you
swap providers:

| `provider` | Wire | Typical use |
| --- | --- | --- |
| `ollama` | Ollama `/api/chat` | Local models via Ollama |
| `openai` | OpenAI-compatible `/v1/chat/completions` | OpenAI, OpenRouter, LM Studio, vLLM, llama.cpp, Ollama `/v1` |
| `llamacpp` | llama-server router mode (`/v1`) | `llama-server` |
| `anthropic` | Anthropic `/v1/messages` | Claude API |

## Where the file lives

`models.yaml` is loaded from, in order: `--models <path>`, `$VAULTONE_MODELS`,
`<home>/models.yaml`, `./models.yaml`, then the engine default. One active
model at a time is `default:`; `aliases:` give stable names for entries, and
`roles:` map a role (e.g. `maker`) to an entry. `vaultone setup` writes a
`<home>/models.yaml` with a single `main` entry.

## The minimal entry

An entry needs only `provider` and `model`. Everything else falls back to the
provider preset, and every preset value can be overridden:

```yaml
default: main

models:
  main:
    provider: openai
    model: gpt-5
```

Presets:

| | `ollama` | `openai` | `llamacpp` | `anthropic` |
| --- | --- | --- | --- | --- |
| `base_url` | `http://localhost:11434` | `https://api.openai.com/v1` | `http://localhost:8080/v1` | `https://api.anthropic.com` |
| `api_key_env` | none | `OPENAI_API_KEY`, only with the default `base_url` | none | `ANTHROPIC_API_KEY` |
| `context_length` | 32768 | 128000 | 32768 | 200000 |
| `thinking` | `none` | `none` | `none` | `separate_field` |
| `thinking_in_history` | false | false | false | true |
| `vision` | false | false | false | true |
| `max_tokens` | 4096 | 4096 | 4096 | 16000 |

Everywhere else: `native_tools: true`, `enabled: true`, `timeout: 600`, and `temperature` left to the
server. `key_env` and `context` are accepted for `api_key_env` and `context_length`.

## Keys

Keys are never stored in `models.yaml`. Name the environment variable in
`api_key_env`; the harness reads it from the environment (or `<home>/.env`,
loaded at start-up, values already set win). A local OpenAI-compatible server
needs no key: leave `api_key_env` unset. With your own `base_url`, name the key yourself: your OpenAI
key is never sent to another server by default. The Anthropic provider fails with a
clear error when its key is missing; the OpenAI-compatible provider sends
the request without an `Authorization` header when no key is set.

## URL normalisation

- `openai` / `llamacpp`: a bare host gets `/v1` (`http://localhost:8080` becomes
  `http://localhost:8080/v1`). A URL that already has a path is used as written, so
  `https://generativelanguage.googleapis.com/v1beta/openai` works.
- `anthropic`: a trailing `/v1` is stripped — the provider appends
  `/v1/messages` itself, so `https://api.anthropic.com/v1` never becomes
  `/v1/v1/messages`.

## Full entry

```yaml
models:
  main:
    provider: openai
    model: gpt-5
    base_url: https://api.openai.com/v1
    api_key_env: OPENAI_API_KEY
    context_length: 128000
    native_tools: true
    thinking: none
    vision: true
    temperature: 0.2
    max_tokens: 4096
    enabled: true
```

Other fields: `sampling` (the rest of what the model card asks for, such as `{top_p: 0.95, top_k: 64, min_p: 0}`; sent as it
stands, because a server's own defaults are rarely the card's), `think` (`low`/`medium`/`high`/`xhigh`, or `true`/`false` for Ollama), `thinking_in_history` (send the model its own earlier thinking at every step), `timeout` (seconds), `notes` (free text). Unknown keys, a missing
or non-string `provider`/`model`, and a `default`/`role`/`alias` naming an
undefined model are errors at load time, not silent surprises.

## llama.cpp: settings that decide how fast an agent feels

An agent sends its whole conversation at every step. The server only reads what is new, unless its copy is gone: after a
model reload, or when something else used the GPU. Measured with a 30B model on a 16 GB card, a conversation of 34,000
tokens with two pictures took 59 seconds to get back into, and 7 with the prompt cache on disk (6 of them load the model):

```ini
[*]
; llama.cpp b13642 or newer. The folder must exist. It holds prompts as they are, so keep it in a place only you can read
cache-disk = C:/Users/you/.vaultone/prompt-cache
cache-disk-max-size = 40000
; text the model repeats, such as an edit or a copied file, is guessed from the conversation and only checked: 150 to 223 tokens a
; second instead of 47 in real write_file and edit_file calls, ordinary writing unchanged, no second model needed
spec-type = ngram-mod
spec-ngram-mod-n-match = 16
spec-ngram-mod-n-min = 8
spec-ngram-mod-n-max = 48
```

A picture is read by a separate vision network. When that runs on the CPU (`mmproj-offload = false`, often the only way to
fit a large model), it takes 7 seconds at 768 px and 19 at 1280 px, the size `view_image` sends; it also enlarges an `area` on
request. With the cache on disk a picture is read once, not after every reload.

## Examples

```yaml
# Local OpenAI-compatible server (LM Studio, vLLM, llama.cpp, Ollama /v1)
main:
  provider: openai
  model: local-model
  base_url: http://localhost:8080/v1

# OpenRouter
main:
  provider: openai
  model: openai/gpt-5
  base_url: https://openrouter.ai/api/v1
  api_key_env: OPENROUTER_API_KEY

# Claude API
main:
  provider: anthropic
  model: claude-opus-4-5
```

Verify an entry before using it: `vaultone models test` exercises the
registry; `vaultone doctor` reports missing keys and unreachable local
servers.
