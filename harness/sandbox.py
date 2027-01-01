"""OS sandbox for agent commands: `bash` runs as a separate, limited Windows
account (made by scripts/sandbox-setup.ps1) instead of as you.

<home>/sandbox.json:
    {"user": "vaultone-agent", "key": "C:/Users/<you>/.vaultone/ops/sandbox_key",
     "bash": "C:/Program Files/Git/bin/bash.exe"}

The command reaches that account over SSH on 127.0.0.1 (its key only works
from this PC) and runs in Git Bash, so agents write the same commands as
before. That account can use the GPU, the internet, Python, git and pip,
and read and write its workspaces, but not your files, the harness code,
its rules, or system settings.

No sandbox.json = commands run as you, as before. If the file exists but
the sandbox does not answer, commands fail closed: nothing runs as you.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import subprocess
import time

from . import shell
from .instructions import read_text
from .models import ConfigError

GRACE = 20             # seconds the connection may take on top of the command's own limit


def load(home: str) -> dict | None:
    p = os.path.join(home, "sandbox.json")
    if not os.path.isfile(p):
        return None
    try:
        cfg = json.loads(read_text(p))
        return {"bash": "C:/Program Files/Git/bin/bash.exe", "known_hosts": os.path.join(os.path.dirname(cfg["key"]), "sandbox_known_hosts"), "user": cfg["user"], **cfg}
    except (ValueError, LookupError, TypeError) as e:              # no commands then: without the sandbox they would run as the person
        raise ConfigError(f"{p} can't be used ({type(e).__name__}: {e}). Correct it, or take it away to run commands without the sandbox.") from None


def _ssh(cfg: dict) -> list[str]:
    ssh = shutil.which("ssh") or "ssh"
    return [ssh, "-i", cfg["key"], "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"UserKnownHostsFile={cfg['known_hosts']}", "-o", "ConnectTimeout=10",
            "-o", "LogLevel=ERROR", f"{cfg['user']}@127.0.0.1"]


NO_WS = "__vaultone_no_workspace__"


def _quote(path: str) -> str:
    return "'" + path.replace("'", "'\"'\"'") + "'"


def closed(cfg: dict, folders: list[str]) -> list[str]:
    """The folders the sandbox account cannot open (one SSH call). Unreachable sandbox = all of them."""
    folders = [f for f in dict.fromkeys(folders) if f and os.path.isdir(f)]
    if not folders:
        return []
    script = "".join(f"cd {_quote(f.replace(chr(92), '/'))} 2>/dev/null || echo {_quote('CLOSED ' + f)}\n" for f in folders)
    try:
        p = subprocess.run(_ssh(cfg) + [f"& '{cfg['bash']}' -s"], input=script, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
    except subprocess.TimeoutExpired:
        return folders
    if p.returncode == 255:
        return folders
    return [line[7:] for line in (p.stdout or "").splitlines() if line.startswith("CLOSED ")]


def run(cfg: dict, workspace: str, command: str, timeout: int) -> str:
    """Run one command as the sandbox account. The script goes on stdin, so no quoting survives two shells badly; the
    exit code comes back in the text, because the PowerShell in between reports every failure as 1."""
    started, mark = time.monotonic(), f"__vaultone_{secrets.token_hex(6)}"
    script = f"cd {_quote(workspace.replace(chr(92), '/'))} || {{ echo {NO_WS}; exit 97; }}\n{shell.wrapped(command, timeout, mark)}"
    remote = f"& '{cfg['bash']}' -s"                 # the account's login shell is PowerShell
    code, text, path = shell.execute(_ssh(cfg) + [remote], timeout + GRACE, stdin=script, last=mark)
    with contextlib.suppress(OSError):
        os.unlink(path)
    if got := shell.unwrap(text, mark):
        code, out, there = got
        return shell.report(None if code in (124, 137) and time.monotonic() - started >= timeout else code, out, there, timeout,
                            time.monotonic() - started)
    if NO_WS in text or code == 97:
        return (f"[the sandbox account may not open {workspace}. It works in agent folders (`workspace:` in an agent "
                "file, opened by scripts/sandbox-setup.ps1), not in code folders the owner closed. Nothing ran.]")
    if code == 255:
        return f"[sandbox unreachable: nothing ran]\n{text.strip()[:500]}"
    return shell.report(code, text, path, timeout)
