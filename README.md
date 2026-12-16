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
uncensored model cannot talk its way past it. **The rules are yours:** loosen or tighten
them at any time, by hand or with `harness permissions` (presets `cautious`,
`balanced`, `autonomous`, or one rule at a time). Agents can never edit them. It was red-teamed against an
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

**More than video, from the same phone screen.** The app's Create card has a
section for each kind of output, and every job waits its turn for the GPU:
- **Images:** Z-Image Turbo, a few seconds each.
- **Music:** ACE-Step 1.5, instrumental or sung from your lyrics.
- **3D models:** TRELLIS.2 turns a photo into a textured .glb that you can spin in the app.
- **Product training:** a LoRA trainer (Musubi Tuner) learns one product from 8-30 photos, so images show
  that exact product.
- **Small games:** the coding agent writes a Godot 4 project with the bundled `godot-games` skill. The
  harness then checks it, has a bot play it, and exports a web build you can play in the app.

You can also paste a store or supplier page link instead of photos: the app takes the product's gallery,
name and description from the page.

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
Docker image, and testing of the video pipeline on Linux
or on GPUs other than one 16 GB card.

## Models and licenses

The code is MIT. The models are not part of this repo and keep their own
licenses: download them from their official pages and read the terms. In
particular, LTX-2.5 is free for commercial use only under $10M a year revenue,
and Ideogram 4 is non-commercial only (its licence forbids output that advertises
products you sell), so ads skip it unless you set `VAULTONE_IDEOGRAM=noncommercial`
for non-commercial work. The rest of the default stack is open: Qwen, Wan 2.2, Z-Image and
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

You need [Python 3.12+](https://www.python.org/downloads/) and git (or use **Code -> Download ZIP** above),
plus either [Ollama](https://ollama.com/download) for a local model or an API key (OpenAI, Anthropic,
OpenRouter, or any OpenAI-compatible server such as LM Studio, vLLM or llama.cpp).

```
git clone <this repo's URL, from the green Code button>
cd vaultone-agent
install.cmd                    # Windows   (Linux/macOS: ./install.sh; Ubuntu/Debian: apt install python3-venv first)
run.cmd                        # start chatting   (Linux/macOS: ./run.sh)
```

The installer sets up Python, then `harness setup` asks five things, each with a default you can take with Enter:

1. **Your model:** a local Ollama model (it lists what you have and offers to download one), any
   OpenAI-compatible server or API, or Anthropic. A key is saved in your private home, where the permission
   gate stops any agent from reading it.
2. **How much the agent may do on its own:** `cautious` (asks before any change, the default), `balanced` (edits
   and web reading on its own) or `autonomous` (asks for nothing outside its Never list).
3. **About you,** 4. **how it should work and talk,** 5. **the folder it works in** (your project). This is your
   own context, and you can add more any time (below).

Run `run.cmd setup` again to change any of it. `run.cmd setup --yes` takes every default, for scripts.

### Make it yours

Everything about you lives in your private home, `~/.vaultone`, never in this repo:

| File | What it does |
|---|---|
| `USER.md` | who you are and what you want help with |
| `SOUL.md` | how the agent behaves and talks |
| `AGENTS.md` | standing instructions (a project's own `AGENTS.md` is read too) |
| `DELEGATION.md` | what it may do without asking: edit it, or use `harness permissions` |
| `skills/` | your own skills (a folder with a `SKILL.md`), loaded when relevant |
| `mcp.json` | MCP servers to plug in your own tools and data |
| `models.yaml` | your models; add as many as you like |

```
run.cmd permissions                          # show the rules
run.cmd permissions preset balanced          # cautious | balanced | autonomous
run.cmd permissions set bash "*" do          # let it run commands...
run.cmd permissions set bash "rm *" ask      # ...but ask before deleting (the strictest match wins)
```

More:

```
run.cmd serve                  # the phone app (docs/GATEWAY.md)
run.cmd serve --show-token     # the login code for your phone
run.cmd wake                   # persistent agent: runs the jobs in ~/.vaultone/schedule.yaml
run.cmd media                  # what the video studio still needs (docs/SETUP-MEDIA.md)
run.cmd run "fix the failing test"         # headless: one task, then exit (scripts, CI, other tools)
run.cmd run --json "..." | jq .text        # {text, stop_reason, reason, model, workspace}
```

Headless runs deny every Ask rule, since nobody is there to approve, unless you pass `--yes`. Never rules hold
either way. The media tools default to `C:/ai` on Windows and `~/ai` elsewhere: set `VAULTONE_AI_DIR` (and
`VAULTONE_MODELS_DIR`) or `<home>/media.json` to put them anywhere.

**By hand**, or with llama.cpp's `llama-server` instead of Ollama:

```
python -m venv .venv
.venv\Scripts\activate             # Linux: source .venv/bin/activate
pip install -e .
ollama pull qwen4:35b-a3b-q4_K_M
python -m harness setup          # model, permissions, your context (--yes for defaults)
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
