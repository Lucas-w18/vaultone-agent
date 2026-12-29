# Working on this code

A local-first agent harness: an agent loop with tools, a permission gate, scheduled agents, a phone app and a media studio. Python 3.12+, few dependencies, no framework.

## Where to look
| You want to change | Start in |
|---|---|
| the loop, tools, context | `harness/loop.py`, `tools.py`, `sessions.py`, `prompt.py` |
| what an agent may do | `delegation/` (deterministic; no model decides) |
| what an agent knows | `harness/notes.py` (linked notes), `instructions.py`, `skills.py`, `memory_files.py` |
| agents on a schedule, messages | `harness/agents.py`, `scheduler.py`, `board.py`, `inbox.py` |
| models and their wire formats | `harness/models/`, `pick.py`, `engine.py` |
| the graphics card's queue | `harness/gpu.py`: every use goes through `model_turn` |
| the phone app | `harness/gateway/` (`server.py` lists the routes) |
| films | `harness/film.py` (order of a studio), `crew.py` (the plan), `previz.py` (charts), `builtin_skills/code-video/` (the 3D set) |
| the edit for phones | `harness/phone_edit.py`, `builtin_skills/phone-edit/` |
| pictures, video, sound | `harness/workflows.py` (graphs), `media.py`, `mix.py`, `qa.py` (checks) |
| measuring the agent | `harness/evals/`, `improve.py` |

`repo_map` prints every definition. The first line of each module says what it is for: keep it true.

## Rules
- Read the code you change, and one caller. Small change, one purpose, one test that fails without it.
- `ruff check .`, then the tests of the files you touched, then `python scripts/suite.py` before a commit: it waits for a render to end and holds the next one back. Tests must not reach a real model: `tests/conftest.py` refuses it.
- What changes a picture, a video or an answer is compared side by side on the same input. Keep what wins, take out what lost.
- Comments say why, with the failure that taught it. Notes about tests never go into a prompt: models read them as content.
- Nothing personal, no keys, no paths of one person in this repo: those live in `~/.vaultone`. `python scripts/check_public.py --repo .` stays clean.
- No second way to do the same thing, no option without a user, no new dependency for a few lines.
- `Never` in DELEGATION.md stays never. Pushing, publishing and spending need the owner's word.
