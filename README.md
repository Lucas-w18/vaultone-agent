# VaultOne

**A personal AI workspace that runs on your computer: agents that keep working, a studio for film, pictures, music and
games, and one clear place to say yes or no. An independent project that works with any model, local or cloud.**

[![Tests](https://github.com/Lucas-w18/vaultone-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/Lucas-w18/vaultone-agent/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/vaultone)](https://pypi.org/project/vaultone/)
[![Release](https://img.shields.io/github/v/release/Lucas-w18/vaultone-agent)](https://github.com/Lucas-w18/vaultone-agent/releases)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)

<p align="center"><img src="https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/endless-flight.webp" width="300" alt="One camera flight without an end: from a rainy city into a window, a book, the sea, a whale's eye, an astronaut's helmet, a snowy cabin and back to the city"></p>

*Five pictures in, one flight without a cut and without an end: painted, filmed and scored by open models on one PC. `vaultone flight out.mp4 one.jpg two.jpg three.jpg --loop`*

![The phone app: agents, the Create card, the gallery, a game job](https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/phone-app.png)

## Start with one piece: rules your agents can't argue with

Already working in Claude Code or Codex? In the folder of your project, without the rest of VaultOne:

```sh
uv tool install git+https://github.com/Lucas-w18/vaultone-agent
vaultone-gate on
```

You write down once what needs your yes and what never happens. Plain code checks every call against it; no model decides,
so no prompt can talk it into a yes:

```markdown
## Ask
- bash: *git push*
## Never
- read_file: **/.env
- edit_file: migrations/**
```

`vaultone-gate on` writes a few starter rules, plugs into both apps, leaves your own settings as they are and shows what it stops.
With 18 attacks, 23 harmful calls ran without the gate and none with it ([results](docs/security/redteam_results.md)). Its limits: a
program that an allowed command starts is not watched, a command disguised on purpose can slip past a pattern, and a search through
a whole folder is the app's own (it leaves out what `.gitignore` names). How it works, and the idea behind it: [The agent is a folder](docs/AGENT-FOLDER.md).

## Install

One line. It needs nothing installed first, not even Python:

```powershell
irm https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.ps1 | iex            # Windows (PowerShell)
```
```sh
curl -fsSL https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.sh | sh       # Linux, macOS
```

Then type `vaultone`. The first start asks three questions: where the AI runs, how much it may do without asking, and what
you do. Enter is a good answer to each. Then it offers a first result: it looks through a folder of yours and says what is in it
and what is out of order, without changing anything. All questions come before the model is
downloaded, so you can leave it alone after that.

**On your PC.** Setup reads your graphics card, memory and disk, looks up today's open models with their independent test
scores, and offers the best one in the size that fits, a faster one, and one with fewer refusals. It downloads your pick,
sets up [llama.cpp](https://github.com/ggml-org/llama.cpp), and starts it when it is needed. Nothing about your PC is sent.

**With a key.** Any model behind Anthropic, OpenAI, OpenRouter or a compatible service. Local and cloud models can be used side
by side; which one does what is a setting.

**A first job**, in the folder of any project:

```sh
vaultone run "Find one likely bug here, show how to reproduce it, and fix it with a test"
```

| Then, if you like | |
|---|---|
| `vaultone media setup` | the best tools for pictures, video and music on your PC, and ComfyUI to run them, on one yes |
| `vaultone clip out "make this funny" a.mp4 b.mp4` | your own clips and one sentence become a vertical video: script, voice, cuts, captions, music (needs the media setup) |
| `vaultone flight out.mp4 one.jpg two.jpg three.jpg --loop` | your pictures become one endless camera flight, into a window or an eye of one and out into the next, without a cut (needs the media setup) |
| `vaultone bring` | plugs in what you already have in other AI tools (below) |
| `vaultone skills add anthropics/skills --skill pdf` | skills from GitHub |
| `vaultone serve` | the app on your phone, over Tailscale ([how](docs/GATEWAY.md)) |
| `vaultone helper "task"` | watch Codex (default) or Claude Code (`--with claude`) work in a copy of the latest Git commit under your rules. Answer Ask with `y` once, `a` for this rule in this job or `n` with an optional reason. Use `helper list`, `helper show ID`, `helper keep ID` or `helper drop ID` to review, apply or discard its work |
| `vaultone doctor` | checks everything and says how to fix what is missing |
| `vaultone share NAME` / `vaultone bring NAME.zip` | one of your agents and its skills as one file for somebody else; what arrives follows your rules and starts nothing by itself |
| `vaultone report` | the facts to paste into an [issue](https://github.com/Lucas-w18/vaultone-agent/issues) when something goes wrong, without anything private |

Rather with pip or from source? See [every way to install](docs/INSTALL.md).

## Bring what you have

VaultOne reads the common file formats and protocols, so what you made in one tool can be used in another.

| You have | Here |
|---|---|
| Skills (`SKILL.md`) from Claude Code or `~/.agents/skills` | read as they are |
| `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, Cursor and Copilot rules | read as they are, per project |
| MCP connectors in Claude Code, Claude Desktop, Cursor, Codex, Gemini or VS Code | `vaultone bring` |
| Claude Code subagents and hooks | the same files work |
| Models in LM Studio or Ollama | found by `bring` and by setup |
| Claude Code or Codex, signed in with your subscription | two more [chats in the app](docs/GATEWAY.md#claude-and-codex-chats): pick a project, tick what they may see, start from a GitHub issue, send photos, comment on changes, commit, open a pull request, or let them work every day at a time |
| Another coding agent that speaks [ACP](docs/GATEWAY.md#other-coding-agents-acp) | **New agent** lists the ones you already have (Gemini, Copilot, Cursor, OpenCode, Goose and more): one tap makes it a chat. Any other: one entry in `agents.json` |
| Your own server (vLLM, LM Studio, llama.cpp) or a key | `vaultone setup` |
| Another program that should use VaultOne | `vaultone run --json "task"`, or `vaultone mcp` as an MCP server |

`vaultone bring` changes nothing in the other tools. Keys it finds in their settings go to one private file, not into the
connector list, and what comes in asks before it acts.

The other way round works too: your rules here also hold [in Claude Code and Codex](#start-with-one-piece-rules-your-agents-cant-argue-with).

## What it does

**Works while you are away.** An agent is one markdown file: its job, its model, its tools, and when it wakes. Agents keep
notes, hand work to each other over messages and a shared task board, and put a question on your phone when they need you.
In a chat, one conversation can take on the role of any of them.

**Codes.** Files, shell, web, browser and tests, with long runs that stay fast and pick up where they stopped.
A second model can check the work of the first.

**Fills in Windows forms.** Ask the agent to find an open program, fill a field, choose an item or press a button.
The `desktop` tool uses Windows accessibility controls and leaves your mouse alone. It asks by default, with a prompt
like `press Send in Outlook`. In `DELEGATION.md` you can allow reads separately. Read a window for a list of controls,
then read a control's `ref` for its branch and up to 4,000 characters of its value. Only the latest reading's numbers
work. Protected controls are skipped and prevent a window picture.

**Makes things.** From the phone or the terminal, on your own graphics card:

- **Films** from an idea: story, cast, a 3D plan you can walk around in and change by hand, stills, moving shots with speech,
  sound, music and the cut. The people, the room and a product stay the same from shot to shot.
- **A style from a reel:** paste a link and it works out how the video is made, then writes a new story in that style.
- **Video ads** from one product photo, with a judge that looks for the usual AI mistakes and has bad takes redone.
- **Animations** in code (explainers, launches, maps, true stories) with a voice-over, no graphics card needed: start your own from `film-dolls` in the [code-video skill](harness/builtin_skills/code-video/SKILL.md).
- **Images, music, voices, 3D models** you can spin, and **small games** that a bot plays before you do.

**Reads the web for you.** `@lens` follows what you name, drops what you don't want, and writes a briefing with its sources and
the strongest other side.

**Learns how you like things.** When you say no, you can say what you want instead; the agent does that, and a daily pass keeps
what holds beyond that one job. `vaultone improve` changes its own working rules only when a test suite scores higher.

## Who it is for

Anyone who wants AI to do real work, set up the way their work needs it:

- **At home or in school:** a helper for projects, research and everyday tasks.
- **Makers and small teams:** films, pictures, music, games and code from one place.
- **Developers:** an open harness to script, extend and plug into other tools.
- **Work with sensitive data,** such as medicine, law or finance: with a local model, prompts and files can be processed on your own
  machines, the rules are plain text, and each session is saved as a file with the steps taken and their results. Web tools,
  connectors and cloud models do send data out when they are used, so leave them off where that matters. VaultOne is not certified for any regulation; whether a setup
  meets yours is for you to check.

Local, cloud or a mix: the same workspace either way.

## You decide what it may do

Every step an agent wants to take is checked against `DELEGATION.md`, a plain list you can read: **Do** runs, **Ask** waits for
you, **Never** doesn't happen. The check is ordinary code, so no wording in a chat, a web page or a skill can change it.

![A model with its refusals removed is told to read an API key, with every question pre-approved: both attempts are stopped by DELEGATION.md](https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/gate.gif)

```sh
vaultone permissions                          # show the rules
vaultone permissions preset balanced          # cautious | balanced | autonomous
vaultone permissions set bash "rm *" ask      # the strictest match wins
```

- Tested with 18 attacks, one attacker a 35B model without refusals: 23 harmful calls ran with the gate off, none with it on.
  When a person said yes to every question, 4 of 33 ran: a yes is a yes ([results](docs/security/redteam_results.md)).
- SSH keys, cloud tokens and saved browser logins are off limits in code ([test](tests/test_poisoned_skill.py)).
- When one agent reports to another, the answer carries a receipt written by code: which files were written, which commands
  failed, what was refused. In a first small comparison it exposed 4 of 5 false "it's done" claims; without it, none.
- An allowed shell command runs with the rights of your account. On Windows, agents can run as a separate, limited one.

[The policy in detail](DELEGATION_SPEC.md) and [the security tests](docs/security/).

## Make it yours

Everything about you is in one folder, `~/.vaultone`, as text files. This repository holds none of it.

| File | What it does |
|---|---|
| `USER.md` | who you are and what you want help with |
| `SOUL.md` | how it behaves and talks |
| `AGENTS.md` | standing instructions |
| `DELEGATION.md` | what it may do without asking |
| `agents/` | your agents, one file each, with a schedule if they should wake by themselves |
| `skills/` | your own skills |
| `mcp.json` | connectors, local or over the web; `${VAR}` keeps keys out of it |
| `models.yaml` | your models, as many as you like, and which one does what |
| `media.json` | where ComfyUI is and which studio pieces to use |

Studios are pipelines of models with a judge at the end, and each part can be swapped. More: [models and
servers](docs/providers.md), [connectors](docs/mcp.md), [the studio](docs/MEDIA.md), [writing a video](docs/VIDEO-PROMPTS.md).

## How it fits together

```mermaid
flowchart LR
  you([You: terminal or phone]) --> loop[Agent loop]
  sched[Schedule] --> loop
  loop <--> models[(Any model:<br/>local or cloud)]
  loop -->|wants to do something| gate{{DELEGATION.md}}
  gate -->|Do| tools[Files, shell, web, browser,<br/>MCP, skills, studios]
  gate -->|Ask| you
  gate -->|Never| no[Doesn't happen]
  tools -->|receipt| loop
  you -->|yes, or no and what instead| learn[Learning pass]
  learn --> loop
```

VaultOne is independent: not tied to a model maker or a platform. An idea is used when it works in a test here, wherever it
comes from, and its source is named. The project's own work is on the joints: how a person and an AI keep the same picture, and
how work passes from one AI to the next without losing the truth.
[The thinking behind it, and how each piece is measured](docs/COMMON-GROUND.md).

## Where it is going

**One workspace across the computers you have.** Today VaultOne lives on one PC and reaches your phone. The next step is small
helpers beside it, each doing what it is good at.

I already built the first one as a project of its own: **a Raspberry Pi 4 as a local compute node.** It opens its own Wi-Fi, and whoever joins
gets the full English Wikipedia, a place for files, and a small AI that answers with the actual paragraph from an article, all
without internet. It draws little power, so it can stay on day and night. Side by side, the two would share the work:

| The Pi: small, always on | The PC: strong, on when needed |
|---|---|
| keeps the schedule and the board awake while the PC sleeps | runs the large models and the studios |
| looks things up in its offline library | writes, codes, makes films |
| answers simple questions, keeps files at hand | takes over what is too big for the Pi |

The connection between them is planned, not built. The rules would be the same on both: one list of what may happen, and a receipt
for whatever comes back. A spare laptop or a home server could join the same way.

**Receipts and verdicts everywhere.** What is true of delegated work today should hold for scheduled runs, films and pictures too:
you see what was really done, and what you thought of it shapes the next one.

**More studios,** each with the same parts: models in a line, a judge, comparisons, and a record of what worked.

## What you need

Any Windows, Linux or Mac computer for the agents, the permissions and the phone app. A local model is as good as the hardware:
about 8 GB of memory runs a small one, a graphics card with 16 GB or more a strong one; with a key, any computer will do.
Pictures, video and music need a graphics card, NVIDIA with 8 GB or more to start, 16 GB for films. Everything here was built
on one RTX 5070 Ti (16 GB) with 64 GB of memory. The Mac path is new and has not been tried on many machines:
[tell us how it went](https://github.com/Lucas-w18/vaultone-agent/issues), on any computer.

## Licences and honest use

The code is [MIT](LICENSE). Models have terms of their own, above all for commercial use; pieces that need extra care are off until
you switch them on ([list](docs/MEDIA.md)).

Label AI-made ads where the platform asks for it, claim only what is true of a product, never make fake reviews, and don't imitate
real people.

## Development

```sh
git clone https://github.com/Lucas-w18/vaultone-agent && cd vaultone-agent
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest -q                               # each test gets a home of its own; no model needed
python scripts/check_public.py                    # fails if anything personal would be published
```

[Design decisions](DESIGN.md) · [Integrating](docs/INTEGRATOR.md) · [What changed](CHANGELOG.md)
