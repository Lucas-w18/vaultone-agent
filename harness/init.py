"""`python -m harness init`: create the private home from templates/.

Copies every file under templates/ into the home (VAULTONE_HOME, default
~/.vaultone), keeping the same relative paths. Existing files are never
overwritten — init is safe to re-run. A new home has no agent besides VaultOne
itself: templates/agents stays here until something asks for one (gateway/gesture.py).
"""
from __future__ import annotations

import os
import shutil

from . import DEFAULTS_DIR
from .instructions import vaultone_home

TEMPLATES_DIR = os.path.join(DEFAULTS_DIR, "templates")
HOME_DIRS = ("skills", "sessions", "workspace", "vision")


def init_home(home: str | None = None, templates: str = TEMPLATES_DIR) -> list[tuple[str, str]]:
    """Returns [(relative path, "created" | "kept")]."""
    if not os.path.isdir(templates):
        raise SystemExit(f"no templates at {templates}. Reinstall from the repository using `pip install .` or `pip install -e .`")
    home = os.path.realpath(os.path.expanduser(home or vaultone_home()))
    for d in HOME_DIRS:
        os.makedirs(os.path.join(home, d), exist_ok=True)
    out = []
    for d, dirs, files in os.walk(templates):
        if d == templates and "agents" in dirs:
            dirs.remove("agents")                       # a stranger's first start also got one that ran every 12 hours (01-01)
        for f in sorted(files):
            src = os.path.join(d, f)
            rel = os.path.relpath(src, templates)
            dst = os.path.join(home, rel)
            if os.path.exists(dst):
                out.append((rel.replace("\\", "/"), "kept"))
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                with open(src, "rb") as fs, open(dst, "xb") as fd:
                    shutil.copyfileobj(fs, fd)
            except FileExistsError:                     # another first start copied it after the check
                out.append((rel.replace("\\", "/"), "kept"))
                continue
            out.append((rel.replace("\\", "/"), "created"))
    return sorted(out)
