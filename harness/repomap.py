"""repo_map: a compact outline of a codebase (Aider-style, without tree-sitter).

Each source file is listed with its top-level definitions. Files are ranked
by how often their definitions are mentioned elsewhere in the repo, so the
code everything else leans on comes first. The output is capped so it fits
in a small model's context.
"""
from __future__ import annotations

import os
import re
import subprocess
from collections import Counter

MAX_CHARS = 12_000
MAX_FILES = 4_000
MAX_FILE_BYTES = 400_000
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target",
             ".mypy_cache", ".pytest_cache", ".tox", "vendor"}

_DEF = {
    ".py": r"^(?:async\s+)?(?:def|class)\s+(\w+)",
    ".js": r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?\s+(\w+)|class\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=)",
    ".go": r"^(?:func\s+(?:\([^)]*\)\s*)?(\w+)|type\s+(\w+))",
    ".rs": r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl(?:<[^>]*>)?)\s+(\w+)",
    ".java": r"^\s*(?:public|protected|private)?\s*(?:static\s+)?(?:final\s+)?(?:abstract\s+)?(?:class|interface|enum|record)\s+(\w+)",
    ".rb": r"^\s*(?:def|class|module)\s+([\w.]+)",
    ".php": r"^\s*(?:function|class|interface|trait)\s+(\w+)",
    ".c": r"^[A-Za-z_][\w\s\*]*?\b(\w+)\s*\([^;]*$",
}
for ext, base in ((".ts", ".js"), (".tsx", ".js"), (".jsx", ".js"), (".mjs", ".js"), (".cs", ".java"),
                  (".kt", ".java"), (".swift", ".java"), (".h", ".c"), (".cpp", ".c"), (".hpp", ".c"), (".cc", ".c")):
    _DEF[ext] = _DEF[base]
_RX = {k: re.compile(v, re.M) for k, v in _DEF.items()}
_WORD = re.compile(r"[A-Za-z_]\w{2,}")


def _files(root: str) -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=root, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=30, stdin=subprocess.DEVNULL)
        if out.returncode == 0 and out.stdout.strip():
            return [f for f in out.stdout.splitlines() if os.path.splitext(f)[1] in _RX][:MAX_FILES]
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
        found += [os.path.relpath(os.path.join(d, f), root).replace("\\", "/") for f in files
                  if os.path.splitext(f)[1] in _RX]
        if len(found) >= MAX_FILES:
            break
    return found[:MAX_FILES]


def _scan(root: str) -> tuple[dict[str, list[str]], dict[str, set]]:
    """Each source file's definitions and the words it uses."""
    defs: dict[str, list[str]] = {}
    words: dict[str, set] = {}
    for rel in _files(root):
        p = os.path.join(root, rel)
        try:
            if os.path.getsize(p) > MAX_FILE_BYTES:
                continue
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        names = [next(g for g in m.groups() if g) for m in _RX[os.path.splitext(rel)[1]].finditer(text)
                 if any(m.groups())]
        defs[rel] = list(dict.fromkeys(n for n in names if not n.startswith("__")))
        words[rel] = set(_WORD.findall(text))
    return defs, words


def _users(defs: dict[str, list[str]], words: dict[str, set]) -> Counter:
    """File -> how many other files use its distinctive symbols."""
    df: Counter = Counter()                       # word -> files that mention it
    for ws in words.values():
        df.update(ws)
    common = max(3, len(defs) // 5)               # names like run/load/get say nothing about structure
    owner: dict[str, set] = {}                    # distinctive symbol -> files that define it
    for rel, names in defs.items():
        for n in names:
            if len(n) >= 4 and df[n] <= common:
                owner.setdefault(n, set()).add(rel)
    users: Counter = Counter()
    for rel, ws in words.items():
        for f in {f for n in ws & owner.keys() for f in owner[n]} - {rel}:
            users[f] += 1
    return users


def build(root: str, max_chars: int = MAX_CHARS) -> str:
    defs, words = _scan(root)
    if not defs:
        return "(no source files found)"
    users = _users(defs, words)
    lines, used = [], 0
    for rel in sorted(defs, key=lambda r: (-users[r], r)):
        line = f"{rel}: {', '.join(defs[rel][:25])}" if defs[rel] else rel
        if used + len(line) > max_chars:
            lines.append(f"[… {len(defs) - len(lines)} more files]")
            break
        lines.append(line)
        used += len(line) + 1
    return f"{len(defs)} source files, most-referenced first:\n" + "\n".join(lines)
