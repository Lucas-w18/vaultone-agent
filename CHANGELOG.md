# Changelog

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
