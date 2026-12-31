"""Teach a task by doing it once: what was clicked and filled in on this PC becomes a message the agent makes a skill of. Nothing is kept on disk."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from pathlib import Path

MINUTES = 10
MOST = 200                      # steps in the message; a task longer than this is several tasks
_START = r"""
$ErrorActionPreference='Stop'
$w=[Runtime.InteropServices.RuntimeEnvironment]::GetRuntimeDirectory()+'WPF\'
Add-Type -Path .\desktop.cs,.\teach.cs -ReferencedAssemblies ($w+'WindowsBase.dll'),($w+'UIAutomationClient.dll'),($w+'UIAutomationTypes.dll'),System.Drawing,System.Web.Extensions
"""
# a key pasted into a normal field, a card number: the message goes to a model
_PRIVATE = re.compile(r"(?=\S*\d)(?=\S*[A-Za-z])[A-Za-z0-9_\-.]{24,}|\b(?:\d[ -]?){13,19}\b")
ASK = """I showed you a task on my PC. Learn it as a skill.

What I did (texts I typed are examples):
{steps}

First say in one or two sentences what this task is for and what changes from time to time, and ask me if that is unclear. Then save it with skill_write: when to use it, what to ask me for, the steps, how to see that it worked. Web pages go through the browser tool, other programs through the desktop tool; where a file, a command or a web address does the same more safely, use that."""


def powershell(script: str) -> subprocess.Popen:
    exe = Path(os.environ["SYSTEMROOT"], "System32/WindowsPowerShell/v1.0/powershell.exe")
    return subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-Mta", "-Command", _START + script], cwd=Path(__file__).parent, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def lines(steps: list[dict]) -> str:
    """The steps in words, one a line, under the window they happened in."""
    out: list[str] = []
    last, n = None, 0
    for s in steps:
        name = f' "{s["name"]}"' if s.get("name") else ""
        if s["did"] == "window":
            out.append(f'In {s["program"]}, window "{s["title"]}":')
            last = None
            continue
        if s == last and s["did"] == "click":
            out[-1] = out[-1].replace(". Click", ". Double-click", 1)
            last = None
            continue
        last, n = s, n + 1
        if n > MOST:
            out.append(f"[cut after {MOST} steps]")
            break
        value = _PRIVATE.sub("[left out: looks like a key or a card number]", s.get("value") or "")
        out.append(f"{n}. " + {"click": f"Click {s.get('kind', '').lower() or 'something'}{name}", "type": f"Fill in{name or ' a field'}: {value}",
                               "password": "Click a password field (what I typed there was not read)", "key": f"Press {s.get('name')}"}[s["did"]])
    return "\n".join(out)


class Teacher:
    """One recording at a time. It ends with stop() or by itself after MINUTES."""

    def __init__(self, start=lambda: powershell(f"[Desktop]::Watch({MINUTES})")):
        self._start, self._lock = start, threading.Lock()
        self._process: subprocess.Popen | None = None
        self._steps: list[dict] = []
        self._reader: threading.Thread | None = None

    @property
    def on(self) -> bool:
        """Also when its time is up and nobody has taken the result yet."""
        return self._process is not None

    def start(self) -> None:
        with self._lock:
            if self.on and self._process.poll() is None:
                raise ValueError("already watching")
            self._close()
            p = self._process = self._start()
            self._steps = steps = []
            if b"ready" not in p.stdout.readline():
                self._close()
                raise RuntimeError("Windows does not let me watch the screen right now")
            self._reader = threading.Thread(target=lambda: steps.extend(json.loads(line) for line in p.stdout), daemon=True)
            self._reader.start()

    def stop(self) -> str:
        """The message for the chat, or "" when nothing was done."""
        with self._lock:
            if self._process is None:
                return ""
            self._process.stdin.close()
            self._reader.join(5)
            self._close()
            steps, self._steps = self._steps, []
        return ASK.format(steps=lines(steps)) if any(s["did"] != "window" for s in steps) else ""

    def _close(self) -> None:
        if p := self._process:
            p.kill()
            p.wait()
            for f in (p.stdin, p.stdout):
                f.close()
        self._process = None
