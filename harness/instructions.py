"""Instruction files, loaded the way other harnesses load them, unmodified.

AGENTS.md (agents.md spec): global ~/.vaultone/AGENTS.md, then every
directory from the repo root down to the working directory. Closer files are
appended later and take precedence; the user's prompt overrides all of them.

Per directory, AGENTS.override.md (Codex) wins over AGENTS.md, and with neither
the first fallback found is used:
CLAUDE.md (with @imports, max 4 hops), GEMINI.md, .cursorrules,
.github/copilot-instructions.md.

Identity / memory files (Hermes + OpenClaw layout): SOUL.md, USER.md,
MEMORY.md from the private home only (~/.vaultone/, or ~/.vaultone/memories/
like Hermes). The engine never reads personal files from a repository.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

FALLBACKS = ("CLAUDE.md", "GEMINI.md", ".cursorrules", os.path.join(".github", "copilot-instructions.md"))
MAX_IMPORT_HOPS = 4
MAX_FILE_CHARS = 60_000
_IMPORT_RE = re.compile(r"(?<![\w`/])@((?:~[/\\]|\.{1,2}[/\\]|/)?[\w.\-][\w./\\\-]*)")


def read_text(path: str) -> str:
    """A file somebody may have made by hand. Windows PowerShell's `echo KEY=1 > .env` writes UTF-16, and every command died of it (12-30).
    Windows also refuses a file in the instant it is replaced, and a reader that took that for "empty" saved the empty one: it is asked again."""
    for wait in (0.01, 0.05, 0.2, None):
        try:
            with open(path, "rb") as f:
                raw = f.read()
            break
        except PermissionError:
            if wait is None or os.path.isdir(path):
                raise
            time.sleep(wait)
    return raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", "replace").replace("\r\n", "\n")


def vaultone_home() -> str:
    return os.environ.get("VAULTONE_HOME") or os.path.join(os.path.expanduser("~"), ".vaultone")


def find_repo_root(start: str) -> str:
    d = os.path.realpath(start)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return os.path.realpath(start)
        d = parent


@dataclass
class Loaded:
    text: str = ""
    sources: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()[:MAX_FILE_CHARS]


def expand_imports(path: str, hops: int = 0, seen: set | None = None, out: Loaded | None = None) -> str:
    """CLAUDE.md `@path` imports, relative to the importing file, outside
    code spans/fences, max 4 hops, cycle-safe. Missing targets are left as text."""
    seen = seen if seen is not None else set()
    real = os.path.realpath(path)
    seen.add(os.path.normcase(real))
    text = _read(real)
    if hops >= MAX_IMPORT_HOPS:
        return text
    base = os.path.dirname(real)
    lines, in_fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        lines.append(line)
        if in_fence:
            continue
        scrubbed = re.sub(r"`[^`]*`", "", line)
        for m in _IMPORT_RE.finditer(scrubbed):
            target = os.path.expanduser(m.group(1))
            target = target if os.path.isabs(target) else os.path.join(base, target)
            key = os.path.normcase(os.path.realpath(target))
            if not os.path.isfile(target) or key in seen:
                continue
            if out is not None:
                out.sources.append(target)
            lines.append(f"\n<!-- imported from {m.group(1)} -->\n" + expand_imports(target, hops + 1, seen, out))
    return "\n".join(lines)


def _dir_chain(root: str, cwd: str) -> list[str]:
    root, cwd = os.path.realpath(root), os.path.realpath(cwd)
    chain, d = [], cwd
    while True:
        chain.append(d)
        if os.path.normcase(d) == os.path.normcase(root):
            break
        parent = os.path.dirname(d)
        if parent == d:          # cwd is not under root: only use cwd
            chain = [cwd]
            break
        d = parent
    return list(reversed(chain))


def instruction_file_for(d: str) -> str | None:
    for name in ("AGENTS.override.md", "AGENTS.md", *FALLBACKS):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def load_instructions(cwd: str, repo_root: str | None = None, home: str | None = None) -> Loaded:
    out = Loaded()
    home = home or vaultone_home()
    blocks = []
    g = os.path.join(home, "AGENTS.md")
    if os.path.isfile(g):
        blocks.append(("global AGENTS.md", g, _read(g)))
    root = repo_root or find_repo_root(cwd)
    for d in _dir_chain(root, cwd):
        p = instruction_file_for(d)
        if not p or (os.path.isfile(g) and os.path.normcase(os.path.realpath(p)) == os.path.normcase(os.path.realpath(g))):
            continue
        body = expand_imports(p, out=out) if os.path.basename(p) == "CLAUDE.md" else _read(p)
        blocks.append((os.path.relpath(p, root).replace("\\", "/"), p, body))
    if not blocks:
        return out
    out.sources = [b[1] for b in blocks] + out.sources
    parts = ["# Project instructions",
             "Files are listed from most general to most specific. When they conflict, the later "
             "(closer to the working directory) file wins; the user's own request overrides them all."]
    for label, _, body in blocks:
        parts.append(f"## {label}\n{body.strip()}")
    out.text = "\n\n".join(parts)
    return out


def _first(*paths: str) -> str | None:
    return next((p for p in paths if p and os.path.isfile(p)), None)


def identity_paths(home: str | None = None) -> dict[str, str | None]:
    """Personal identity files come only from the home (Hermes layout
    `memories/` accepted too). Nothing personal is read from a repo."""
    home = home or vaultone_home()
    return {name: _first(os.path.join(home, name), os.path.join(home, "memories", name))
            for name in ("SOUL.md", "USER.md", "MEMORY.md")}


def load_identity(home: str | None = None) -> Loaded:
    out = Loaded()
    titles = {"SOUL.md": "Who you are (SOUL.md)", "USER.md": "About the user (USER.md)",
              "MEMORY.md": "Memory (MEMORY.md)"}
    parts = []
    for name, p in identity_paths(home).items():
        if not p:
            continue
        body = _read(p).strip()
        if body:
            out.sources.append(p)
            parts.append(f"## {titles[name]}\n{body}")
    out.text = "\n\n".join(parts)
    return out
