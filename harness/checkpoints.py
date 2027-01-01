"""Checkpoints: a shadow git history of a workspace, for /undo.

Before each agent turn the workspace is committed to a private repository
in <home>/checkpoints/<id> (never the workspace's own .git). /undo puts the
workspace back as it was before the last turn: changed files are restored,
files the turn created are removed. The workspace's .gitignore is honoured;
very large workspaces are skipped rather than slowed down.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import shutil
import subprocess

from .gpu import file_lock

MAX_FILES = 20_000
MAX_BYTES = 500_000_000         # copying a few videos or model files takes minutes, and a run waits for it
TURN = "before turn: "


def _alone(fn):
    """One at a time in a store: of two runs started together in a folder, the second had no undo point (12-31)."""
    @functools.wraps(fn)
    def one(self, *args):
        if self._held or not self.available:
            return fn(self, *args)
        os.makedirs(os.path.dirname(self.store), exist_ok=True)
        with file_lock(self.store + ".lock", timeout=120, busy="another task is saving this folder"):
            self._held = True
            try:
                return fn(self, *args)
            finally:
                self._held = False
    return one


class Checkpoints:
    def __init__(self, workspace: str, home: str):
        self.ws = os.path.realpath(workspace)
        key = hashlib.sha256(os.path.normcase(self.ws).encode()).hexdigest()[:16]
        self.store = os.path.join(home, "checkpoints", key)
        self.git_exe = shutil.which("git")
        self._held = False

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
        if not os.path.isfile(os.path.join(self.store, "HEAD")):
            os.makedirs(self.store, exist_ok=True)
            subprocess.run([self.git_exe, "init", "--bare", "-q", self.store], check=True,
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
            with open(os.path.join(self.store, "info", "exclude"), "a", encoding="utf-8") as f:
                f.write(".git/\n")

    def _bytes(self, files: list[str]) -> int:
        total = 0
        for f in files:
            with contextlib.suppress(OSError):           # deleted since the last snapshot, or a broken link
                total += os.lstat(os.path.join(self.ws, f)).st_size
        return total

    @_alone
    def snapshot(self, label: str) -> str | None:
        """Commit the workspace if it changed. Returns the commit id, or None."""
        if not self.available:
            return None
        self._init()
        listed = [f for f in self._git("ls-files", "-coz", "--exclude-standard").split("\0") if f]
        if len(listed) > MAX_FILES or self._bytes(listed) > MAX_BYTES:
            return None
        self._git("add", "-A")
        head = self._git("log", "-1", "--format=%s", check=False)
        unchanged = self._git("status", "--porcelain") == ""
        if unchanged and head and (head.startswith(TURN) or not label.startswith(TURN)):
            return None                                # a turn always gets a commit /undo can find
        self._git("commit", "-q", "--allow-empty", "-m", label[:200])
        return self._git("rev-parse", "HEAD").strip()

    @_alone
    def diff(self) -> str:
        """What changed since the last snapshot, new files included."""
        if not self.available or not os.path.isdir(self.store):
            return ""
        self._git("add", "-A")
        return self._git("diff", "--cached", "HEAD")

    @_alone
    def mark(self, label: str) -> str:
        """The files as they are now, as a commit to come back to; "" where nothing is kept."""
        sha = self.snapshot(label)
        if sha or not self.available or not os.path.isdir(self.store) or self._git("status", "--porcelain"):
            return sha or ""                           # not committed though changed: the folder is too large to keep
        return self._git("rev-parse", "HEAD", check=False).strip()

    @_alone
    def back_to(self, sha: str) -> None:
        """Every file of the workspace as it was at `sha`. What is there now is committed first."""
        if not sha or not self.available or self._git("cat-file", "-t", sha, check=False).strip() != "commit":
            raise LookupError("the files of that moment were not kept")
        self.snapshot("undo point")
        if self._git("status", "--porcelain"):
            raise LookupError("this folder has grown too large to put back")
        self._git("reset", "-q", "--hard", sha)

    def turns(self) -> list[tuple[str, str]]:
        if not self.available or not os.path.isdir(self.store):
            return []
        out = self._git("log", "--format=%H %s", check=False)
        return [(ln[:40], ln[41:]) for ln in out.splitlines() if ln[41:].startswith(TURN)]

    @_alone
    def undo(self) -> str:
        """Back to the workspace as it was before the last turn that changed it."""
        if not self.available:
            return "undo is not available (git not found)"
        self.snapshot("undo point")                    # keep what is being undone, just in case
        if self._git("status", "--porcelain"):
            return "cannot undo: this folder has grown too large to put back"
        tree_now = self._git("rev-parse", "HEAD^{tree}", check=False).strip()
        for sha, msg in self.turns():
            if self._git("rev-parse", f"{sha}^{{tree}}").strip() != tree_now:
                self._git("reset", "-q", "--hard", sha)
                return f"undone: the workspace is back to {msg[len(TURN):][:80]!r}"
        return "nothing to undo"


REVIEW = """[harness] Before you finish, check your work once. This is everything you changed:

```diff
{diff}
```

1. Read the request again. Does the change do all of it, for every case it names or implies? Does other code
   with the same flaw need the same change?
2. If you have not since your last edit, run the case from the request and the tests closest to the change.
3. Fix what is wrong, and remove leftovers such as debug output and scratch files.

Then give your final answer in full: the user does not see this check or what you wrote before it."""
REVIEW_CHARS = 12_000


def review_request(workspace: str, home: str) -> str:
    """The self-check for an agent that says it is done; empty when it changed nothing."""
    try:
        diff = Checkpoints(workspace, home).diff()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return ""
    if len(diff) > REVIEW_CHARS:
        diff = diff[:REVIEW_CHARS] + f"\n[... {len(diff) - REVIEW_CHARS} more characters]"
    return REVIEW.format(diff=diff.rstrip()) if diff.strip() else ""


def checkpoint(workspace: str, home: str, task: str) -> str:
    """Snapshot before an agent turn, and where to find it. Never lets a checkpoint problem stop the turn."""
    try:
        return Checkpoints(workspace, home).mark(TURN + " ".join(task.split())[:120])
    except Exception as e:                  # noqa: BLE001
        import sys
        print(f"checkpoint skipped: {e}", file=sys.stderr)
        return ""
