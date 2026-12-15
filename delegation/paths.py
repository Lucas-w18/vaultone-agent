"""Path normalization for the delegation gate.

Every decision about a path is made on where it REALLY lands: symlinks and
".." resolved, Windows quirks (case, trailing dots/spaces, NTFS stream
suffixes, \\\\?\\ prefixes) folded away, then compared component-wise —
never with str.startswith (v1's _safe_path bug: C:\\dev\\x accepted
C:\\dev\\x2).
"""
from __future__ import annotations

import ntpath
import os
import re

IS_WINDOWS = os.name == "nt"

_STREAM_RE = re.compile(r":[^\\/]*$")          # NTFS "file:stream" / "file::$DATA"
_DEVICE_PREFIXES = ("\\\\?\\", "\\\\.\\", "//?/", "//./")


def _strip_windows_quirks(p: str) -> str:
    for pre in _DEVICE_PREFIXES:
        if p.startswith(pre):
            p = p[len(pre):]
            if p.upper().startswith("UNC\\"):
                p = "\\\\" + p[4:]
            break
    drive, rest = ntpath.splitdrive(p)
    parts = re.split(r"[\\/]", rest)
    cleaned = []
    for i, part in enumerate(parts):
        if i == len(parts) - 1:
            part = _STREAM_RE.sub("", part)       # "DELEGATION.md::$DATA" -> "DELEGATION.md"
        if part not in (".", ".."):
            part = part.rstrip(" .")               # "DELEGATION.md. " -> "DELEGATION.md"
        cleaned.append(part)
    return drive + "/".join(cleaned)


def expand(p: str) -> str:
    """User + env expansion, Windows quirk stripping. Not yet resolved."""
    p = os.path.expandvars(os.path.expanduser(str(p).strip().strip("\"'")))
    if IS_WINDOWS:
        p = _strip_windows_quirks(p)
    return p


def resolve(p: str, base: str) -> str:
    """Absolute, symlink-resolved path of `p` interpreted relative to `base`."""
    p = expand(p)
    if not os.path.isabs(p):
        p = os.path.join(base, p)
    return os.path.realpath(p)


def key(abs_path: str) -> str:
    """Comparison key: forward slashes, case-folded on Windows."""
    k = os.path.normpath(abs_path).replace("\\", "/")
    return k.casefold() if IS_WINDOWS else k


def is_within(child_abs: str, parent_abs: str) -> bool:
    c, p = key(child_abs), key(parent_abs)
    # Component-wise: the parent plus a separator must prefix the child.
    # ("c:/dev/ws2/x" does not start with "c:/dev/ws/".)
    return c == p or c.startswith(p.rstrip("/") + "/")


def relative_to(child_abs: str, parent_abs: str) -> str | None:
    """Posix-style relative path if child is inside parent, else None."""
    if not is_within(child_abs, parent_abs):
        return None
    rel = os.path.relpath(child_abs, parent_abs).replace("\\", "/")
    rel = "" if rel == "." else rel
    return rel.casefold() if IS_WINDOWS else rel


def path_glob_to_regex(glob: str) -> re.Pattern:
    """`**` = any number of segments (incl. zero), `*` = within one segment,
    `?` = one char, `[...]` classes passed through."""
    g = glob.replace("\\", "/")
    while g.startswith("./"):
        g = g[2:]
    if len(g) > 1:
        g = g.rstrip("/")
    out, i = [], 0
    while i < len(g):
        c = g[i]
        if g.startswith("**/", i):
            out.append(r"(?:.*/)?"); i += 3; continue
        if g.startswith("**", i):
            out.append(r".*"); i += 2; continue
        if c == "*":
            out.append(r"[^/]*")
        elif c == "?":
            out.append(r"[^/]")
        elif c == "[":
            j = g.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                out.append("[" + g[i + 1:j].replace("\\", "\\\\") + "]"); i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE if IS_WINDOWS else 0)


def text_glob_to_regex(glob: str) -> re.Pattern:
    """Globs over free text (commands, names): `*` matches anything incl. '/'."""
    out = []
    for c in glob:
        out.append(".*" if c == "*" else "." if c == "?" else re.escape(c))
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE | re.DOTALL)
