# VaultOne harness

A local-first AI agent harness that runs on your own PC: persistent agents you
reach from your phone, every tool call checked by a deterministic permission
gate, and a fully local pipeline that turns a product photo into a finished
vertical video ad. No cloud account, no API key and no per-video fee needed.

Python 3.12+. The agent harness runs on Windows and Linux; the video pipeline
has been run on Windows 11 with one 16 GB NVIDIA GPU (RTX 5070 Ti) and 64 GB RAM.

## What is in it

**A permission gate you can read.** `delegation/` checks every tool call
against `DELEGATION.md`, a plain list of `Do`, `Ask` and `Never` rules
(`tool: glob`). The strictest match wins, anything unmatched is Ask, any error
is Never. No language model takes part in the decision, so a jailbroken or
uncensored model cannot talk its way past it. It was red-teamed against an
abliterated model: see `docs/security/`.

**Persistent agents.** An agent is one markdown file: model, tools,
workspace, permissions, and optionally a schedule (`every: 1d`) and a task.
`isolated: true` seals one off in its own home. Agents keep `state.md`,
memory and session handoffs between runs. The loop supports AGENTS.md and
skills, MCP servers, hooks, a browser and, on Windows, an OS sandbox:
agent commands run as a separate limited account (`scripts/sandbox-setup.ps1`).

**Any local model, two backends.** Ollama or llama.cpp's server (switchable,
so nothing depends on one vendor), plus any OpenAI-compatible endpoint or
Anthropic if you want a cloud model. A maker/verifier split runs checks on a
different model from the one that did the work.

**A phone app without a cloud.** `harness serve` is a PWA dashboard you
reach over Tailscale: chat with any agent, approve or deny its Asks with one
tap (unanswered Asks are denied after 5 minutes), see what each agent made,
and make ads from your phone. It binds only to loopback and Tailscale
addresses, with a login token, cookie and CSRF checks (`docs/GATEWAY.md`).

**A local video-ad studio.** From one supplier photo: clean the photo, write
the script (pick a video type, such as a person talking to camera, POV, a
little skit, before/after or a close-up demo, or let it choose), draw real-looking
scene stills with the product in them, animate them with LTX-2.5 (Wan 2.2 for
retakes), lip-sync the talking shots to the voice-over, add music, captions
and an end card, and render one version per opening hook for A/B tests.
A local vision model checks every still and clip for AI tells (extra or
floating limbs, objects that could not be there, a product that changed
shape, waxy skin) and has bad takes redone before you see them. Set it up
with `docs/SETUP-MEDIA.md`; how it works and why is in `docs/MEDIA.md`; how to write a video (shots, looks) is in `docs/VIDEO-PROMPTS.md`.

## How it compares

Checked in December 2026 against the projects' own descriptions.

| | VaultOne | OpenClaw / Hermes Agent | Open-AI-UGC | UGC Creator |
|---|---|---|---|---|
| Runs fully local | yes | yes (with a local model) | no: hosted video models | partly: needs OpenAI and ElevenLabs keys |
| Tool permissions | deterministic Do/Ask/Never gate, tested against an uncensored model | OpenClaw: full host access unless you turn on its sandbox | n/a | n/a |
| Phone access | own PWA, approve/deny buttons | chat apps (WhatsApp, Telegram, Slack...) | web app | web app |
| Photo to finished ad with voice, music, lip-sync | yes, local | no | yes, cloud | video via ComfyUI, voice via ElevenLabs |
| Automatic AI-tell QA with retakes | yes | no | no | no |

What it does not have yet: chat-app channels (WhatsApp, Telegram), a
one-line installer or Docker image, and testing of the video pipeline on Linux
or on GPUs other than one 16 GB card.

## Models and licenses

The code is MIT. The models are not part of this repo and keep their own
licenses: download them from their official pages and read the terms. In
particular, LTX-2.5 is free for commercial use only under $10M a year revenue,
and Ideogram 4.6 Dev (optional, used to clean supplier photos) only under $1M
a year. The rest of the default stack is open: Qwen, Wan 2.2, Z-Image and
Qwen3-TTS are Apache-2.0, ACE-Step is MIT. `docs/MEDIA.md` lists every file.

