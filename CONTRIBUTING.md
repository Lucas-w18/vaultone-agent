# Contributing

Thanks for helping. VaultOne is small on purpose, so every change should keep it simple.

## Set up

```sh
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q            # the suite needs no GPU, model or network
ruff check .
```

Tests that need a running model server are marked `live` and skipped by default (`pytest -m live` runs them).

## What a good change looks like

- **One thing per pull request**, with a test that fails without it.
- **The permission gate stays deterministic.** No model may take part in allow/deny decisions. Built-in `Never`
  rules (secrets, the rules file, the engine itself) cannot be loosened by configuration or by an agent.
- **Nothing personal in the engine.** User data, keys and settings live in the home directory (`~/.vaultone`), never
  in the repo. `python scripts/check_public.py --repo .` must stay clean.
- **Media changes need evidence.** For anything that changes generated output, attach before/after samples
  (an A/B on the same inputs) rather than describing the improvement.
- **Respect model licences.** New model integrations list their licence in `docs/MEDIA.md`. Anything that isn't
  free for commercial use stays off by default.

## Where things are

| Path | What |
|---|---|
| `delegation/` | the permission gate (rules parser and decision) |
| `harness/loop.py`, `harness/tools.py`, `harness/agents.py` | the agent loop, its tools, agent files |
| `harness/gateway/` | the phone app (server and static PWA) |
| `harness/ads.py`, `harness/workflows.py`, `harness/media.py` | local media generation through ComfyUI |
| `harness/builtin_skills/` | skills shipped with the harness |
| `tests/` | pytest suite |

## Reporting bugs

Open an issue with the bug template: what you ran, what happened, what you expected, and the OS, Python version
and model backend. For security problems, see [SECURITY.md](SECURITY.md) instead.
