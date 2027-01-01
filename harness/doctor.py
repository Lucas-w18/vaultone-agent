"""`vaultone doctor`: is everything this home needs in place and answering?

Each check returns a Check: ok, warn (works, with less) or fail (something the
user asked for will not work), plus one line on how to fix it. Nothing here
changes a file or sends a prompt to a model; secrets are checked for presence,
never printed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

OK, WARN, FAIL = "ok", "warn", "fail"
MIN_PYTHON = (3, 12)
MIN_FREE_GB = 20
TIMEOUT = 5


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""


def run(home: str, models_path: str, http: httpx.Client | None = None) -> list[Check]:
    from .setup import load_keys
    load_keys(home)
    h = http or httpx.Client(timeout=TIMEOUT)
    checks: list[tuple[str, Callable[[], list[Check]]]] = [
        ("python", _python), ("home", lambda: _home(home)), ("notes", lambda: _notes(home)), ("models", lambda: _models(models_path, h)),
        ("permissions", lambda: _rules(home)), ("agents", lambda: _agents(home)), ("mcp.json", lambda: _mcp(home)),
        ("media", lambda: _media(home)), ("GPU", _gpu), ("gateway", lambda: _gateway(h)), ("disk", lambda: _disk(home))]
    out: list[Check] = []
    for name, check in checks:
        try:
            out += check()
        except Exception as e:                      # a broken check is a finding, not a crash
            out.append(Check(name, FAIL, f"could not check: {type(e).__name__}: {e}"))
    return out


def _python() -> list[Check]:
    v = sys.version_info
    ok = v[:2] >= MIN_PYTHON
    return [Check("python", OK if ok else FAIL, f"{v.major}.{v.minor}.{v.micro}",
                  "" if ok else f"install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer")]


def _home(home: str) -> list[Check]:
    missing = [f for f in ("SOUL.md", "DELEGATION.md", "AGENTS.md") if not os.path.isfile(os.path.join(home, f))]
    if not os.path.isdir(home):
        return [Check("home", FAIL, f"{home} does not exist", "run `vaultone init`")]
    return [Check("home", WARN if missing else OK, home + (f" (missing {', '.join(missing)})" if missing else ""),
                  "run `vaultone init`: it adds missing files and never overwrites" if missing else "")]


def _notes(home: str) -> list[Check]:
    from . import notes
    bad = notes.faults(home)
    return [Check("notes", WARN if bad else OK, "; ".join(bad[:4]) or f"{len(notes.topics(home))} notes, every link leads somewhere",
                  f"edit them in {os.path.join(home, notes.DIR)}" if bad else "")]


def _models(models_path: str, http: httpx.Client) -> list[Check]:
    from .models import Registry
    from .setup import NO_MODEL, _apps
    reg = Registry.load(models_path)
    enabled = {n: m for n, m in reg.models.items() if m.enabled}
    if len(enabled) == 1 and (m := enabled.get(reg.default)) and m.model == NO_MODEL and (apps := _apps()):
        return [Check("models.yaml", OK, f"{models_path}: using {' and '.join(apps)}")]
    out = [Check("models.yaml", OK if enabled else FAIL,
                 f"{models_path}: {len(enabled)} enabled, default {reg.default or '-'}",
                 "" if enabled else "run `vaultone setup` to add a model")]
    for key in sorted({m.api_key_env for m in enabled.values() if m.api_key_env}):
        users = [n for n, m in enabled.items() if m.api_key_env == key]
        has = bool(os.environ.get(key))
        out.append(Check(f"key {key}", OK if has else FAIL, f"used by {', '.join(users)}",
                         "" if has else f"`vaultone setup --api-key ...` or set {key} in the environment"))
    servers: dict[tuple[str, str], list] = {}
    for m in enabled.values():
        if m.provider in ("ollama", "llamacpp") or _is_local(m.base_url):
            servers.setdefault((m.provider, m.base_url.rstrip("/")), []).append(m)
    for (provider, url), ms in servers.items():
        out.append(_server(provider, url, ms, http, default=reg.default))
    return out


def _is_local(url: str) -> bool:
    return (urlsplit(url).hostname or "") in ("localhost", "127.0.0.1", "::1")


def _server(provider: str, url: str, models: list, http: httpx.Client, default: str | None) -> Check:
    """One local model server: does it answer, and does it serve the models that point at it?"""
    name, forgets = f"server {url}", False
    try:
        if provider == "ollama":
            r = http.get(url + "/api/tags")
            served = {m["name"] for m in r.json().get("models", [])} | {m["model"] for m in r.json().get("models", [])}
        else:
            r = http.get(url + "/models")
            served = {m["id"] for m in r.json().get("data", [])}
            started = [(m.get("status") or {}).get("args") or [] for m in r.json().get("data", []) if m["id"] in {x.model for x in models}]
            forgets = any(started) and not any("--cache-disk" in a or "-cdisk" in a for a in started)
        r.raise_for_status()
    except (httpx.HTTPError, ValueError, KeyError) as e:
        needed = any(m.name == default for m in models)
        return Check(name, FAIL if needed else WARN, f"{provider} not answering ({type(e).__name__})",
                     f"start the {provider} server" + (" (llama.cpp: llama-server --models-preset ...)"
                                                     if provider == "llamacpp" else ""))
    want = {m.model for m in models}
    norm = {s.removesuffix(":latest") for s in served}
    missing = sorted(w for w in want if w.removesuffix(":latest") not in norm)
    if missing:
        return Check(name, WARN, f"{provider} up, {len(want) - len(missing)}/{len(want)} models served; "
                                 f"not served: {', '.join(missing[:5])}",
                     "pull or add them (ollama pull / a models.ini preset), or disable them in models.yaml")
    if forgets:
        return Check(name, WARN, f"{provider} up; a reloaded model reads every conversation again (a minute for a long one)",
                     "set cache-disk in its models.ini: docs/providers.md")
    return Check(name, OK, f"{provider} up, serves all {len(want)} models pointed at it")


def _rules(home: str) -> list[Check]:
    from delegation import Gate
    from delegation.rules import unread

    from .instructions import read_text
    p = os.path.join(home, "DELEGATION.md")
    if not os.path.isfile(p):
        return [Check("permissions", FAIL, "no DELEGATION.md: every tool call will ask", "run `vaultone init`")]
    rules = Gate(p, os.path.join(home, "workspace")).rules()
    counts = {d: sum(r.decision == d for r in rules) for d in ("do", "ask", "never")}
    if odd := unread(read_text(p)):
        return [Check("permissions", FAIL, f"{len(odd)} line(s) in DELEGATION.md hold nothing back: " + "; ".join(odd[:4]), "write each as `- tool: pattern` under ## Do, ## Ask or ## Never")]
    return [Check("permissions", OK, f"{len(rules)} rules: {counts['do']} do, {counts['ask']} ask, "
                                     f"{counts['never']} never")]


def _agents(home: str) -> list[Check]:
    from .agents import load_agents
    agents, warnings = load_agents(home)
    scheduled = sorted(n for n, a in agents.items() if a.task)
    out = [Check("agents", WARN if warnings else OK,
                 f"{len(agents)} loaded" + (f", on a schedule: {', '.join('@' + n for n in scheduled)}"
                                            if scheduled else ""),
                 "fix the files named below" if warnings else "")]
    out += [Check("agent file", WARN, w) for w in warnings]
    return out


def _mcp(home: str) -> list[Check]:
    from .mcp import Hub
    p = os.path.join(home, "mcp.json")
    if not os.path.isfile(p):
        return []
    hub = Hub(p)
    return [Check("mcp.json", WARN if hub.warnings else OK,
                  f"{len(hub.servers)} server(s): {', '.join(hub.servers) or '-'}"
                  + (f"; {'; '.join(hub.warnings)}" if hub.warnings else ""))]


def _media(home: str) -> list[Check]:
    from . import media
    from .paths import find_ffmpeg
    cfg = media.config(home)
    out = [Check("ComfyUI", OK if cfg else WARN, cfg["comfy_dir"] if cfg else "not found: no image or video tools",
                 "" if cfg else "`vaultone media` shows how to install it; or set comfy_dir in media.json")]
    ff = find_ffmpeg(cfg)
    out.append(Check("ffmpeg", OK if ff else WARN, ff or "not found: no ads or video edits",
                     "" if ff else "install ffmpeg and put it on PATH"))
    return out


def _gpu() -> list[Check]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return [Check("GPU", WARN, "no NVIDIA GPU found: local models run on the CPU, slowly")]
    q = subprocess.run([exe, "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=TIMEOUT)
    name, used, total = (x.strip() for x in q.stdout.splitlines()[0].split(","))
    return [Check("GPU", OK, f"{name}, {int(used) / 1024:.1f} of {int(total) / 1024:.1f} GB in use")]


def _gateway(http: httpx.Client) -> list[Check]:
    try:
        http.get("http://127.0.0.1:8765/")
    except httpx.HTTPError:
        return [Check("gateway", WARN, "not running: no phone app or scheduled agents",
                      "`vaultone serve` (or run it as a service)")]
    return [Check("gateway", OK, "answering on http://127.0.0.1:8765")]


def _disk(home: str) -> list[Check]:
    free = shutil.disk_usage(home if os.path.isdir(home) else os.path.expanduser("~")).free / 1e9
    low = free < MIN_FREE_GB
    return [Check("disk", WARN if low else OK, f"{free:.0f} GB free",
                  "free some space: models and renders need room" if low else "")]
