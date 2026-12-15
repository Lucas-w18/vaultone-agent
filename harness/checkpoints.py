"""Checkpoints: a shadow git history of a workspace, for /undo.

Before each agent turn the workspace is committed to a private repository
in <home>/checkpoints/<id> (never the workspace's own .git). /undo puts the
workspace back as it was before the last turn: changed files are restored,
files the turn created are removed. The workspace's .gitignore is honoured;
very large workspaces are skipped rather than slowed down.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess

MAX_FILES = 20_000
TURN = "before turn: "


class Checkpoints:
    def __init__(self, workspace: str, home: str):
        self.ws = os.path.realpath(workspace)
        key = hashlib.sha256(os.path.normcase(self.ws).encode()).hexdigest()[:16]
        self.store = os.path.join(home, "checkpoints", key)
        self.git_exe = shutil.which("git")

    @property
    def available(self) -> bool:
        return bool(self.git_exe) and os.path.isdir(self.ws)

    def _git(self, *args: str, check: bool = True) -> str:
        p = subprocess.run([self.git_exe, f"--git-dir={self.store}", f"--work-tree={self.ws}",
                            "-c", "user.name=vaultone", "-c", "user.email=checkpoint@localhost",
                            "-c", "core.autocrlf=false", "-c", "core.quotepath=off", *args],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=120)
        if check and p.returncode:
            raise RuntimeError(f"git {args[0]}: {p.stderr.strip()[:300]}")
        return p.stdout

    def _init(self) -> None:
        if not os.path.isdir(self.store):
            os.makedirs(self.store, exist_ok=True)
            subprocess.run([self.git_exe, "init", "--bare", "-q", self.store], check=True,
                           capture_output=True, stdin=subprocess.DEVNULL)
            with open(os.path.join(self.store, "info", "exclude"), "a", encoding="utf-8") as f:
                f.write(".git/\n")

    def snapshot(self, label: str) -> str | None:
        """Commit the workspace if it changed. Returns the commit id, or None."""
        if not self.available:
            return None
        self._init()
        listed = self._git("ls-files", "-co", "--exclude-standard")
        if listed.count("\n") > MAX_FILES:
            return None
        self._git("add", "-A")
        if self._git("status", "--porcelain") == "" and self._git("rev-parse", "--verify", "-q", "HEAD", check=False):
            return None
        self._git("commit", "-q", "--allow-empty", "-m", label[:200])
        return self._git("rev-parse", "HEAD").strip()

    def turns(self) -> list[tuple[str, str]]:
        if not self.available or not os.path.isdir(self.store):
            return []
        out = self._git("log", "--format=%H %s", check=False)
        return [(ln[:40], ln[41:]) for ln in out.splitlines() if ln[41:].startswith(TURN)]

    def undo(self) -> str:
        """Back to the workspace as it was before the last turn that changed it."""
        if not self.available:
            return "undo is not available (git not found)"
        self.snapshot("undo point")                    # keep what is being undone, just in case
        tree_now = self._git("rev-parse", "HEAD^{tree}", check=False).strip()
        for sha, msg in self.turns():
            if self._git("rev-parse", f"{sha}^{{tree}}").strip() != tree_now:
                self._git("reset", "-q", "--hard", sha)
                return f"undone: the workspace is back to {msg[len(TURN):][:80]!r}"
        return "nothing to undo"


def checkpoint(workspace: str, home: str, task: str) -> None:
    """Snapshot before an agent turn. Never lets a checkpoint problem stop the turn."""
    try:
        Checkpoints(workspace, home).snapshot(TURN + " ".join(task.split())[:120])
    except Exception as e:                  # noqa: BLE001
        import sys
        print(f"checkpoint skipped: {e}", file=sys.stderr)
