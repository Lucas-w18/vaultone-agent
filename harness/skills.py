"""Agent Skills (agentskills.io spec): discovery, validation, progressive
disclosure, and trust.

- A skill is a directory with a SKILL.md: YAML frontmatter + markdown body.
- name: 1-64 chars, [a-z0-9-], no leading/trailing/double hyphen; description
  non-empty. Violations of those -> skipped with a warning. Cosmetic spec
  violations (name != directory, description > 1024 chars) load with a
  warning; the description is truncated to 1024 chars in the prompt.
- Only name + description go in the system prompt; load_skill returns the body;
  bundled resources are read on demand (load_skill(name, file=...)).
- allowed-tools pre-approves only what DELEGATION.md marks Ask — and only for
  trusted skills (./skills, ~/.vaultone/skills). Scripts of untrusted skills
  always need a human yes.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import yaml

from .instructions import vaultone_home

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_DEPTH = 4
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv",
             "synced"}       # ~/.claude/skills/synced: claude.ai skills built on tools only Claude has
BUILTIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_skills")
TRIALS = "trials"            # tasks a skill proves itself on, in the form of evals/tasks: never shown to a model, they hold the answers
INDEX_DESCRIPTION = 200      # chars per skill in the always-loaded index; load_skill shows the rest

# Claude Code tool names -> ours (allowed-tools compatibility)
TOOL_ALIASES = {"read": "read_file", "write": "write_file", "edit": "edit_file", "multiedit": "edit_file",
                "glob": "glob", "grep": "grep", "bash": "bash", "ls": "list_dir", "notebookedit": "edit_file"}
_ALLOWED_RE = re.compile(r"([A-Za-z_][\w-]*)(?:\(([^)]*)\))?")


def search_dirs(project_root: str, home: str | None = None) -> list[tuple[str, bool]]:
    """(directory, trusted) in priority order; earlier wins on a name clash."""
    user = os.path.expanduser("~")
    vh = home or vaultone_home()
    return [(os.path.join(project_root, "skills"), True),
            (os.path.join(project_root, ".agents", "skills"), False),
            (os.path.join(project_root, ".claude", "skills"), False),
            (os.path.join(user, ".agents", "skills"), False),
            (os.path.join(user, ".claude", "skills"), False),
            (os.path.join(user, ".hermes", "skills"), False),
            (os.path.join(user, ".pi", "agent", "skills"), False),
            (os.path.join(vh, "skills"), True),
            (BUILTIN, True)]                     # shipped with the harness: video-ad craft and review


def split_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise ValueError("SKILL.md has no YAML frontmatter")
    lines = text.splitlines()
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            meta = yaml.safe_load("\n".join(lines[1:i])) or {}
            if not isinstance(meta, dict):
                raise ValueError("frontmatter is not a mapping")
            return meta, "\n".join(lines[i + 1:]).strip()
    raise ValueError("frontmatter is not closed with ---")


MAX_DESCRIPTION = 1024


def validate(meta: dict, dirname: str) -> tuple[list[str], list[str]]:
    """(errors, warnings). Errors skip the skill. Cosmetic spec violations —
    name != directory, description over 1024 chars — load with a warning
    (Claude Code accepts them). Anything that affects identity or
    permissions (name format, allowed-tools shape) stays strict."""
    errs, warns = [], []
    name, desc = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or not (1 <= len(name) <= 64):
        errs.append("name must be a 1-64 character string")
    elif not NAME_RE.match(name):
        errs.append(f"name {name!r} must be lowercase letters/digits/hyphens, no leading, trailing or double hyphen")
    elif name != dirname:
        warns.append(f"name {name!r} does not match directory {dirname!r} (loaded anyway)")
    if not isinstance(desc, str) or not desc.strip():
        errs.append("description must be a non-empty string")
    elif len(desc) > MAX_DESCRIPTION:
        warns.append(f"description is {len(desc)} chars (spec max {MAX_DESCRIPTION}); truncated in the prompt")
    comp = meta.get("compatibility")
    if comp is not None and (not isinstance(comp, str) or len(comp) > 500):
        warns.append("compatibility should be a string of at most 500 characters (ignored)")
    if meta.get("metadata") is not None and not isinstance(meta.get("metadata"), dict):
        warns.append("metadata should be a mapping (ignored)")
    at = meta.get("allowed-tools")
    if at is not None and not isinstance(at, (str, list)):
        errs.append("allowed-tools must be a string")          # security-relevant: strict
    return errs, warns


def parse_allowed_tools(value) -> list[tuple[str, str]]:
    """'Bash(git status:*) Read Write(src/**)' -> [("bash","git status*"), ("read_file","**"), ...]"""
    if not value:
        return []
    text = " ".join(value) if isinstance(value, list) else str(value)
    out = []
    for m in _ALLOWED_RE.finditer(text.replace(",", " ")):
        tool = TOOL_ALIASES.get(m.group(1).lower(), m.group(1).lower())
        arg = (m.group(2) or "").strip()
        if not arg:
            glob = "*" if tool == "bash" else "**"
        else:
            glob = arg.replace(":*", "*") if tool == "bash" else arg
        out.append((tool, glob))
    return out


@dataclass
class Skill:
    name: str
    description: str
    path: str                 # directory
    body: str
    trusted: bool
    meta: dict = field(default_factory=dict)

    def preapprovals(self) -> list[tuple[str, str]]:
        return parse_allowed_tools(self.meta.get("allowed-tools"))

    def resources(self) -> list[str]:
        out = []
        for d, ds, fs in os.walk(self.path):
            ds[:] = [x for x in ds if x not in SKIP_DIRS and not (d == self.path and x == TRIALS)]
            for f in fs:
                rel = os.path.relpath(os.path.join(d, f), self.path).replace("\\", "/")
                if rel != "SKILL.md":
                    out.append(rel)
        return sorted(out)[:200]

    def read_resource(self, rel: str) -> str:
        target = os.path.realpath(os.path.join(self.path, rel))
        root = os.path.realpath(self.path)
        if os.path.normcase(os.path.commonpath([target, root])) != os.path.normcase(root):
            raise PermissionError("resource path escapes the skill directory")
        if os.path.relpath(target, root).replace("\\", "/").split("/")[0].lower() == TRIALS:
            raise PermissionError("the trials of a skill are not for the one who uses it")
        with open(target, encoding="utf-8", errors="replace") as f:
            return f.read(60_000)

    def render(self) -> str:
        res = self.resources()
        trust = "trusted" if self.trusted else "untrusted (its scripts always need approval)"
        out = [f"# Skill: {self.name}", f"Base directory: {self.path} — {trust}", "", self.body]
        if res:
            out += ["", "Bundled resources (read with load_skill(name, file=...)):"] + [f"- {r}" for r in res]
        return "\n".join(out)


@dataclass
class SkillSet:
    skills: dict[str, Skill] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def get(self, name: str) -> Skill | None:
        return self.skills.get(name)

    def untrusted_dirs(self) -> list[str]:
        return [s.path for s in self.skills.values() if not s.trusted]

    def index(self) -> str:
        if not self.skills:
            return ""
        lines = ["# Skills", "Load a skill with load_skill(name) when the task matches its description."]
        lines += [f"- {s.name}: {_short(s.description)}"
                  for s in sorted(self.skills.values(), key=lambda s: s.name)]
        return "\n".join(lines)


def _short(desc: str, limit: int = INDEX_DESCRIPTION) -> str:
    """Index line: the description up to `limit` chars, cut at a sentence if possible."""
    d = " ".join(desc.split())
    if len(d) <= limit:
        return d
    end = d[:limit].rfind(". ")
    return d[:end + 1] if end > limit // 2 else d[:limit].rsplit(" ", 1)[0] + "..."


def _skill_files(root: str):
    for d, ds, fs in os.walk(root):
        depth = os.path.relpath(d, root).count(os.sep)
        ds[:] = sorted(x for x in ds if x not in SKIP_DIRS and not x.startswith(".")) if depth < MAX_DEPTH else []
        if "SKILL.md" in fs:
            yield os.path.join(d, "SKILL.md")
            ds[:] = []          # a skill's own subfolders are resources, not skills


def load_skill_dir(skill_md: str, trusted: bool, warnings: list | None = None) -> Skill:
    with open(skill_md, encoding="utf-8-sig", errors="replace") as f:
        meta, body = split_frontmatter(f.read())
    d = os.path.dirname(os.path.realpath(skill_md))
    errs, warns = validate(meta, os.path.basename(d))
    if errs:
        raise ValueError("; ".join(errs))
    if warnings is not None:
        warnings += [f"warning {skill_md}: {w}" for w in warns]
    return Skill(meta["name"], meta["description"], d, body, trusted, meta)


def discover(dirs: list[tuple[str, bool]]) -> SkillSet:
    ss = SkillSet()
    for root, trusted in dirs:
        if not os.path.isdir(root):
            continue
        for md in _skill_files(root):
            try:
                sk = load_skill_dir(md, trusted, ss.warnings)
            except Exception as e:          # never crash on a bad skill
                ss.warnings.append(f"skipped {md}: {e}")
                continue
            if sk.name in ss.skills:
                ss.warnings.append(f"skipped {md}: name {sk.name!r} already provided by {ss.skills[sk.name].path}")
                continue
            ss.skills[sk.name] = sk
    return ss
