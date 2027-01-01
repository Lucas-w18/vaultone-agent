"""`vaultone bring`: use what you already have. Looks where other tools keep things and plugs them in on a yes.

    skills        Claude Code's and the shared ~/.agents/skills are read as they are, always
    connectors    MCP servers of Claude Code, Claude Desktop, Cursor, Codex, Gemini and VS Code -> <home>/mcp.json
    agents        Claude Code's ~/.claude/agents/*.md -> <home>/agents/
    instructions  ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md, ~/.gemini/GEMINI.md -> <home>/AGENTS.md
    models        GGUF files LM Studio keeps -> the list of llama.cpp, without a copy

Nothing of theirs is changed, nothing here is replaced, and what comes in goes through the gate like everything else. A
password written into another tool's settings goes to <home>/.env, not into mcp.json. Logins are never read.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass, field

TEXTS = (("Claude Code", ".claude/CLAUDE.md"), ("Codex", ".codex/AGENTS.md"), ("Gemini", ".gemini/GEMINI.md"))


@dataclass
class Found:
    skills: int = 0
    connectors: dict[str, tuple[str, dict]] = field(default_factory=dict)       # name -> (from, settings)
    agents: list[str] = field(default_factory=list)
    texts: list[tuple[str, str]] = field(default_factory=list)                 # (from, file)
    models: list[str] = field(default_factory=list)

    def new(self) -> bool:
        return bool(self.connectors or self.agents or self.texts or self.models)

    def words(self) -> list[str]:
        out = [f"{self.skills} skills (used as they are)"] if self.skills else []
        if self.connectors:
            out.append(f"{len(self.connectors)} connectors: " + ", ".join(f"{n} ({w})" for n, (w, _) in self.connectors.items()))
        if self.agents:
            out.append(f"{len(self.agents)} agents: " + ", ".join(os.path.basename(a)[:-3] for a in self.agents))
        if self.texts:
            out.append("your instructions from " + " and ".join(w for w, _ in self.texts))
        if self.models:
            out.append(f"{len(self.models)} models: " + ", ".join(os.path.basename(m)[:-5] for m in self.models[:5]) + (" ..." if len(self.models) > 5 else ""))
        return out


def _load(path: str) -> dict:
    try:
        if path.endswith(".toml"):
            with open(path, "rb") as f:
                return tomllib.load(f)
        with open(path, encoding="utf-8-sig") as f:
            got = json.load(f)
            return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _servers(user: str) -> list[tuple[str, dict]]:
    apps = os.environ.get("APPDATA") or os.path.join(user, "AppData", "Roaming") if os.name == "nt" else os.path.join(user, "Library", "Application Support") if sys.platform == "darwin" else os.path.join(user, ".config")
    if not os.path.realpath(apps).startswith(os.path.realpath(user)):
        apps = os.path.join(user, "AppData", "Roaming")
    return [("Claude Code", _load(os.path.join(user, ".claude.json")).get("mcpServers") or {}),
            ("Claude Desktop", _load(os.path.join(apps, "Claude", "claude_desktop_config.json")).get("mcpServers") or {}),
            ("Cursor", _load(os.path.join(user, ".cursor", "mcp.json")).get("mcpServers") or {}),
            ("Codex", _load(os.path.join(user, ".codex", "config.toml")).get("mcp_servers") or {}),
            ("Gemini", _load(os.path.join(user, ".gemini", "settings.json")).get("mcpServers") or {}),
            ("VS Code", _load(os.path.join(apps, "Code", "User", "mcp.json")).get("servers") or {})]


def _known_text(home: str) -> str:
    try:
        with open(os.path.join(home, "AGENTS.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def look(home: str, user: str | None = None) -> Found:
    from . import engine
    user, out = user or os.path.expanduser("~"), Found()
    out.skills = sum(len(glob.glob(os.path.join(user, d, "skills", "*", "SKILL.md"))) for d in (".claude", ".agents"))
    have = _load(os.path.join(home, "mcp.json")).get("mcpServers") or {}
    for where, servers in _servers(user):
        if not isinstance(servers, dict):
            continue
        for name, s in servers.items():
            if isinstance(s, dict) and (s.get("command") or s.get("url") or s.get("httpUrl")) and name not in have and s.get("enabled", True) and not s.get("disabled"):
                out.connectors.setdefault(name, (where, s))
    out.agents = [a for a in sorted(glob.glob(os.path.join(user, ".claude", "agents", "*.md"))) if not os.path.exists(os.path.join(home, "agents", os.path.basename(a)))]
    mine = _known_text(home)
    for where, rel in TEXTS:
        p = os.path.join(user, rel)
        if os.path.isfile(p) and 0 < os.path.getsize(p) < 40_000 and f"## From {where}\n" not in mine:
            out.texts.append((where, p))
    listed = engine.listed(home)
    for root in (os.path.join(user, ".lmstudio", "models"), os.path.join(user, ".cache", "lm-studio", "models")):
        for p in sorted(glob.glob(os.path.join(glob.escape(root), "*", "*", "*.gguf"))):
            if not re.search(r"mmproj|-0000[2-9]-of-|-000[1-9]\d-of-", os.path.basename(p), re.I) and p.replace("\\", "/") not in listed:
                out.models.append(p)
    return out


def _hide(home: str, name: str, values: dict) -> dict:
    """Settings with their literal values moved to <home>/.env and named here."""
    from .setup import save_key
    out = {}
    for k, v in values.items():
        v = str(v)
        if "${" in v or not v:
            out[k] = v
            continue
        head = "Bearer " if v.startswith("Bearer ") else ""
        var = re.sub(r"[^A-Z0-9]+", "_", f"MCP_{name}_{k}".upper())
        save_key(home, var, v[len(head):])
        os.environ[var] = v[len(head):]
        out[k] = f"{head}${{{var}}}"
    return out


def take(home: str, f: Found, say=print) -> None:
    from . import engine
    if f.connectors:
        path = os.path.join(home, "mcp.json")
        conf = _load(path)
        if not isinstance(conf.get("mcpServers", {}), dict) or (not conf and os.path.isfile(path) and os.path.getsize(path) > 2):
            say(f"{path} can't be read, so it stays as it is and no connectors were added. Mend it and try again.")
            f.connectors = {}
        mine = conf.setdefault("mcpServers", {})
        for name, (_, s) in f.connectors.items():
            url = s.get("url") or s.get("httpUrl")
            mine[name] = {"type": "http", "url": url} if url else {"command": s["command"], "args": list(s.get("args") or [])}
            for theirs, ours in (("env", "env"), ("headers", "headers"), ("http_headers", "headers")):
                if isinstance(s.get(theirs), dict) and s[theirs]:
                    mine[name][ours] = _hide(home, name, s[theirs])
        if f.connectors:
            with open(path, "w", encoding="utf-8") as out:
                json.dump(conf, out, indent=2)
    for a in f.agents:
        os.makedirs(os.path.join(home, "agents"), exist_ok=True)
        shutil.copyfile(a, os.path.join(home, "agents", os.path.basename(a)))
    for where, p in f.texts:
        with open(p, encoding="utf-8", errors="replace") as src, open(os.path.join(home, "AGENTS.md"), "a", encoding="utf-8") as out:
            out.write(f"\n## From {where}\n\n{src.read().strip()}\n")
    for m in f.models:
        eyes = glob.glob(os.path.join(glob.escape(os.path.dirname(m)), "*mmproj*.gguf"))
        engine.enlist(home, re.sub(r"[^a-z0-9.]+", "-", os.path.basename(m)[:-5].lower()).strip("-"), m, eyes[0] if eyes else "", "from LM Studio")
    say("Plugged in. Connectors and agents ask before they act, like everything else.")


def offer(home: str, q, say=print, quiet: bool = False) -> int:
    f = look(home)
    if not f.new():
        if not quiet:
            say("Nothing new found." + (f" Your {f.skills} skills are in use." if f.skills else ""))
        return 0
    say("\nAlready on this PC:\n" + "\n".join("  " + w for w in f.words()))
    if not q("Use them here too? [Y/n]").lower().startswith("n"):
        take(home, f, say)
    return 0
