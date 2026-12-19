"""Where the local media tools live (ComfyUI, ffmpeg, SyncNet, Godot, trainers).

VAULTONE_AI_DIR overrides the default: C:/ai on Windows, ~/ai elsewhere.
"""
import os

AI_DIR = os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai"))
