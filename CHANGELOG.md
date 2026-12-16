# Changelog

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
