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

import json
import os
import shutil
import subprocess


def load(home: str) -> dict | None:
    p = os.path.join(home, "sandbox.json")
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.setdefault("bash", "C:/Program Files/Git/bin/bash.exe")
    cfg.setdefault("known_hosts", os.path.join(os.path.dirname(cfg["key"]), "sandbox_known_hosts"))
    return cfg


def _ssh(cfg: dict) -> list[str]:
    ssh = shutil.which("ssh") or "ssh"
    return [ssh, "-i", cfg["key"], "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"UserKnownHostsFile={cfg['known_hosts']}", "-o", "ConnectTimeout=10",
            "-o", "LogLevel=ERROR", f"{cfg['user']}@127.0.0.1"]


NO_WS = "__vaultone_no_workspace__"


def closed(cfg: dict, folders: list[str]) -> list[str]:
    """The folders the sandbox account cannot open (one SSH call). Unreachable sandbox = all of them."""
    folders = [f for f in dict.fromkeys(folders) if f and os.path.isdir(f)]
    if not folders:
        return []
    script = "".join(f"cd '{f.replace(chr(92), '/')}' 2>/dev/null || echo 'CLOSED {f}'\n" for f in folders)
    try:
        p = subprocess.run(_ssh(cfg) + [f"& '{cfg['bash']}' -s"], input=script, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
    except subprocess.TimeoutExpired:
        return folders
    if p.returncode == 255:
        return folders
    return [line[7:] for line in (p.stdout or "").splitlines() if line.startswith("CLOSED ")]


def run(cfg: dict, workspace: str, command: str, timeout: int) -> str:
    """Run one command as the sandbox account. The script goes on stdin, so no
    quoting survives two shells badly."""
    script = f"cd '{workspace.replace(chr(92), '/')}' || {{ echo {NO_WS}; exit 97; }}\n{command}\n"
    remote = f"& '{cfg['bash']}' -s"                 # the account's login shell is PowerShell
    try:
        p = subprocess.run(_ssh(cfg) + [remote], input=script, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as e:
        return f"[timed out after {timeout}s]\n{(e.stdout or '')}{(e.stderr or '')}"
    if p.returncode == 255:
        return f"[sandbox unreachable: nothing ran]\n{(p.stderr or '').strip()[:500]}"
    if p.returncode == 97 or NO_WS in (p.stdout or ""):  # PowerShell turns 97 into 1
        return f"[sandbox cannot open the workspace {workspace}: run scripts/sandbox-setup.ps1 again]"
    out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    return f"[exit {p.returncode}]\n{out}".rstrip()
