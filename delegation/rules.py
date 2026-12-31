"""DELEGATION.md parser.

    ## Do
    - read_file: **
    ## Ask
    - bash: *
    ## Never
    - bash: *curl *

Rules are list items of the form `tool: glob` (backticks optional). A bare
`- tool` means every call to that tool. Anything else — prose, other
headings, code fences — is for humans and ignored; `unread` names the lines
that look like a rule and are none. Tool names are identifiers or globs over
them (`*`, `mcp_*`), in any case; Claude Code's own names count as ours.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

DECISIONS = ("do", "ask", "never")
SEVERITY = {"do": 0, "ask": 1, "never": 2}

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_RULE_RE = re.compile(
    r"^\s*[-*+]\s+`?(?P<tool>[A-Za-z0-9_*?\[\]-]+)`?\s*(?::\s*(?P<glob>.*?))?\s*$")

THEIRS = {"read": "read_file", "write": "write_file", "edit": "edit_file", "webfetch": "web_fetch", "websearch": "web_search"}


@dataclass(frozen=True)
class Rule:
    decision: str          # do | ask | never
    tool: str              # tool-name glob
    glob: str              # subject glob ("**" when omitted)
    line: int              # 1-based line in the source file

    def __str__(self) -> str:
        return f"{self.decision.capitalize()}: `{self.tool}: {self.glob}` (line {self.line})"


def _clean_glob(g: str | None) -> str:
    if g is None or not g.strip():
        return "**"
    g = g.strip()
    if len(g) >= 2 and g[0] == g[-1] and g[0] in "`'\"":
        g = g[1:-1]
    return g.strip() or "**"


def parse(text: str) -> list[Rule]:
    rules: list[Rule] = []
    section: str | None = None
    in_fence = False
    for n, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        h = _HEADING_RE.match(line)
        if h:
            title = h.group(2).strip().lower()
            section = title if (h.group(1) == "##" and title in DECISIONS) else None
            continue
        if section is None:
            continue
        m = _RULE_RE.match(line)
        if not m:
            continue
        glob = m.group("glob")
        if glob is not None and glob.startswith("`") and not glob.endswith("`"):
            glob = glob.lstrip("`")          # "- `bash: *curl*`" -> tool/glob split inside ticks
        if glob is not None and glob.endswith("`") and not glob.startswith("`"):
            glob = glob[:-1]
        tool = m.group("tool").lower()                   # `- Bash: *git push*` was skipped without a word until 12-30
        rules.append(Rule(section, THEIRS.get(tool, tool), _clean_glob(glob), n))
    return rules


def unread(text: str) -> list[str]:
    """Lines somebody surely meant as a rule and that hold nothing back: a list item under Do, Ask or Never that is no `tool: pattern`,
    and a heading that is nearly one of the three."""
    read, out, section, fence = {r.line for r in parse(text)}, [], False, False
    for n, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        h = None if fence else _HEADING_RE.match(line)
        if h:
            title = h.group(2).strip().lower()
            section = h.group(1) == "##" and title in DECISIONS
            if not section and (title in DECISIONS or difflib.get_close_matches(title, DECISIONS, 1, .75)):
                out.append(f"line {n}: `{line.strip()}` (the headings are ## Do, ## Ask and ## Never)")
        elif section and not fence and n not in read and re.match(r"\s*[-*+]\s", line):
            out.append(f"line {n}: `{line.strip()[:80]}` (a rule is `- tool: pattern`)")
    return out


def parse_file(path: str) -> list[Rule]:
    with open(path, encoding="utf-8") as f:
        return parse(f.read())
