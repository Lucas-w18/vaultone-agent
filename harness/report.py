"""`vaultone report`: what somebody needs to know to help, ready to paste into an issue.

The computer, the versions, the model, what `doctor` found and the end of the model server's log when it has errors. Names of
people, folders, agents and connectors, addresses, keys and conversations stay out. It is printed, never sent.
"""
from __future__ import annotations

import contextlib
import getpass
import os
import platform
import re
import time
import traceback
from importlib import metadata
from urllib.parse import urlsplit

from . import doctor, engine, pick
from .instructions import read_text
from .state import _atomic_write

ISSUES = "https://github.com/Lucas-w18/vaultone-agent/issues/new?template=bug_report.yml"
PRIVATE = ("agents", "mcp.json", "gateway", "home")          # their details name things of the person: only how they are is told
HIDE = ((r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>"), (r"\b(?!127\.0\.0\.1\b)\d{1,3}(?:\.\d{1,3}){3}\b", "<address>"), (r"\b[\w-]+\.ts\.net\b", "<address>"),
        (r"\b(?:sk|hf|ghp|gho|pypi|xox\w|AKIA)[-_][\w-]{6,}", "<key>"), (r"(?i)(bearer|token|key|password|secret)([\"'=: ]+)[^\s\"',]{6,}", r"\1\2<hidden>"),
        (r"\b[A-Za-z0-9_-]{40,}\b", "<long code>"))


def clean(text: str, home: str = "") -> str:
    for path in filter(None, (home, os.path.expanduser("~"))):
        for p in {path, path.replace("\\", "/"), path.replace("/", "\\"), path.replace("\\", "\\\\")}:
            text = re.sub(re.escape(p), "~", text, flags=re.I)
    names = {platform.node()}
    with contextlib.suppress(OSError, KeyError, ImportError):
        names.add(getpass.getuser())
    for n in names:
        if len(n) > 2:
            text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", "<name>", text, flags=re.I)
    for rx, to in HIDE:
        text = re.sub(rx, to, text)
    return text


def _models(path: str) -> list[str]:
    from .models.client import Registry
    out = []
    for name, m in Registry.load(path).models.items():
        local = urlsplit(m.base_url or "").hostname in ("127.0.0.1", "localhost")
        out.append(f"{name}: {m.provider} {m.model} ({'on this computer' if local else 'elsewhere'}, {m.context_length} context)")
    return out[:8]


def _log(home: str) -> list[str]:
    try:
        with open(os.path.join(engine.folder(home), "server.log"), encoding="utf-8", errors="replace") as f:
            rows = f.read()[-200_000:].splitlines()
    except OSError:
        return []
    return [re.sub(r"^(\[\d+\] )?[\d.]+ ", "", r)[:220] for r in rows if re.search(r"\berror\b|failed|unable|cannot|out of memory|abort", r, re.I)][-12:]


def keep_error(home: str, doing: str) -> None:
    """The error being handled, in <home>/errors.log. It stood only in a log that every start of the app overwrites (12-31)."""
    path = os.path.join(home, "errors.log")
    with contextlib.suppress(OSError):
        before = read_text(path)[-100_000:] if os.path.isfile(path) else ""
        _atomic_write(path, f"{before}{time.strftime('%Y-%m-%d %H:%M:%S')} {doing}\n{traceback.format_exc()}\n")


def _errors(home: str) -> list[str]:
    """When and where in our code, and the kind of error: its words may quote a chat."""
    try:
        parts = re.split(r"(?m)^(?=\d{4}-\d\d-\d\d \d\d:\d\d:\d\d )", read_text(os.path.join(home, "errors.log")))
    except OSError:
        return []
    out = []
    for p in parts[-5:]:
        at, kind = re.findall(r'File ".*[\\/]((?:harness|delegation)[\\/][^"]+)", line (\d+)', p), re.findall(r"(?m)^([A-Za-z_][\w.]*)(?::|$)", p)
        if at and kind:
            out.append(f"- {p[:16]} {kind[-1]} at {at[-1][0]}:{at[-1][1]}")
    return out


def text(home: str, models_path: str) -> str:
    try:
        version = metadata.version("vaultone")
    except metadata.PackageNotFoundError:
        version = "from source"
    out = [f"VaultOne {version}, Python {platform.python_version()}, {platform.system()} {platform.release()} {platform.machine()}", pick.look().words()]
    if exe := engine._read(home).get("exe"):
        out.append("llama.cpp " + (re.search(r"[\\/](b\d+)[\\/]", exe) or ["", "unknown"])[1])
    try:
        out += ["", "Models", *("- " + m for m in _models(models_path))]
    except (OSError, ValueError, KeyError) as e:
        out.append(f"- models.yaml can't be read: {type(e).__name__}")
    out += ["", "Checks"]
    for c in doctor.run(home, models_path):
        out.append(f"- {c.status:4} {c.name}" + ("" if c.name.startswith(PRIVATE) else f": {c.detail}"))
    if errors := _errors(home):
        out += ["", "Last errors of the app", *errors]
    if log := _log(home):
        out += ["", "Model server", *log]
    return clean("\n".join(out), home)


def show(home: str, models_path: str, say=print) -> int:
    say("```\n" + text(home, models_path) + "\n```")
    say(f"\nRead it through, then paste it here with what you did and what happened:\n{ISSUES}\nNothing was sent.")
    return 0
