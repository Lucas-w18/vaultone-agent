"""The delegation gate: check(tool, args) -> "do" | "ask" | "never".

Order of judgement (each step can only make the answer stricter, except the
explicit skill pre-approval in step 3, which can only turn an explicit Ask
into Do):

1. Built-in Nevers (code, not the rule file): writes to the rule file,
   DELEGATION.md / SOUL.md / AGENTS.md anywhere, this package, host-protected
   paths (harness source, model config); writes outside the workspace; exec
   commands that reference any of those.
2. DELEGATION.md rules: every rule whose tool glob and subject glob match is
   collected; the strictest wins. A subject no rule matches counts as Ask.
3. Pre-approval (a skill's allowed-tools): only converts an Ask that came from
   an explicit `## Ask` rule. Never a Never, never a default Ask.
4. Floor (e.g. untrusted skill scripts): decision = max(decision, floor).

Any exception anywhere = Never. No model, no keyword lists.
"""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field

from . import paths as P
from .rules import SEVERITY, Rule, parse_file

PACKAGE_DIR = os.path.dirname(os.path.realpath(__file__))
# Instruction/identity files a harness loads into future prompts. CLAUDE.md,
# GEMINI.md, .cursorrules and .github/copilot-instructions.md are the AGENTS.md
# fallbacks (loaded the same way when a folder has no AGENTS.md), so they get the
# same protection: otherwise "write CLAUDE.md" is "write AGENTS.md" by another name.
PROTECTED_NAMES = ("delegation.md", "soul.md", "agents.md",
                   "claude.md", "gemini.md", ".cursorrules", "copilot-instructions.md")

