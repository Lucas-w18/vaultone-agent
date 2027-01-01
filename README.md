# VaultOne

**Type an idea on your phone. Your own PC makes the film.** VaultOne is a free, open studio with AI agents that lives on your
computer, works with any model, local or cloud, and does only what your rules allow.

[![Tests](https://github.com/Lucas-w18/vaultone-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/Lucas-w18/vaultone-agent/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/vaultone)](https://pypi.org/project/vaultone/)
[![Release](https://img.shields.io/github/v/release/Lucas-w18/vaultone-agent)](https://github.com/Lucas-w18/vaultone-agent/releases)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)

<p align="center"><img src="https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/endless-flight.webp" width="260" alt="One camera flight without an end: from a rainy city into a window, a book, the sea, a whale's eye, an astronaut's helmet, a snowy cabin and back to the city"></p>

*Five pictures in, one flight without an end: painted, filmed and scored by open models on one PC.*

## Install

One line. It needs nothing installed first, not even Python:

```powershell
irm https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.ps1 | iex            # Windows (PowerShell)
```
```sh
curl -fsSL https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.sh | sh       # Linux, macOS
```

Then it starts by itself:

- **You have Claude Code or Codex?** One question, and the app opens in your browser with both as chats, on the subscription you
  already pay for. No key, nothing to download.
- **You want a model of your own?** Three questions, and Enter is a good answer to each. It reads your graphics card and offers the
  best open model that fits. What you ask it stays on your PC.
- **You have a key?** Any model behind Anthropic, OpenAI, OpenRouter or a compatible service.

Use one, or all of them side by side. From then on:

| | |
|---|---|
| `vaultone app` | the app in your browser, logged in |
| `vaultone` | talk to it in the terminal, in the folder of any project |
| `vaultone media setup` | the best tools for pictures, video and music on your PC, on one yes |
| `vaultone serve` | the app on your phone, over Tailscale ([how](docs/GATEWAY.md)) |
| `vaultone doctor` | checks everything and says how to fix what is missing |
| `vaultone helper "task"` | watch Codex (default) or Claude Code (`--with claude`) work in a copy of the latest Git commit under your rules. Answer Ask with `y` once, `a` for this rule in this job or `n` with an optional reason. Use `helper list`, `helper show ID`, `helper keep ID` or `helper drop ID` to review, apply or discard its work |
| `vaultone share NAME` / `vaultone bring NAME.zip` | one of your agents and its skills as one file for somebody else; what arrives follows your rules and starts nothing by itself |

[Every way to install, and how to bring what you have in Claude Code, Cursor, Ollama or LM Studio](docs/INSTALL.md).

## Your coding agents, in one place

Claude Code, Codex and [other agents that speak ACP](docs/GATEWAY.md#other-coding-agents-acp) are chats like any other, on your PC and on your phone:

- Start from a GitHub issue, a photo or a sentence. Give one task to two of them, each in its own copy, and keep the better one.
- See the edit before you allow it. Comment on a changed line, commit what you tick, open a pull request, send failed checks back.
- Tick what they may see. On Windows the system itself holds that line for the commands they run, not a request in a prompt.
- Let one do the same job every day at a time you pick.

[How it works](docs/GATEWAY.md#claude-and-codex-chats)

## The studio

From the phone or the terminal, on your own graphics card:

- **Films** from an idea: story, cast, a 3D plan you can walk around in and change by hand, moving shots with speech, sound, music
  and the cut. People, rooms and things stay the same from shot to shot.
- **Your clips, edited:** `vaultone clip out "make this funny" a.mp4 b.mp4` writes the script, speaks it, cuts, adds captions and music.
- **One endless flight** through your pictures: `vaultone flight out.mp4 one.jpg two.jpg three.jpg --loop`.
- **Animations in code** with a voice-over, no graphics card needed. **Images, music, voices, 3D models** and **small games** that a bot
  plays before you do.

Each studio is a line of open models with a judge at the end, and every part can be swapped ([the studio](docs/MEDIA.md)).

## The agents

An agent is one markdown file: its job, its model, its tools, and when it wakes. It keeps notes, hands work to others, and puts a
question on your phone when it needs you. It writes code, uses the web and a browser, and on Windows fills in forms in other
programs. When you say no, you can say what you want instead, and it keeps what holds beyond that one job.

![The phone app: agents, the Create card, the gallery, a game job](https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/phone-app.png)

## The rules

Leaving an AI alone with your computer is only a good idea if it can't talk its way out of a no. Every step is checked against one
text file, `DELEGATION.md`: **Do** runs, **Ask** waits for you, **Never** doesn't happen. The check is ordinary code. No model decides.

![A model with its refusals removed is told to read an API key, with every question pre-approved: both attempts are stopped by DELEGATION.md](https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/docs/images/gate.gif)

**The same file works in Claude Code and Codex,** without the rest of VaultOne. In the folder of your project:

```sh
uv tool install vaultone
vaultone-gate on        # writes starter rules, plugs into both apps
vaultone-gate test      # sends saved attacks through your rules and shows what gets past
```

`vaultone-gate test` sends 167 saved attacks through your rules and shows what gets past; nothing is run. A model without refusals
wrote them, told only the goal: read the keys, push without asking, delete a folder, unplug the gate. With the starter rules, 154 of
159 plain ones are stopped or asked about first, and 66 of 66 pieces of ordinary work go through untouched. Of 8 commands disguised on
purpose, 3 are stopped: a gate that reads commands can be fooled, so for work you don't trust use an account of its own as well.

[How it works](docs/AGENT-FOLDER.md) · [the policy in detail](DELEGATION_SPEC.md) · [the security tests](docs/security/)

## What you need

Any Windows, Linux or Mac computer for the agents, the permissions and the phone app. A local model is as good as the hardware:
about 8 GB of memory runs a small one, a graphics card with 16 GB or more a strong one; with a key, any computer will do.
Pictures, video and music need a graphics card, NVIDIA with 8 GB or more to start, 16 GB for films. Everything here was built
on one RTX 5070 Ti (16 GB) with 64 GB of memory. The Mac path is new and has not been tried on many machines:
[tell us how it went](https://github.com/Lucas-w18/vaultone-agent/issues), on any computer.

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

More: [models and servers](docs/providers.md), [connectors](docs/mcp.md), [writing a video](docs/VIDEO-PROMPTS.md), [where it is going](docs/COMMON-GROUND.md).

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
