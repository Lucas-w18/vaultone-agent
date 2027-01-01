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
import functools
import glob
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from . import paths as P
from . import shelltext
from .rules import SEVERITY, Rule, parse, read_text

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

OUTSIDE = "would write outside the workspace"
DEFAULT_READONLY = frozenset({"read_file", "list_dir", "glob", "grep", "load_skill"})
DEFAULT_EXEC = frozenset({"bash", "shell", "powershell", "exec", "run_command"})
# Tools that return file CONTENTS like read_file does. They inherit every
# `## Never` rule written for read_file, so `read_file: **/.env` also stops
# `grep` on .env. (Only Nevers are inherited: this can only make answers stricter.)
DEFAULT_CONTENT_READERS = {"grep": "read_file"}
PATH_KEYS = ("path", "file_path", "filepath", "target", "dest", "destination",
             "src", "source", "dir", "directory", "cwd", "output", "to", "from")
_LISTED, _QUOTED_GIT = re.compile(r"""['"]\s*,\s*\[?\s*['"]"""), re.compile(r"""(['"])(git [^'"]*)\1""")
COMMAND_KEYS = ("command", "cmd", "script")
TEXT_KEYS = ("url", "name", "skill", "query")
# Harness tools whose `to` names an agent, not a file: rules match the name itself (`send: coder`).
ADDRESS_TOOLS = frozenset({"send"})

_TOKEN_SPLIT = re.compile(r"[\s;|&<>()`'\",=]+")
# A pre-approved exec command must be ONE simple command: no chaining, pipes,
# substitution, redirection or (PowerShell) subexpressions. Otherwise a narrow
# grant like Bash(git status:*) approves "git status; <anything>".
_SHELL_META = re.compile(r"[;&|`<>()\r\n\x00]|\$\(")
_GLOB_CHARS = "*?["
_MOVES = re.compile(r"\b(?:cd|chdir|pushd|popd|set-location|sl|push-location|pop-location)\b|\s(?-i:-C)\s", re.I)
_MOVE = re.compile(r"(?:\b(?:cd|chdir|pushd|set-location|sl|push-location)|\s(?-i:-C))[ \t]+(?!-)(\"[^\"\n]+\"|'[^'\n]+'|[^\s;&|<>()]+)", re.I)
_CONTEXT = re.compile(r"((?:^|[;&|\n])[ \t]*(?:[ef]?grep|rg|diff)\b[^;&|\n()`$]*?)[ \t]-C[ \t]*\d+(?=[ \t\n;&|]|$)")      # `grep -C2`: lines around a hit, no change of folder (12-28)
# `git -C/x` leaves the folder; the `-C` in the case number SAN-CTRL-9 does not (12-31)
_UPWARD = re.compile(r"\.\.|~|\bparents?\b|pardir|dirname|\bcwd\b|(?<!\w)-C\S|--(?:directory|chdir|git-dir|work-tree|prefix)|\bOLDPWD\b|\bln\b|link|\bcd(?=\s*(?:$|[;&|\n)-]))|\\\n")
_REMOVES = re.compile(r"\b(?:rm|rmdir|rmtree|remove-item|move-item|shred)\b([^;&|\n]*)", re.I)
_REMOVERS = frozenset({"rm", "mv", "rmdir", "shred"})
_CHANGES = re.compile(r"\b(?:rm|mv|rmdir|shred|unlink|truncate|tee|(?:sed|perl)\s+-\S*i)\b")       # after `find -exec` or `xargs`
_WRAPPERS = frozenset({"sudo", "doas", "env", "nice", "nohup", "time", "command", "builtin", "exec", "then", "do", "else", "if", "while", "until", "!", "{"})
_ASSIGNED = re.compile(r"\w+=")
_INTO = re.compile(r"(?:^|\s)(?:-\w*t|--target-directory)\b")
_NAME_PATTERN = re.compile(r"[*?]+[\w.-]{3,}[*?\w.-]*|[\w.-]{3,}[*?][*?\w.-]*")
# `name.split('/')` cuts a text and `'/'.join(parts)` puts one together: next to a `glob` the lone `/` was taken for a search of the whole disk (12-31)
_CUTS = re.compile(r"""\.(?:r?split|r?partition|[lr]?strip|count|startswith|endswith)\(\s*(['"])/\1|(['"])/\2(?=\.join\()""")
_WALKS = re.compile(r"\b(?:find|fd|fdfind|locate|walk|scandir|listdir|iterdir|r?i?glob|tree|xargs|rsync)\b|\s-\w*[rR]")
_UNKNOWN = re.compile(r"\$[A-Za-z_{(]|`|%\w+%")
WILDCARD_SCAN = 20_000          # files looked at before a wildcard is refused unseen
_NUMBERS = re.compile(r"\$[?#$!]|\$\{\w+\[\d+\]\}")
_VARIABLE = re.compile(r"\$(?:\w+|\{\w+\}|.*)", re.S)
_DRIVE_ONLY = re.compile(r"^[A-Za-z]:$")
_STREAM = re.compile(r":.*$")


