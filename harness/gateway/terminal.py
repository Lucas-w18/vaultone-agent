"""The owner's terminal on the phone: a real shell on this PC, as the owner, in the browser.

Off unless <home>/terminal.json says {"enabled": true}. That file is host-protected, so no agent can switch it on,
and no agent tool reaches this: it answers only the logged-in phone, through the gateway's token, Host and CSRF
checks. The shell runs in a pseudo-terminal, so full-screen and interactive programs work, and it keeps running
when the phone goes away: opening the page again shows it as it is. Openings are logged to
<home>/ops/logs/terminal.log; what is typed is not, since that includes passwords.
"""
from __future__ import annotations

import codecs
import contextlib
import json
import os
import shutil
import subprocess
import threading
import time

SCROLLBACK = 400_000          # characters kept for a phone that connects again
MAX_INPUT = 32_000


class TerminalError(Exception):
    pass


def enabled(home: str) -> bool:
    try:
        with open(os.path.join(home, "terminal.json"), encoding="utf-8") as f:
            return json.load(f).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


class Terminal:
    def __init__(self, home: str):
        self.home = home
        self._changed = threading.Condition()
        self._pty = None
        self._out = ""
        self._dropped = 0                    # characters cut from the front, so offsets stay valid

    def _check(self) -> None:
        if not enabled(self.home):
            raise TerminalError('the terminal is off: put {"enabled": true} in terminal.json in the VaultOne home')

    def open(self, cols: int, rows: int) -> dict:
        """Start the shell, or fit the running one to this screen."""
        self._check()
        cols, rows = max(20, min(cols, 400)), max(5, min(rows, 200))
        with self._changed:
            fresh = self._pty is None
            if fresh:
                self._pty = _start(cols, rows)
                self._dropped += len(self._out)
                self._out = ""
                threading.Thread(target=self._pump, args=(self._pty,), daemon=True, name="terminal").start()
                self._log("opened")
            else:
                self._pty.resize(cols, rows)
        return {"start": self._dropped, "fresh": fresh}

    def write(self, text: str) -> dict:
        self._check()
        with self._changed:
            shell = self._pty
        if shell is None:
            raise TerminalError("the shell has ended")
        if len(text) > MAX_INPUT:
            raise TerminalError(f"paste at most {MAX_INPUT} characters at a time")
        shell.write(text)
        return {"ok": True}

    def output(self, after: int, wait: float = 0) -> dict:
        """What came after this offset, waiting up to `wait` seconds for something new."""
        self._check()
        with self._changed:
            self._changed.wait_for(lambda: self._pty is None or self._dropped + len(self._out) > after, wait)
            return {"text": self._out[max(after - self._dropped, 0):], "next": self._dropped + len(self._out),
                    "running": self._pty is not None}

    def close(self) -> dict:
        with self._changed:
            shell = self._pty
        if shell is not None:
            shell.kill()
        return {"ok": True}

    def _pump(self, shell) -> None:
        while text := shell.read():
            with self._changed:
                self._out += text
                if len(self._out) > SCROLLBACK:
                    cut = len(self._out) - SCROLLBACK
                    self._out, self._dropped = self._out[cut:], self._dropped + cut
                self._changed.notify_all()
        with self._changed:
            self._pty = None
            self._changed.notify_all()
        self._log("closed")

    def _log(self, line: str) -> None:
        d = os.path.join(self.home, "ops", "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "terminal.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}  {line}\n")


def _start(cols: int, rows: int) -> _WindowsShell | _PosixShell:
    env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor"}
    return (_WindowsShell if os.name == "nt" else _PosixShell)(cols, rows, os.path.expanduser("~"), env)


class _WindowsShell:
    def __init__(self, cols: int, rows: int, cwd: str, env: dict):
        try:
            from winpty import PtyProcess
        except ImportError:
            raise TerminalError('the terminal needs one more package: pip install "vaultone[terminal]"') from None
        import ctypes
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)   # a service starts with Ctrl-C ignored, and passes it on
        shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        self._p = PtyProcess.spawn([shell, "-NoLogo"], cwd=cwd, env=env, dimensions=(rows, cols))

    def read(self) -> str:
        """The next output; empty when the shell has ended."""
        while True:
            try:
                text = self._p.read(65536)
            except (EOFError, OSError):
                return ""
            if text:
                return text

    def write(self, text: str) -> None:
        self._p.write(text)

    def resize(self, cols: int, rows: int) -> None:
        self._p.setwinsize(rows, cols)

    def kill(self) -> None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self._p.pid)], capture_output=True,
                       stdin=subprocess.DEVNULL, check=False)


class _PosixShell:
    def __init__(self, cols: int, rows: int, cwd: str, env: dict):
        import pty
        self._fd, child = pty.openpty()
        try:
            self.resize(cols, rows)
            shell = env.get("SHELL") or shutil.which("bash") or "/bin/sh"
            self._p = subprocess.Popen([shell, "-i"], cwd=cwd, env=env, stdin=child, stdout=child, stderr=child,
                                       start_new_session=True)
        except BaseException:
            os.close(self._fd)
            raise
        finally:
            os.close(child)
        self._decode = codecs.getincrementaldecoder("utf-8")(errors="replace").decode

    def read(self) -> str:
        while True:
            try:
                data = os.read(self._fd, 65536)
            except OSError:                  # Linux: the shell closed its side
                data = b""
            if not data:
                self._p.wait()
                os.close(self._fd)
                return ""
            if text := self._decode(data):
                return text

    def write(self, text: str) -> None:
        data = text.encode()
        while data:
            data = data[os.write(self._fd, data):]

    def resize(self, cols: int, rows: int) -> None:
        import fcntl
        import struct
        import termios
        fcntl.ioctl(self._fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def kill(self) -> None:
        import signal
        with contextlib.suppress(ProcessLookupError, PermissionError):      # PermissionError: what a Mac says of a shell that is just ending
            os.killpg(self._p.pid, signal.SIGKILL)