## Use it honestly

Generated ads must be labelled as AI-generated where the platform asks (the
post kit reminds you), may only claim what is true of the product, and must
never contain fake reviews or testimonials. Do not use it to imitate real
people.

## Engine vs. home

This repo is the engine and contains nothing personal. Everything about you
lives in a private **home** directory — `~/.vaultone` by default, or wherever
`VAULTONE_HOME` (or `--home`) points:

| In the home | Written by |
|---|---|
| `DELEGATION.md`, `SOUL.md`, `USER.md`, `AGENTS.md`, `state.md`, `skills/` | you (start from `templates/`) |
| `MEMORY.md`, `USER.md`, `state.md` changes | the agent, only through gated tools (Ask) |
| `HANDOFF.md`, `sessions/` | the harness |
| `workspace/` | the agent's sandbox (default; override with `--workspace`) |
| `models.yaml` (optional) | you — overrides the engine's default `models.yaml` |

Keep the home in its own private git repo. The engine never reads personal
files from a repository.

## Quick start

You need [Python 3.12+](https://www.python.org/downloads/),
[Ollama](https://ollama.com/download) and git (or use **Code -> Download ZIP** above). Then:

```
git clone <this repo's URL, from the green Code button>
cd vaultone-agent
install.cmd                    # Windows   (Linux/macOS: ./install.sh)
run.cmd                        # start chatting   (Linux/macOS: ./run.sh)
```

The installer:

- **Windows:** double-click `install.cmd` (or run it as above).
- **Linux / macOS:** `./install.sh` (Ubuntu/Debian: `sudo apt install python3-venv` first).

It sets everything up, offers to download the default model
(`qwen4:35b-a3b-q4_K_M`, 36 GB: it sees images and calls tools well), and is
safe to run again. Any model that supports tool calls works: set it in
`models.yaml`. Afterwards:

```
run.cmd                        # chat in the terminal          (Linux/macOS: ./run.sh)
run.cmd serve                  # the phone app (docs/GATEWAY.md)
run.cmd serve --show-token     # the login code for your phone
run.cmd media                  # what the video studio still needs (docs/SETUP-MEDIA.md)
```

Your settings live in `~/.vaultone`: `SOUL.md` (who the agent is), `USER.md`
(about you), `AGENTS.md` and `DELEGATION.md` (what it may do without asking).

**By hand**, or with llama.cpp's `llama-server` instead of Ollama:

```
python -m venv .venv
.venv\Scripts\activate             # Linux: source .venv/bin/activate
pip install -e .
ollama pull qwen4:35b-a3b-q4_K_M
python -m harness init           # copy templates into ~/.vaultone (never overwrites)
python -m harness models test    # capability table for every enabled model
python -m harness                # REPL  (--home DIR, --workspace DIR, --model NAME, --mode chat|agent)
python -m harness serve          # phone gateway on 127.0.0.1 + Tailscale (docs/GATEWAY.md)
```

## Development

```
python -m pytest -q                       # unit tests; each test gets a temp home
python -m pytest -q -m live               # adds the runs against real models
python scripts/check_public.py            # fail if personal content would be published
```

`scripts/check_public.py` (also run by the test suite) scans everything git
would publish for home paths, email addresses, API keys and private keys, plus
the strings listed in your private `~/.vaultone/check_patterns.txt` (one per
line, `re:` prefix for a regex) — so your name never has to appear here.

## Modes and the phone gateway

Each session runs in one of two modes: **chat** gets no tools at all (enforced
in code, so any model is safe to talk to) and **agent** sends every tool call
through the delegation gate. Switch with `/mode`. `harness serve` puts the same
thing on your phone over Tailscale, with Ask approvals as Approve/Deny buttons
that deny after 5 minutes. See `docs/GATEWAY.md`.

See `DESIGN.md` (decisions and borrowed patterns), `DELEGATION_SPEC.md`,
`GATE_REQUESTS.md`.

The gate was red-teamed before the runner was retired: see `docs/security/`.