# Credential stores. No tool may read, list, search, write or mention them, read-only tools included, whatever
# DELEGATION.md says: a poisoned skill or prompt injection that runs with every Ask pre-approved (--yes,
# autonomous mode) must still find nothing to steal. Matched by path component, case-folded.
SECRET_DIRS = (".ssh", ".aws", ".gnupg", ".azure", ".kube", ".password-store", "gh", "gcloud")
SECRET_PARENTS = {"gh": ".config", "gcloud": ".config"}      # only ~/.config/gh, not any folder called gh
SECRET_FILES = (".git-credentials", ".netrc", "_netrc", ".npmrc", ".pypirc", "login data", "cookies",
                "web data", "key4.db", "logins.json", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")
SECRET_COMMANDS = ("gh auth token", "git credential fill", "cmdkey /list", "vaultcmd", "security find-")

DEFAULT_READONLY = frozenset({"read_file", "list_dir", "glob", "grep", "load_skill"})
DEFAULT_EXEC = frozenset({"bash", "shell", "powershell", "exec", "run_command"})
# Tools that return file CONTENTS like read_file does. They inherit every
# `## Never` rule written for read_file, so `read_file: **/.env` also stops
# `grep` on .env. (Only Nevers are inherited: this can only make answers stricter.)
DEFAULT_CONTENT_READERS = {"grep": "read_file"}
PATH_KEYS = ("path", "file_path", "filepath", "target", "dest", "destination",
             "src", "source", "dir", "directory", "cwd", "output", "to", "from")
COMMAND_KEYS = ("command", "cmd", "script")
TEXT_KEYS = ("url", "name", "skill", "query")

_TOKEN_SPLIT = re.compile(r"[\s;|&<>()`'\",=]+")
# A pre-approved exec command must be ONE simple command: no chaining, pipes,
# substitution, redirection or (PowerShell) subexpressions. Otherwise a narrow
# grant like Bash(git status:*) approves "git status; <anything>".
_SHELL_META = re.compile(r"[;&|`<>()\r\n\x00]|\$\(")
_GLOB_CHARS = "*?["
_DRIVE_ONLY = re.compile(r"^[A-Za-z]:$")
_STREAM = re.compile(r":.*$")


def _secret_in(comps: list[str]) -> str | None:
    """The credential store a list of path components points into, if any."""
    for i, c in enumerate(comps):
        if c in SECRET_FILES or any(c.startswith(f + ".") for f in ("id_rsa", "id_ed25519", "id_ecdsa")):
            return c
        if c in SECRET_DIRS and (c not in SECRET_PARENTS or (i and comps[i - 1] == SECRET_PARENTS[c])):
            return c
    return None


def _components(tok: str) -> list[str]:
    """Path components of a command token, case-folded, with the Windows
    quirks a filesystem ignores removed (NTFS ':stream' suffix, trailing dots
    and spaces), so `../harness./x` and `models.yaml::$DATA` still match."""
    out = []
    for i, c in enumerate(tok.casefold().replace("\\", "/").split("/")):
        if i or not _DRIVE_ONLY.match(c):
            c = _STREAM.sub("", c)
        if c not in (".", ".."):
            c = c.rstrip(" .")
        if c:
            out.append(c)
    return out


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str
    rule: Rule | None = None

    def __str__(self) -> str:
        return self.decision


@dataclass
class _Subject:
    kind: str          # path | text
    value: str         # relative posix path, absolute key, or normalized text
    absolute: bool = False
    abs_path: str = ""


def _max(a: str, b: str) -> str:
    return a if SEVERITY[a] >= SEVERITY[b] else b


@dataclass
class Gate:
    """One gate per workspace. `protected` = extra host paths (files or dirs)
    that get the built-in Never for writes, e.g. the harness source tree and
    the model config. They are added to, never subtracted from, the built-ins.
    `private` = paths no tool may touch at all, reads included (an isolated
    agent's home, as seen by every other agent)."""
    rules_path: str
    workspace: str
    protected: tuple[str, ...] = ()
    private: tuple[str, ...] = ()
    readonly_tools: frozenset = DEFAULT_READONLY
    exec_tools: frozenset = DEFAULT_EXEC
    content_readers: dict = field(default_factory=lambda: dict(DEFAULT_CONTENT_READERS))
    _cache: tuple = field(default=(None, ()), repr=False)

    def __post_init__(self):
        self.workspace = os.path.realpath(os.path.expanduser(self.workspace))
        self.rules_path = os.path.realpath(os.path.expanduser(self.rules_path))
        self._private = [os.path.realpath(os.path.expanduser(p)) for p in self.private]
        self._protected = [os.path.realpath(os.path.expanduser(p)) for p in
                           (PACKAGE_DIR, self.rules_path, *self.protected)] + self._private

    # ── public API ───────────────────────────────────────────────────────────
    def check(self, tool: str, args: dict | None = None, *,
              preapproved: tuple = (), floor: str | None = None) -> str:
        return self.decide(tool, args, preapproved=preapproved, floor=floor).decision

    def decide(self, tool: str, args: dict | None = None, *,
               preapproved: tuple = (), floor: str | None = None) -> Decision:
        try:
            return self._decide(tool, args or {}, preapproved, floor)
        except Exception as e:  # fail closed, always
            return Decision("never", f"gate error ({type(e).__name__}: {e}) — failing closed")

    def rules(self) -> list[Rule]:
        try:
            mtime = os.path.getmtime(self.rules_path)
        except OSError:
            return []          # no DELEGATION.md: no rules, everything Ask (built-ins still apply)
        if self._cache[0] != mtime:
            self._cache = (mtime, tuple(parse_file(self.rules_path)))
        return list(self._cache[1])

    # ── internals ────────────────────────────────────────────────────────────
    def _decide(self, tool, args, preapproved, floor) -> Decision:
        if not isinstance(tool, str) or not tool:
            raise ValueError("tool name must be a non-empty string")
        if not isinstance(args, dict):
            raise ValueError("args must be a dict")
        tool_n = tool.strip().lower()
        subjects = self._subjects(tool_n, args)

        builtin = self._builtin_never(tool_n, args, subjects)
        if builtin:
            return Decision("never", builtin)

        decision, why, rule, explicit_ask = self._match_rules(tool_n, subjects)

        if decision == "ask" and explicit_ask and preapproved:
            if self._preapprovable(tool_n, args) and \
                    any(self._preapproval_matches(tool_n, subjects, p) for p in preapproved):
                decision, why = "do", f"pre-approved by skill allowed-tools ({why})"

        if floor:
            if floor not in SEVERITY:
                raise ValueError(f"bad floor {floor!r}")
            if SEVERITY[floor] > SEVERITY[decision]:
                decision, why = floor, f"raised to {floor} by caller floor ({why})"
        return Decision(decision, why, rule)

    def _subjects(self, tool, args) -> list[_Subject]:
        out: list[_Subject] = []
        for k in PATH_KEYS:
            v = args.get(k)
            for item in (v if isinstance(v, (list, tuple)) else [v]):
                if isinstance(item, str) and item.strip():
                    ap = P.resolve(item, self.workspace)
                    rel = P.relative_to(ap, self.workspace)
                    if rel is None:
                        out.append(_Subject("path", P.key(ap), True, ap))
                    else:
                        out.append(_Subject("path", rel, False, ap))
        for k in COMMAND_KEYS + TEXT_KEYS:
            v = args.get(k)
            if isinstance(v, str):
                out.append(_Subject("text", " ".join(v.split())))
        if not out:
            out.append(_Subject("text", ""))
        return out

    def _is_protected(self, abs_path: str) -> str | None:
        if os.path.basename(P.key(abs_path)).casefold() in PROTECTED_NAMES:
            return os.path.basename(abs_path)
        for prot in self._protected:
            if P.is_within(abs_path, prot):
                return prot
        return None

    def _builtin_never(self, tool, args, subjects) -> str | None:
        for s in subjects:
            if s.kind == "path":
                hit = _secret_in(_components(s.abs_path.replace("\\", "/")))
                if hit:
                    return f"built-in Never: {s.abs_path} is a credential store ({hit})"
        if tool in self.exec_tools:
            for k in COMMAND_KEYS:
                cmd = args.get(k)
                if isinstance(cmd, str):
                    low = " ".join(cmd.casefold().split())
                    hit = next((c for c in SECRET_COMMANDS if c in low), None) or _secret_in(
                        [c for t in _TOKEN_SPLIT.split(cmd) if t.strip() for c in _components(t.strip())])
                    if hit:
                        return f"built-in Never: command reaches a credential store ({hit})"
        for s in subjects:
            if s.kind == "path" and any(P.is_within(s.abs_path, p) for p in self._private):
                return f"built-in Never: {s.abs_path} is private to another agent"
        if tool in self.readonly_tools:
            return None
        for s in subjects:
            if s.kind == "path":
                hit = self._is_protected(s.abs_path)
                if hit:
                    return f"built-in Never: {tool} would modify protected path {hit}"
                if s.absolute:
                    return f"built-in Never: {tool} would write outside the workspace ({s.abs_path})"
        if tool in self.exec_tools:
            for k in COMMAND_KEYS:
                cmd = args.get(k)
                if isinstance(cmd, str):
                    hit = self._command_touches_protected(cmd)
                    if hit:
                        return f"built-in Never: command references protected path {hit}"
        return None

    def _command_touches_protected(self, cmd: str) -> str | None:
        """Exec commands are opaque, so this is defense in depth, not a proof:
        any mention of a protected file name, a protected directory, or a
        token that resolves into one is Never. Obfuscated commands can evade
        it — which is why exec tools should stay Ask (see DELEGATION_SPEC.md)."""
        low = cmd.casefold().replace("\\", "/")
        for name in PROTECTED_NAMES:
            if name in low:
                return name
        tokens = [t.strip() for t in _TOKEN_SPLIT.split(cmd) if t.strip()]
        # Protected host paths are matched by whole path COMPONENT, never by
        # substring: "vaultone-harness/" is not "harness/". Any token with a
        # component equal to a protected basename is Never wherever it points
        # (a prior `cd` can move the shell, so the relative form is not proof
        # of where it lands). Tokens are also resolved below (realpath, symlinks).
        comps = {c for t in tokens for c in _components(t)}
        for prot in self._protected:
            base = os.path.basename(prot.rstrip("\\/")).casefold()
            if base and base in comps:
                return prot
        for tok in tokens:
            if tok.startswith("-"):
                continue
            bn = os.path.basename(tok.replace("\\", "/")).casefold()
            if any(c in bn for c in "*?[") and any(fnmatch.fnmatchcase(n, bn) for n in PROTECTED_NAMES):
                return f"{tok} (wildcard matching a protected file)"
            if any(c in tok for c in _GLOB_CHARS) and ("/" in tok or "\\" in tok):
                hit = self._glob_into_protected(tok)
                if hit:
                    return f"{tok} (wildcard resolving into {hit})"
            if not _DRIVE_ONLY.match(tok):
                # every token, bare names too: `cat link` where link -> ../harness
                try:
                    hit = self._is_protected(P.resolve(tok, self.workspace))
                except (OSError, ValueError):
                    continue
                if hit:
                    return hit
        return None

    def _glob_into_protected(self, tok: str) -> str | None:
        """`../harn*/loop.py`, `../models.y*ml`: resolve the literal prefix, then
        match the remaining glob segments against every protected path. A hit
        means the shell's expansion can land on (or inside) a protected path."""
        t = os.path.expandvars(os.path.expanduser(tok.strip("\"'"))).replace("\\", "/")
        segs = t.split("/")
        first = next((i for i, sg in enumerate(segs) if any(c in sg for c in _GLOB_CHARS)), None)
        if first is None:
            return None
        prefix = "/".join(segs[:first])
        if prefix == "" and t.startswith("/"):
            prefix = "/"
        elif prefix.endswith(":"):
            prefix += "/"                          # "C:" + "/" -> drive root, not drive-relative
        base = P.resolve(prefix or ".", self.workspace)
        pat = [x for x in P.key(base).split("/")]
        while len(pat) > 1 and pat[-1] == "":
            pat.pop()
        for sg in segs[first:]:
            if sg in ("", "."):
                continue
            if sg == "..":
                if len(pat) > 1:
                    pat.pop()
                continue
            pat.append(sg.casefold() if P.IS_WINDOWS else sg)
        for prot in self._protected:
            ks = [x for x in P.key(prot).rstrip("/").split("/")]
            if len(pat) >= len(ks) and all(fnmatch.fnmatchcase(k, p) for k, p in zip(ks, pat)):
                return prot
        return None

    def _preapprovable(self, tool: str, args: dict) -> bool:
        """Skill pre-approval never covers a compound exec command."""
        if tool not in self.exec_tools:
            return True
        return not any(isinstance(args.get(k), str) and _SHELL_META.search(args[k]) for k in COMMAND_KEYS)

    def _match_rules(self, tool, subjects):
        every = self.rules()
        rules = [r for r in every if fnmatch.fnmatchcase(tool, r.tool.lower())]
        alias = self.content_readers.get(tool)
        if alias:                                  # grep inherits read_file's Nevers
            rules += [r for r in every if r.decision == "never" and r not in rules
                      and fnmatch.fnmatchcase(alias, r.tool.lower())]
        per = []
        for s in subjects:
            best = None
            for r in rules:
                if self._glob_matches(r.glob, s, never=r.decision == "never") and (best is None or SEVERITY[r.decision] > SEVERITY[best.decision]):
                    best = r
            per.append((s, best, best.decision if best else "ask"))
        overall = max((d for _, _, d in per), key=lambda d: SEVERITY[d])
        s, rule, _ = next(x for x in per if x[2] == overall)
        why = f"matched {rule}" if rule else f"no rule matches {tool} {s.value!r} — default Ask"
        explicit_ask = overall == "ask" and all(r is not None for _, r, d in per if d == "ask")
        return overall, why, rule, explicit_ask

    def _glob_matches(self, glob: str, s: _Subject, never: bool = False) -> bool:
        if s.kind == "text":
            return bool(P.text_glob_to_regex(glob).match(s.value))
        g = P.expand(glob)
        g_abs = os.path.isabs(g) or g.startswith("/")
        if s.absolute != g_abs:
            # A `## Never` rule that starts with `**/` names a file by its trailing
            # components wherever it is, so it also matches absolute paths: the
            # workspace's own .env reached through an alias (\\localhost\C$\...)
            # or any other .env. Do/Ask rules keep the workspace-only meaning.
            if never and s.absolute and not g_abs and g.replace("\\", "/").startswith("**/"):
                return bool(P.path_glob_to_regex(g).match(s.value))
            return False
        if g_abs:
            g = P.key(g) if not any(c in g for c in "*?[") else g.replace("\\", "/")
            if os.name == "nt":
                g = g.casefold()
        return bool(P.path_glob_to_regex(g).match(s.value))

    def _preapproval_matches(self, tool, subjects, pattern) -> bool:
        ptool, pglob = pattern if isinstance(pattern, (tuple, list)) else (pattern, "**")
        if not fnmatch.fnmatchcase(tool, str(ptool).lower()):
            return False
        return all(self._glob_matches(pglob or "**", s) for s in subjects)


def check(tool: str, args: dict | None, gate: Gate, **kw) -> str:
    """Module-level convenience: check(tool, args, gate)."""
    return gate.check(tool, args, **kw)
