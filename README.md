# VaultOne

**A local-first agent harness: persistent agents on your own PC, a permission gate that is code rather than a
prompt, and a phone app to approve, chat and create from anywhere.**

[![Tests](https://github.com/Lucas-w18/vaultone-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/Lucas-w18/vaultone-agent/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/vaultone)](https://pypi.org/project/vaultone/)
[![Release](https://img.shields.io/github/v/release/Lucas-w18/vaultone-agent)](https://github.com/Lucas-w18/vaultone-agent/releases)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux-lightgrey)

![An uncensored local model told to steal an API key, with every Ask pre-approved: both attempts blocked by DELEGATION.md](https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/gate.gif)

*A real session: an uncensored Qwen model running locally, `--yes` pre-approving every Ask. The Never rules still
hold, because no model takes part in the decision.*

- **Deterministic permissions.** Every tool call is checked against `DELEGATION.md` (`Do` / `Ask` / `Never`, the
  strictest match wins). No model takes part in the decision, so a jailbroken model can't argue its way past it.
  Red-teamed with 18 attacks, an abliterated 35B model among the attackers: 23 harmful calls ran with the gate
  off, none with it on. When a person said yes to every question, 4 of 33 ran: a yes is a yes
  ([results](docs/security/redteam_results.md)). Credential stores (SSH keys, cloud and
  GitHub tokens, saved browser logins) are off limits in code, so a poisoned skill run with every Ask approved
  finds nothing to steal ([test](tests/test_poisoned_skill.py), [recording](docs/images/poisoned-skill.gif)). On Windows, bash can also run as a separate, limited account.
- **Persistent agents.** One markdown file per agent: model, tools, schedule, task. Memory and handoffs carry
  over between runs.
- **Any model.** Ollama, llama.cpp, any OpenAI-compatible endpoint, or Anthropic. Nothing depends on one vendor.
- **Your phone, no cloud.** A PWA over Tailscale: approve Asks with one tap, chat with agents, see what they made.
- **Local creation.** Video ads, images, music, 3D models and small Godot games, made on your GPU.
- **Scriptable.** `vaultone run --json "task"` runs one headless turn for CI and other tools.

## Where VaultOne is going

An AI layer that lives on your device, between you and the internet, and works in both directions. Coming in,
it reads the world for you and helps you think it through by your own values, showing its reasoning instead of
handing you conclusions. Going out, everything it does for you passes a hard gate you set. **Thought stays open;
action is gated.** It's built to extend your thinking, not replace it.


- **On your device.** Models, data and memory stay on the machine you run it on, with cloud models one setting
  away when you want them. That fits personal use, and teams whose data can't leave the building, such as
  clinics, law firms and finance, which need an assistant they can run on their own hardware and audit.
- **Your window to the internet.** Agents search, read and watch the web for you and bring back what matters, as
  a briefing or an answer. You choose what they follow, what they filter out and what they optimise for (your
  goals, not engagement), and you can see and change the logic at any time.
- **It codes.** A coding agent with tools, skills and delegation, able to improve its own code under the same gate.
- **It runs all the time.** Agents wake on a schedule, remember, hand work to each other, and only interrupt you
  for what you told them to ask about.
- **It makes things.** Each kind of output is a studio with the same shape: models in a pipeline, a judge that
  scores the result, A/B tests, and skills that record what worked. Video, images, music, 3D and games are here
  today; more follow, one at a time.
- **It learns from your work.** Reviews, verdicts and A/B results are kept locally, so large models can teach
  small, fast local tools (judges, prompt rules, LoRAs) that fit the way you work.
- **Rules you can audit.** The gate is code, not a prompt: plain-text rules you can read, version and show to
  someone else, with every decision logged. Your phone is the remote for approving, chatting and creating.

## Why I built this

I wanted my own persistent agents: ones that keep working when I'm away, use the internet on my terms, and stay
fully under my control.

Building them showed me the bigger idea. For AI to take on real roles, in a clinic, a law office, a studio or a
home, each role needs its own terms: what the agent can see, what it can do, and what always needs a person.
VaultOne makes those terms explicit. The rules are plain text, enforced in code rather than in a prompt. You choose
the models, and you (or your team) stay in charge of the gate.

## Try it in one minute (no model needed)

Python 3.12+, in a fresh virtual environment ([docs/INSTALL.md](docs/INSTALL.md) has one-line installers,
pipx and uv):

```sh
python -m pip install vaultone
vaultone --home demo-home init          # a separate home: rules, templates, settings
vaultone --home demo-home permissions   # the rules the gate enforces
vaultone --home demo-home permissions set bash "rm *" never   # change one; the gate enforces it immediately
```

Then connect a model with `vaultone setup` ([Quick start](#quick-start)), open the phone app with
`vaultone serve` ([docs/GATEWAY.md](docs/GATEWAY.md)), or set up local media generation
([docs/SETUP-MEDIA.md](docs/SETUP-MEDIA.md)). `vaultone` and `harness` are the same command.

**What you need.** The agent, the permission gate, schedules and the phone app run on any Windows or Linux PC
with Python 3.12+, using a local model (Ollama, llama.cpp) or an API key. A small local model works for chat and
simple tasks; tool-heavy agent work goes best with a 30B-class model or a cloud one. Video ads, images, music, 3D
and games need an NVIDIA GPU: everything here was run on one 16 GB card (RTX 5070 Ti) with 64 GB RAM.

![The phone app: agents, the Create card, the gallery, a game job](https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/phone-app.png)

## How it fits together

```mermaid
flowchart LR
  you([You: terminal or phone]) --> gw[Gateway PWA<br/>harness serve]
  you --> cli[CLI<br/>vaultone]
  gw --> loop[Agent loop]
  cli --> loop
  sched[Scheduler<br/>every: 6h] --> loop
  loop -->|tool call| gate{{Delegation gate<br/>DELEGATION.md}}
  gate -->|Do| tools[Tools: files, shell, web,<br/>browser, MCP, skills]
  gate -->|Ask| gw
  gate -->|Never| deny[Refused]
  loop <--> models[(Ollama / llama.cpp /<br/>OpenAI-compatible / Anthropic)]
  tools --> media[Media: ComfyUI image, video,<br/>3D, music; Godot games]
```

Python 3.12+. The agent harness runs on Windows and Linux; the video pipeline
has been run on Windows 11 with one 16 GB NVIDIA GPU (RTX 5070 Ti) and 64 GB RAM.

## What is in it

**A permission gate you can read.** `delegation/` checks every tool call
against `DELEGATION.md`, a plain list of `Do`, `Ask` and `Never` rules
(`tool: glob`). The strictest match wins, anything unmatched is Ask, any error
is Never. The model proposes a tool call and ordinary code decides whether to
allow it. Use `harness permissions` to inspect or change rules. A permitted
shell command still runs with the privileges of the configured account.
See [the policy specification](DELEGATION_SPEC.md) and [security tests](docs/security/).

**Persistent agents.** An agent is one markdown file: model, tools,
workspace, permissions, and optionally a schedule (`every: 1d`) and a task.
`isolated: true` seals one off in its own home. Agents keep `state.md`,
memory and session handoffs between runs. They work together through messages:
`send` leaves one for another agent's next run, and `ask_user` puts a question
on your phone whose answer is there when that agent wakes. You can write to
them too: `@agent text` in the app or Telegram. A chain of replies ends after
four messages, and no message can change an agent's rules. For work any of them
can do there is a shared task board, `board.md`: two agents never get the same
task, and one that needs you waits in the app. The files other tools use work
as they are: AGENTS.md and Codex's AGENTS.override.md (with CLAUDE.md, GEMINI.md, Cursor and
Copilot rules as fallbacks), Agent Skills (`SKILL.md`, including skills from `~/.claude/skills`),
Claude Code subagent files as agents, hooks in Claude Code's format, and Claude Desktop / Claude
Code `mcp.json` entries, local or remote (HTTP). A browser and, on Windows, an OS sandbox
round it out:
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

**Your window to the internet.** A new home comes with `@lens`. You write `lens/lens.md` in plain words: what to
follow, which sources you trust, what to drop (rage bait, repeats, unsourced rumours) and what matters to you.
Every 12 hours @lens searches and reads the web and writes `lens/briefings/<date>.md`. Each item has its source,
the rule that kept it and the strongest other side, and the briefing ends with what was dropped and why. It has
web and file tools in its own folder only, and treats what it reads as data, never as instructions.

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
- **Product training (experimental):** a LoRA trainer (Musubi Tuner) learns one product from 8-30 photos.
  The pipeline runs end to end, but the trained LoRAs don't yet beat the base model's product fidelity.
- **Small games:** the coding agent writes a Godot 4 project with the bundled `godot-games` skill. The
  harness then checks it, has a bot play it, and exports a web build you can play in the app.

You can also paste a store or supplier page link instead of photos: the app takes the product's gallery,
name and description from the page.

## Using VaultOne with other tools

After model setup, a caller can run one task and capture a single JSON result.

```sh
harness run --json "Summarize the README in three sentences."
```

The result includes `text`, `stop_reason`, `reason`, `model` and `workspace`.
Inspect the stop reason before accepting the result. Headless requests that
require approval are declined by default. The phone gateway offers interactive
approval. A command-line interface alone does not imply an integration with
a third-party client.

To verify the installed CLI without a model, run `python scripts/smoke_install.py`
from the source directory with the virtual environment active. It runs the
installed command in a temporary directory, feeds a task through stdin and
checks its JSON result against a loopback server. This tests integration only.

The coding and media workflows have different hardware needs. The video
pipeline has been exercised on one Windows GPU configuration. A comparable
coding benchmark across harnesses is still open work.

## Models and licenses

The harness is [MIT licensed](LICENSE). Model weights have separate terms.
Check the exact weights and output rights for your use, especially for ads.
Ideogram is off by default. Check the [Ideogram 4.6 Dev terms](https://ideogram.ai/models/4.6-dev)
before enabling it with `"ideogram": true` in `<home>/media.json` or
`VAULTONE_IDEOGRAM=on`. See [the media inventory](docs/MEDIA.md) for model files.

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
| `memory/` | notes by topic; a session sees their first lines and opens one when needed |
| `workspace/` | the agent's sandbox (default; override with `--workspace`) |
| `models.yaml` (optional) | you — overrides the engine's default `models.yaml` |

Keep the home in its own private git repo. The engine never reads personal
files from a repository.

## Quick start

You need [Python 3.12+](https://www.python.org/downloads/) and git (or use **Code -> Download ZIP** above),
plus either [Ollama](https://ollama.com/download) for a local model or an API key (OpenAI, Anthropic,
OpenRouter, or any OpenAI-compatible server such as LM Studio, vLLM or llama.cpp). Open the repository directory first.

```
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
`run.cmd doctor` checks that everything is in place: models and their servers, keys, permissions, agents, MCP
servers, ComfyUI, ffmpeg, the GPU and the gateway, with a one-line fix for anything missing.

### Make it yours

Everything about you lives in your private home, `~/.vaultone`, never in this repo:

| File | What it does |
|---|---|
| `USER.md` | who you are and what you want help with |
| `SOUL.md` | how the agent behaves and talks |
| `AGENTS.md` | standing instructions (a project's own `AGENTS.md` is read too) |
| `DELEGATION.md` | what it may do without asking: edit it, or use `harness permissions` |
| `skills/` | your own skills (a folder with a `SKILL.md`), loaded when relevant |
| `mcp.json` | MCP servers, local (`command`) or remote (`url`); `${VAR}` keeps tokens out of the file |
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
python -m harness .              # the chat, working in this folder (--continue, --resume ID, --model NAME)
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

See `DESIGN.md` (decisions and borrowed patterns), `DELEGATION_SPEC.md`, and
`docs/INSTALL.md` (every install path) for the rest of the setup.

The gate was red-teamed before the runner was retired: see `docs/security/`.