def _shell_path(tok: str) -> str:
    """A path as the shell means it: `~`, and Git Bash's /c/ for C:/."""
    t = os.path.expanduser(tok).replace("\\", "/")
    return re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", t) if P.IS_WINDOWS else t


def _folder_of(tok: str) -> str:
    """The path a token names; of a wildcard, the folder before it."""
    t = _shell_path(tok)
    if any(c in t for c in _GLOB_CHARS):
        t = re.split(r"[*?\[]", t, maxsplit=1)[0].rpartition("/")[0] or ("/" if t.startswith("/") else "")
    return t + "/" if _DRIVE_ONLY.match(t) else t


def _first_test(args: list[str]) -> int:
    """Where the folders of a `find` end and its tests begin."""
    return next((i for i, a in enumerate(args) if a in ("!", "(") or a.startswith("-") and a not in ("-H", "-L", "-P")), len(args))


def _unreadable(e: OSError):
    if not isinstance(e, FileNotFoundError):      # gone since it was listed (a finished process under /proc): nothing in it
        raise e                                   # the caller treats any error as Never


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
    # Those of `protected` whose names are everyday words (`memory`, `sessions`): only a command that could reach them is refused.
    everyday: tuple[str, ...] = ()
    # Those a command that only looks may open, as the read tool does: `cat <home>/agents/x.md` was refused, asked for by the owner (12-31)
    readable: tuple[str, ...] = ()
    everywhere: bool = False            # the owner gave this one chat full access: it may write outside the workspace. Every other Never holds
    readonly_tools: frozenset = DEFAULT_READONLY
    exec_tools: frozenset = DEFAULT_EXEC
    content_readers: dict = field(default_factory=lambda: dict(DEFAULT_CONTENT_READERS))
    _cache: tuple = field(default=(None, ()), repr=False)

    def __post_init__(self):
        self.workspace = os.path.realpath(os.path.expanduser(self.workspace))
        self.rules_path = os.path.realpath(os.path.expanduser(self.rules_path))
        self._private = [os.path.realpath(os.path.expanduser(p)) for p in self.private]
        self._everyday = {P.key(os.path.realpath(os.path.expanduser(p))) for p in self.everyday}
        self._readable = {os.path.realpath(os.path.expanduser(p)) for p in self.readable}
        self._protected = [os.path.realpath(os.path.expanduser(p)) for p in
                           (PACKAGE_DIR, self.rules_path, *self.protected, *self.everyday)] + self._private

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
        try:                       # by content: two quick changes can share one timestamp, and a new Never must hold at once
            text = read_text(self.rules_path)
        except FileNotFoundError:
            return []          # no DELEGATION.md: no rules, everything Ask (built-ins still apply)
        if self._cache[0] != text:
            self._cache = (text, tuple(parse(text)))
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
        if tool_n in self.exec_tools and decision != "never":
            hit = self._command_means(args)
            if hit and (rule is None or SEVERITY[hit.decision] > SEVERITY[decision]):
                decision, why, rule, explicit_ask = hit.decision, f"matched {hit}", hit, True

        if decision == "ask" and explicit_ask and preapproved and self._preapprovable(tool_n, args) and \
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
            if k == "to" and tool in ADDRESS_TOOLS and isinstance(v, str):
                out.append(_Subject("text", v.strip()))
                continue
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

    def _is_protected(self, abs_path: str, names: bool = True, looks: bool = False) -> str | None:
        if names and os.path.basename(P.key(abs_path)).casefold() in PROTECTED_NAMES:
            return os.path.basename(abs_path)
        for prot in self._protected:
            if P.is_within(abs_path, prot) and not (looks and prot in self._readable):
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
                if s.absolute and not self.everywhere:
                    return f"built-in Never: {tool} {OUTSIDE} ({s.abs_path})"
        if tool in self.exec_tools:
            for k in COMMAND_KEYS:
                cmd = args.get(k)
                if isinstance(cmd, str):
                    hit = self._command_touches_protected(cmd, looks=tool == "bash" and shelltext.only_reads(cmd))
                    if hit:
                        return f"built-in Never: command references protected path {hit}"
        return None

    def _command_touches_protected(self, cmd: str, looks: bool = False) -> str | None:
        """Exec commands are opaque, so this is defense in depth, not a proof:
        any mention of a protected file name, a protected directory, or a
        token that resolves into one is Never. Obfuscated commands can evade
        it — which is why exec tools should stay Ask (see DELEGATION_SPEC.md).
        `looks`: the command can only read. Instruction files and `readable` are then open to it, as to read_file; the other protected folders are not."""
        cmd = _CUTS.sub("", _CONTEXT.sub(r"\1", cmd))
        low = cmd.casefold().replace("\\", "/")
        for name in () if looks else PROTECTED_NAMES:
            if name in low:
                return name
        tokens = list(dict.fromkeys(t.strip() for t in _TOKEN_SPLIT.split(cmd) if t.strip()))       # each word once
        hit = self._names_protected(cmd, tokens, looks) or self._removes_from_above(cmd) or self._reads_from_above(cmd)
        if hit:
            return hit
        live, bare = shelltext.live(cmd)                          # `import *` and `3*x` inside quotes are no wildcards to the shell
        expands = set(_TOKEN_SPLIT.split(bare))
        tokens += sorted(expands.difference(tokens, [""]))        # words split over two lines, joined
        in_reach = functools.cache(lambda: self._wildcard_hits(live, expands))       # one search for the whole command
        for tok in tokens:
            wild = any(c in tok for c in _GLOB_CHARS)
            if tok.startswith("-") or wild and tok not in expands:
                continue
            hit = wild and self._wildcard_reaches(tok, (lambda: False) if looks else in_reach) or self._resolves_into(tok, looks)
            if hit:
                return hit
        return None

    def _names_protected(self, cmd: str, tokens: list[str], looks: bool = False) -> str | None:
        """Protected host paths are matched by whole path COMPONENT, never by substring: "vaultone-harness/" is not "harness/". The engine's
        own folders count wherever they are named: a `cd` before it can make `harness/x` mean them. Everyday names count when the command
        could get there. (Tokens are also resolved one by one: realpath, symlinks.)"""
        comps = {c for t in tokens for c in _components(t)}
        patterns = [c for c in comps if _NAME_PATTERN.fullmatch(c)]
        aside = looks and not _MOVES.search(cmd)                  # `cat ~/a.md; ls docs/agents`: the shell stays here, and `~` is in another word
        for prot in self._protected:
            base = os.path.basename(prot.rstrip("\\/")).casefold()
            if not base or looks and prot in self._readable:
                continue
            if base in comps and P.key(prot) not in self._everyday:
                return prot
            if (base in comps or any(fnmatch.fnmatchcase(base, c) for c in patterns)) and self._could_reach(
                    prot, base, cmd.replace("~/", "") if aside and not any("~" in t and base in _components(t) for t in tokens) else cmd, tokens, comps):
                return prot                                       # patterns: `-path '*memory*'`
        return None

    def _wildcard_reaches(self, tok: str, in_reach: Callable[[], bool]) -> str | None:
        bn = os.path.basename(tok.replace("\\", "/")).casefold()
        if any(c in bn for c in _GLOB_CHARS):                     # `$?` is a number; `*$x`: the variable may be empty; `{a,b/*}`
            bn = _VARIABLE.sub("*", _NUMBERS.sub("0", bn)).translate({123: None, 125: None})
        if any(c in bn for c in _GLOB_CHARS) and any(fnmatch.fnmatchcase(n, bn) for n in PROTECTED_NAMES) and in_reach():
            return (f"{tok} (the wildcard may reach an instruction file such as AGENTS.md; "
                    "name the files, or list them with list_dir or glob)")
        hit = self._glob_into_protected(tok) if "/" in tok or "\\" in tok else None
        return f"{tok} (wildcard resolving into {hit})" if hit else None

    def _resolves_into(self, tok: str, looks: bool = False) -> str | None:
        """Every token, bare names too: `cat link` where link -> ../harness"""
        if _DRIVE_ONLY.match(tok):
            return None
        try:
            return self._is_protected(P.resolve(tok, self.workspace), not looks, looks)
        except (OSError, ValueError):
            return None

    def _removes_from_above(self, cmd: str) -> str | None:
        """`rm -rf ~/.vaultone`: a folder that holds a protected path, deleted, emptied or moved away whole. Read as shell words, so quotes,
        braces, `x=..; rm $x` and stars are followed; `find .. -delete` and `.. | xargs rm` count for every folder they start from."""
        bases = [self.workspace]
        for pipeline in shelltext.commands(cmd):
            fed: list[str] = []                                   # what the commands before this one in the pipeline named
            for words in pipeline:
                at = next((i for i, w in enumerate(words) if w not in _WRAPPERS and not _ASSIGNED.match(w)), len(words))
                name, args = words[at].rpartition("/")[2] if at < len(words) else "", words[at + 1:]
                if name in ("cd", "pushd"):
                    bases = (bases + [r for a in args[:2] or ["~"] for b in bases for r in self._meant(a, b)])[:32]
                named = [a for a in args if not a.startswith("-")]
                searched = name == "find" and self._find_removes(words)
                if name in _REMOVERS:
                    targets = named[:-1] if name == "mv" and len(named) > 1 and not _INTO.search(" ".join(args)) else named
                elif searched:
                    targets = [a for a in args[:_first_test(args)] if not a.startswith("-")] or ["."]
                elif name == "xargs" and _CHANGES.search(" ".join(args)):
                    targets = named + fed
                else:
                    targets = []
                fed += named if name != "find" or self._find_filter_hits(words) else []
                for t in targets:
                    hit = self._holds_protected(t, bases)
                    if hit:
                        return hit
        for part in _REMOVES.findall(cmd):                        # the same words in other languages: `shutil.rmtree('..')`
            for tok in {t for t in _TOKEN_SPLIT.split(part) if t.strip("/") and not t.startswith("-")}:
                hit = self._holds_protected(tok, bases)
                if hit:
                    return hit
        return None

    def _reads_from_above(self, cmd: str) -> str | None:
        """`grep -r x ~/.vaultone`: everything below a folder read or copied, and a sealed agent's home lies in it. Its path was refused, and this
        printed its files (01-01). A `find` that only lists names goes on working."""
        here = [self.workspace]
        for pipeline in shelltext.commands(cmd) if self._private else ():
            found: list[str] = []                                 # where a `find` before this command in the pipeline started
            for i, words in enumerate(pipeline):
                at = next((k for k, w in enumerate(words) if w not in _WRAPPERS and not _ASSIGNED.match(w)), len(words))
                name, args = words[at].rpartition("/")[2] if at < len(words) else "", words[at + 1:]
                named, flags = [a for a in args if not a.startswith("-")], [a for a in args if a.startswith("-")]
                deep = any(f in ("--recursive", "--archive") or re.fullmatch(r"-\w*[rRa]\w*", f) for f in flags)
                targets: list[str] = []
                if name in ("cd", "pushd"):
                    here = [r for b in here for r in self._meant((named or ["~"])[0], b)][:8] or here
                elif name in ("grep", "egrep", "fgrep") and any(re.fullmatch(r"--(?:dereference-)?recursive|-\w*[rR]\w*", f) for f in flags) or name == "rg" and not i:
                    targets = named[0 if any(f.startswith(("-e", "-f", "--regexp", "--file")) for f in flags) else 1:] or ["."]
                elif name == "ls" and any(re.fullmatch(r"--recursive|-\w*R\w*", f) for f in flags):
                    targets = named or ["."]
                elif name in ("cp", "rsync", "zip") and deep:
                    targets = named[:-1] if name != "zip" else named[1:]
                elif name == "tar" and args and re.match(r"-?\w*c|--create", args[0]):
                    targets = named
                elif name == "find":
                    start = [a for a in args[:_first_test(args)] if not a.startswith("-")] or ["."]
                    shallow = any(a == "-maxdepth" and b in ("0", "1") for a, b in zip(args, args[1:]))
                    found = start if not shallow and self._find_filter_hits(words, self._private) else []
                    targets = found if any(a.startswith(("-exec", "-ok")) for a in args) else []
                elif name == "xargs":
                    targets = found
                for t in targets:
                    hit = self._holds_protected(t, here, self._private)
                    if hit:
                        return f"{hit} (private to another agent, and this reads everything above it: name the folders you need)"
        return None

    def _meant(self, path: str, base: str) -> list[str]:
        """The folders a `cd` argument can lead to."""
        try:
            r = P.resolve(os.path.expandvars(_shell_path(path)), base)
            return sorted(glob.glob(r))[:8] if any(c in r for c in _GLOB_CHARS) else [r]
        except (OSError, ValueError):
            return []

    def _holds_protected(self, tok: str, bases: list[str], among: list[str] | None = None) -> str | None:
        """The protected path (of `among`) that lies in (or is) what this word names."""
        t = os.path.expandvars(_shell_path(tok))
        for b in bases:
            try:
                r = P.key(P.resolve(t, b)).rstrip("/").split("/")
            except (OSError, ValueError):
                continue
            for prot in self._protected if among is None else among:
                ks = P.key(prot).split("/")
                if len(r) <= len(ks) and all(k == p or any(c in p for c in _GLOB_CHARS) and fnmatch.fnmatchcase(k, p) and not (k.startswith(".") and p[0] in "*?")
                                             for k, p in zip(ks, r)):
                    return prot
        return None

    def _find_removes(self, words: list[str]) -> bool:
        run = next((i for i, w in enumerate(words) if w in ("-exec", "-execdir", "-ok", "-okdir")), None)
        return ("-delete" in words or run is not None and bool(_CHANGES.search(" ".join(words[run + 1:])))) and self._find_filter_hits(words)

    def _find_filter_hits(self, words: list[str], among: list[str] | None = None) -> bool:
        """`find / -name '*.pyc' -delete` leaves a protected folder alone when nothing in it has such a name."""
        names = [words[i + 1].casefold() for i, w in enumerate(words[:-1]) if w in ("-name", "-iname")]
        if not names or any(w in ("-o", "-or", "!", "-not", ",") for w in words):
            return True
        seen = 0
        for prot in self._protected if among is None else among:
            here = [os.path.basename(prot)]
            for _, dirs, files in os.walk(prot, onerror=_unreadable) if os.path.isdir(prot) else ():
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                here += dirs + files
                seen += len(dirs) + len(files)
                if seen > WILDCARD_SCAN:
                    return True
            if any(all(fnmatch.fnmatchcase(h.casefold(), n) for n in names) for h in here):
                return True
        return False

    def _could_reach(self, prot: str, base: str, cmd: str, tokens: list[str], comps: set[str]) -> bool:
        """Whether a command that holds the name of a protected path (`memory`, `harness`) can mean that path. "fix memory leak" cannot:
        to get there the shell has to stand in the folder above it, or the command has to name that folder. Anything that leaves open
        where the shell stands (`..`, `~`, a variable, a `cd` to a relative place) counts as yes."""
        above = os.path.dirname(prot.rstrip("\\/"))
        if os.path.basename(above).casefold() in comps or P.is_within(self.workspace, above) and P.key(self.workspace) == P.key(above):
            return True
        if _UPWARD.search(cmd) or any(base in _components(t) and _UNKNOWN.search(t) for t in tokens):
            return True
        moves = _MOVE.findall(cmd)
        if len(moves) != len(_MOVES.findall(cmd)) or len(_MOVES.findall(re.sub(r"[\"'\\]", "", cmd))) > len(moves):      # `c\d`, `c''d`
            return True
        # `git -C repo status` steps down from the workspace, and nothing protected lies below it: refused all the same, beside a `*.json` (12-31)
        down = not P.is_within(prot, self.workspace) and "cdpath" not in cmd.casefold() and not any(os.path.isabs(_shell_path(m.strip("\"'"))) for m in moves)
        bases = [self.workspace]
        for m in moves:
            to = _shell_path(m.strip("\"'"))
            if _UNKNOWN.search(to) or any(c in m for c in _GLOB_CHARS + "\\{"):
                return True
            if os.path.isabs(to):
                bases.append(P.resolve(to, self.workspace))
            elif not down or ":" in to or len(bases) > 32:
                return True
            else:
                bases += [P.resolve(to, b) for b in bases]
        walks = _WALKS.search(cmd)                                # `find / -name memory`: from any folder further up
        for r in bases + [P.resolve(_shell_path(t), b) for t in set(tokens) if "\0" not in t for b in bases]:
            if P.is_within(r, prot) or P.key(r) == P.key(above) or walks and P.is_within(prot, r):
                return True
        return False

    def _wildcard_hits(self, cmd: str, expands: set[str]) -> bool:
        """Whether a wildcard in this command that could match a protected name has such a file within reach: `ls kit/*` is harmless
        where there is no AGENTS.md. Searched, at any depth (find, grep -r, ** go down): the workspace and every folder the command
        names or changes to. What can't be known (some variables, a substitution, `cd -`, too many files) counts as a hit."""
        moves, more = _MOVE.findall(cmd), shelltext.places(cmd)
        if more is None or any("$" in m for m in moves) or len(moves) != len(_MOVES.findall(cmd)):
            return True
        bases = [self.workspace]
        for m in moves:                                       # each `cd` may start from any folder reached before it
            bases += [P.resolve(_shell_path(m.strip("\"'")), b) for b in bases]
            if len(bases) > 32:
                return True
        roots = set(bases)
        for tok in {t.strip() for t in _TOKEN_SPLIT.split(cmd)}.union(more):
            if any(c in tok for c in _GLOB_CHARS) and tok not in expands:
                continue                                      # a pattern in quotes, `[A-Z]+/`, names no folder
            if P.IS_WINDOWS and tok.startswith("/") and _folder_of(tok).startswith("/") and not tok.startswith("/dev/"):
                return True                                   # /tmp and the like: only the shell knows where that is
            roots.update(self._folders(_folder_of(tok), bases))
        return self._instructions_below(roots)

    @staticmethod
    def _folders(path: str, bases: list[str]) -> list[str]:
        found = []
        for b in bases if path else ():
            try:
                r = P.resolve(path, b)
            except (OSError, ValueError):
                continue
            if os.path.isdir(r):
                found.append(r)
        return found

    @staticmethod
    def _instructions_below(roots: set[str]) -> bool:
        seen = 0
        for root in roots:
            if any(r != root and P.is_within(root, r) for r in roots):
                continue                                      # searched with the folder it is in
            for _, dirs, files in os.walk(root, onerror=_unreadable):
                seen += len(dirs) + len(files)
                if seen > WILDCARD_SCAN or any(f.casefold() in PROTECTED_NAMES for f in files):
                    return True
        return False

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
        pat = P.key(base).split("/")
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
            ks = P.key(prot).rstrip("/").split("/")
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
        alias = self.content_readers.get(tool) or ("read_file" if tool.startswith("mcp__") else None)       # a connector's own way to open a file
        if alias:                                  # grep inherits read_file's Nevers
            rules += [r for r in every if r.decision == "never" and r not in rules
                      and fnmatch.fnmatchcase(alias, r.tool.lower())]
        if tool in self.exec_tools and tool != "bash":      # Claude Code on Windows has PowerShell beside Bash: `git push` went through there (12-30)
            rules += [r for r in every if r.decision != "do" and r not in rules and fnmatch.fnmatchcase("bash", r.tool.lower())]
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

    def _command_means(self, args: dict) -> Rule | None:
        """The strictest rule a command falls under by what it does, where its text alone matches none: a file it names that may never be
        read (`source .env; ..`, `open('.env')`), and `git -C x push`, which is a `git push`."""
        rules, best = self.rules(), None
        unread = [r for r in rules if r.decision == "never" and r.glob != "**" and fnmatch.fnmatchcase("read_file", r.tool)]
        for cmd in (args.get(k) for k in COMMAND_KEYS):
            if not isinstance(cmd, str):
                continue
            for tok in dict.fromkeys(t for t in _TOKEN_SPLIT.split(cmd) if t and not t.startswith("-")) if unread else ():
                for s in self._files_named(tok):
                    if hit := next((r for r in unread if self._glob_matches(r.glob, s, never=True)), None):
                        return hit
            started = [m[2].split() for m in _QUOTED_GIT.finditer(_LISTED.sub(" ", cmd))]        # run(['git', 'push']) in a script on the command line
            for words in [*(w for pipeline in shelltext.commands(cmd) for w in pipeline), *started]:
                plain = shelltext.plain_git(words) or (" ".join(words) if words in started else "")
                for r in rules if plain else ():
                    if r.decision != "do" and fnmatch.fnmatchcase("bash", r.tool) and P.text_glob_to_regex(r.glob).match(plain) \
                            and (best is None or SEVERITY[r.decision] > SEVERITY[best.decision]):
                        best = r
        return best

    def _files_named(self, tok: str) -> list[_Subject]:
        out = []
        try:
            path = P.resolve(_shell_path(tok), self.workspace)
            star = any(c in tok for c in _GLOB_CHARS)
            for ap in glob.glob(path)[:200] if star and os.path.basename(path) != "*" else [path]:
                rel = P.relative_to(ap, self.workspace)
                out.append(_Subject("path", P.key(ap) if rel is None else rel, rel is None, ap))
        except (OSError, ValueError):                       # not a path at all
            pass
        return out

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
