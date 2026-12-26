"""Where the local media tools live (ComfyUI, ffmpeg, SyncNet, Godot, trainers).

VAULTONE_AI_DIR overrides the default: C:/ai on Windows, ~/ai elsewhere.
"""
from __future__ import annotations

import glob
import os
import shutil
import sys
from collections.abc import Mapping

AI_DIR = os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai"))


def find_ffmpeg(cfg: Mapping | None = None) -> str | None:
    """The ffmpeg executable to use, or None when no usable one was found.

    Resolution order: an explicit ``"ffmpeg"`` path in ``cfg`` (from
    media.json), then a copy on PATH, then a build under
    ``VAULTONE_AI_DIR/ffmpeg/*/bin``. A configured or on-PATH path is
    returned as found; a build found under ``AI_DIR`` must be a file.
    ``AI_DIR`` is read from the environment here, not from the module-level
    constant, so changing ``VAULTONE_AI_DIR`` takes effect without a
    re-import. Callers that need a bare name when nothing is found use
    ``find_ffmpeg() or "ffmpeg"``.
    """
    if cfg:
        configured = cfg.get("ffmpeg")
        if configured:
            return configured
    for full in ("/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg", "/usr/local/opt/ffmpeg-full/bin/ffmpeg") if sys.platform == "darwin" else ():
        if os.path.isfile(full):                 # Homebrew's plain ffmpeg draws no captions, and it does not put the full one on PATH
            return full
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    ai_dir = os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai"))
    candidates = sorted(glob.glob(os.path.join(ai_dir, "ffmpeg", "*", "bin", "ffmpeg*")))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None
