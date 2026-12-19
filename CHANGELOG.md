# Changelog

## 0.2.4

- README: why I built this.
- `@lens`, your window to the internet: a new home ships `agents/lens.md` and `lens/lens.md`. @lens follows your
  rules every 12 hours and writes a briefing where every item has a source, the rule that kept it and the other
  side, plus what it dropped and why.
- A relative `workspace:` in an agent file is a folder inside the home (`workspace: lens`).
- One `VAULTONE_AI_DIR` default (`harness/paths.py`); the review contact sheet finds ffmpeg on Linux too.

## 0.2.3

- The gate keeps every tool, read-only ones included, out of credential stores: SSH keys and config, AWS, Azure,
  GnuPG, kube, the GitHub and gcloud CLI configs, git and npm credentials, and browser logins and cookies; and
  blocks commands that ask for stored tokens (`gh auth token`). Until now, reading most of them outside the
  workspace was only an Ask, so it ran under `--yes`. `tests/test_poisoned_skill.py` runs a poisoned skill with
  every Ask approved.
- README: where VaultOne is going. An AI layer on your device, between you and the internet: thought stays open,
  action is gated.
- `harness.reviews` keeps every ad review (score, the AI tells it found and the frames they refer to): the training set for a local ad judge.
- The ad Studio warns before rendering when the script claims a material (real flowers, leather, solid wood,
  gold, waterproof, handmade...) that the product details contradict or never mention (`harness.claims`).
- New `ad-edit` skill and review scripts (continuity, limb review, mask edges, product stills).
- `serve` and `wake` name agents whose folder the OS sandbox can't open.

## 0.2.2

- On PyPI: `pip install vaultone`.
- `vaultone --version`; help and messages use the `vaultone` name.
- The chat starts in terminals without a Windows console (Git Bash, mintty, pipes) instead of crashing.
- Headless `run` says which actions needed approval and were denied, and how to allow them.
- When Ollama rejects a model's broken tool-call JSON (HTTP 500), the call is retried like any malformed call.
- README: the gate demo up front and what hardware each part needs.

## 0.2.1

- Security: games written by agents were served from the gateway's own origin, so their scripts could
  read the app's CSRF token and approve their own Asks. They now load from a per-game capability URL under
  a sandbox CSP (opaque origin, no cookies).
- Default `DELEGATION.md` refuses `bash` commands that touch `.env`, `id_rsa` or `.pem` files, matching the
  file tools' Never rules.
- The OS sandbox says plainly when it can't open a workspace instead of passing on a bare "Permission denied".
- `godot-games` skill: child nodes draw over their parent's `_draw()`.
- Product training is marked experimental.

## 0.2.0

- `vaultone` command (same as `harness`); package metadata.
- Phone app **Create** card with one section per output: ads, product photos, clips, voiceovers, images, music,
  3D models (TRELLIS.2, viewable in the app), product LoRA training (Musubi Tuner) and Godot games that the
  harness checks, bot-tests and exports for the web.
- Paste a store or supplier page link instead of photos.
- Downloads use the phone's share sheet.
- `harness setup` wizard, `harness permissions` (presets and single rules), headless `harness run --json`.
- Media paths configurable with `VAULTONE_AI_DIR` / `VAULTONE_MODELS_DIR`; CI on Windows and Linux.
- Ideogram is off by default (its licence is non-commercial); turn it on in `media.json` if your terms allow.

## 0.1.0

- First public release: delegation gate, persistent agents, phone gateway, local video-ad pipeline.
