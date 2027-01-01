"""Which parts of a shell command could the shell still expand a wildcard in?

Quoted text, and a here-document that is only saved to a file, hold stars that mean nothing to the shell: `/* a C comment */`,
`from x import *`. This reads a command the way sh does, one character at a time, and sets those parts aside. Whatever it cannot
read for certain it does not guess at: the caller then gets the whole command back and judges all of it."""
from __future__ import annotations

import re
import shlex

# Outside a here-document: words that may expand a quoted star after all (another shell, find, git, a glob function).
EXPANDERS = re.compile(r"\$\(|`|--(?:include|exclude)|shell\s*=\s*True|\b(?:find|fd|git|eval|exec|xargs|parallel|\w*sh|cmd|powershell|system|popen|"
                       r"subprocess|spawn|i?r?glob\w*|fnmatch|rsync|tar|zip|unzip|7z|getline|get-childitem|gci|remove-item|copy-item|move-item|set-content)\b", re.I)
# Inside Python source: what can start a shell or expand a pattern. `text.find(` and the word "system" in a sentence cannot.
PYTHON_EXPANDERS = re.compile(r"subprocess|popen|\bpty\b|\bsh\b|spawn|\bexec(?:[lv]\w*)?\b|\beval\b|glob|fnmatch|importlib|__import__|getattr|ctypes|"
                              r"pexpect|__dict__|\bvars\b|\.\s*system\b|\bimport\s+os\s+as\b|\bfrom\s+(?:os|posix)\s+import\b|\bposix\b|(?m:^\s*[!%])", re.I)
# Read as sh reads them these could hide a command: arithmetic (`<<` is a shift there), `${..}` with more than a name in it, substitutions.
_UNFOLLOWED = re.compile(r"\(\(|\$\[|\$\(|`|\$\{|\\\n#|[<>]#")
_SIMPLE = re.compile(r"\$\((?![^()]*\bcase\b)[^()'\"`\\#<{}]*\)")              # $(pwd): no quotes, nothing nested, no `case x in a)`
_JOINED = re.compile(r"[<$(]\\\n")                          # `<\` and `<` on the next line are one `<<` to the shell
_VALUE = re.compile(r"\$\{(?:#?\w+|\w+\[\w+\]|\w+(?:%%?|##?|:-?)[\w./-]*)\}")        # ${x}, ${#x}, ${x[0]}, ${x%.c}: no pattern in it
_USED = re.compile(r"\$(?:[A-Za-z_@*1-9]|\{|\()")                 # outside quotes the shell expands stars in the value too:
_CARRIED = re.compile(r"\$[@*1-9(]|\b(?:read|mapfile|readarray|set|printf\s+-v)\b|(?:=|<<<|\bin\b[^;\n]*?)\s*(?:\"[^\"]*[*?\[]|'[^']*[*?\[])"
                      r"|=\([^)]*[*?\[]|=(?:[^\s;&|()'\"]|'[^']*'|\"[^\"]*\")+(?:\"[^\"]*[*?\[]|'[^']*[*?\[])")       # and one got there
# Commands that run their quoted argument as a script, where a command can stand: `trap 'rm *' EXIT`.
_LATER = re.compile(r"(?:^|[;&|\n({]|\b(?:sudo|then|do|else|env|nohup|exec|time|timeout\s+\S+|\w+=\S*)\s)\s*"
                    r"(?:su|watch|flock|script|crontab|ruby)\s|trap\s+[\"']|\balias\s+\S+=[\"']")
# A script from standard input or a file, a shell by its variable, and Perl's `<*.md>`.
_SOURCED = re.compile(r"(?:^|[;&|\n({])\s*\.\s|\bsource\b|\$\{?(?:SHELL|BASH|0)\b|\bperl\b.*<(?:[^<>\n]*[*?\[]|\$\{)[^<>\n]*>"
                      r"|\bsed\b[^\n]*?['\"\d$/;{]\s*e\s+\w", re.S)                        # sed's `1e command`
_WORD = re.compile(r"(-?)[ \t]*(?:'(\w+)'|\"(\w+)\"|(\w+))(?=[ \t\n;&|<>)]|$)")         # a carriage return is part of the word
_GROUPED = re.compile(r"[(){}]|\b(?:do|done|then|else|fi|esac|function|alias)\b")
_CODE = re.compile(r"\.(?:c|h|cc|cpp|hpp|rs|go|java|js|ts|css|html|json|ya?ml|toml|xml|csv|txt|md|tex|vim|r|v|ml|hs|scm|lisp|cbl|cob|sql|red|stan|patch|diff)$", re.I)
_SHELL_RUNS = re.compile(r"\b\w*sh\b|\bsource\b|(?:^|[;&|\n])\s*\\?\.\s|\b(?:eval|exec|env|xargs|command|builtin)\b|\$")
_SAVES = re.compile(r"(?:cat|tee)\b")
_PYTHON = re.compile(r"(?:timeout\s+[\w.]+\s+)?(?:\S*/)?python[\d.]*(?:\s+-u)?(?:\s+-)?\s*$")
_TARGET = re.compile(r">>?\s*([\w./~+-]+)|\btee\s+(?:-a\s+)?([\w./~+-]+)")


class _Unsure(Exception):
    """Something this reader does not follow."""


class _Reader:
    """One pass over a command. `raw`: without here-documents; `bare`: quoted text blanked too; `bodies`: (where in the blanked text `<<`
    stood, the here-document)."""

    def __init__(self, cmd: str):
        self.cmd, self.i = cmd, 0
        self.raw, self.bare, self.at = [], [], 0               # at = length of the blanked text so far
        self.bodies, self.waiting = [], []
        self.open = {"(": 0, "[": 0}                           # in `a[..]` and `@(..)` the shell reads `#` and `<<` in other ways
        self.escaped = False                                   # the character before this one had a backslash
        if _JOINED.search(cmd):
            raise _Unsure
        while self.i < len(cmd):
            self._step(cmd[self.i])
        if self.waiting:
            raise _Unsure

    def _put(self, length: int, text: str | None = None, blank: str | None = None) -> None:
        text = self.cmd[self.i:self.i + length] if text is None else text
        self.i += length
        if text:
            self.raw.append(text)
            self.bare.append(text if blank is None else blank)
            self.at += len(self.bare[-1])

    def _step(self, c: str) -> None:
        cmd, i, escaped, self.escaped = self.cmd, self.i, self.escaped, c == "\\"
        value = _VALUE.match(cmd, i) or _SIMPLE.match(cmd, i)
        if c == "\\" and cmd[i:i + 3] != "\\\n#":
            self._put(2, "" if cmd[i + 1:i + 2] == "\n" else None)         # a line that goes on in the next one
        elif c in "'\"":
            self._quoted(c)
        elif value:
            text = value[0]
            self._put(len(text), text, "$v" if text[1] == "{" else text.replace("$(", "$( ").replace(")", " )"))
        elif _UNFOLLOWED.match(cmd, i):
            raise _Unsure
        elif c == "#" and not escaped and (i == 0 or cmd[i - 1] in " \t\n;&|()"):
            if any(self.open.values()) or cmd[i - 1:i] == ")":
                raise _Unsure                                  # `[[ x =~ (#..) ]]`, `a[ #.. ]`, `a=(x)#..`: no comment there
            self._put((cmd + "\n").index("\n", i) - i)          # an apostrophe in a comment opens nothing
        elif c == "<":
            self._redirect()
        elif c == "\n" and self.waiting:
            self._here_documents()
        else:
            if c in "([":
                self.open[c] += 1
            elif c in ")]":
                k = "(" if c == ")" else "["
                self.open[k] = max(0, self.open[k] - 1)
            self._put(1)

    def _quoted(self, quote: str) -> None:
        cmd, end = self.cmd, self.i + 1
        while end < len(cmd) and cmd[end] != quote:
            end += 2 if quote == '"' and cmd[end] == "\\" else 1
        if end >= len(cmd) or self.raw and self.raw[-1].endswith("$"):
            raise _Unsure                                      # never closed; $'..' and $".." have rules of their own
        inner = _VALUE.sub("", cmd[self.i:end]) if quote == '"' else ""
        if re.search(r"\$\(|`|\$\{", _SIMPLE.sub("", inner)):
            raise _Unsure                                      # quotes inside a substitution start afresh
        self._put(end + 1 - self.i, None, " " + " ; ".join(m[2:-1] for m in _SIMPLE.findall(inner)) + " ")

    def _redirect(self) -> None:
        if not self.cmd.startswith("<<", self.i) or self.cmd.startswith("<<<", self.i):
            self._put(3 if self.cmd.startswith("<<<", self.i) else 1)
            return
        m = _WORD.match(self.cmd, self.i + 2)
        if not m or self.open["["]:
            raise _Unsure                                      # `a[1<<E ]=0` is a shift
        self.waiting.append((m[2] or m[3] or m[4], bool(m[1]), m[4] is None, self.at))
        self._put(m.end() - self.i, "<< ")

    def _here_documents(self) -> None:
        lines = self.cmd[self.i + 1:].split("\n")
        used = 0
        for word, dash, quoted, where in self.waiting:
            end = next((k for k in range(used, len(lines)) if (lines[k].lstrip("\t") if dash else lines[k]) == word), None)
            if end is None:
                raise _Unsure                                  # the end word never comes
            body = "".join(line + "\n" for line in lines[used:end])
            if not quoted and re.search(r"\$\(|`|\\\n", body):
                raise _Unsure                                  # the shell runs what is in there, or joins two lines
            self.bodies.append((where, body))
            used = end + 1
        self.waiting = []
        self._put(1 + sum(len(line) + 1 for line in lines[:used]), "\n")


def _read(cmd: str) -> tuple[str, str, list[tuple[int, str]]] | None:
    try:
        r = _Reader(cmd)
    except _Unsure:
        return None
    return "".join(r.raw), "".join(r.bare), r.bodies


def _runs(where: int, body: str, bare: str) -> bool | None:
    """Whether a star in this here-document can become a file name. No: it is saved and not used again here, or it is Python that starts
    no shell and looks for no files. Yes: something later in the command gets it. None: read by a program this does not know."""
    if _GROUPED.search(_SIMPLE.sub(" ", bare)):
        return True                                            # `{ cat <<'E' ...; } | sh`: who reads it is not on its line
    begin = max(bare.rfind(s, 0, where) for s in ";&|\n") + 1
    end = min((p for p in (bare.find(s, where) for s in ";&|\n") if p >= 0), default=len(bare))
    part = bare[begin:end].strip()
    if bare[end:end + 1] == "|" and bare[end:end + 2] != "||":
        return True                                            # its output is the next program's input
    if re.search(r"\bmake\b", part):
        return True                                            # a makefile's recipes are shell
    python = bool(_PYTHON.match(bare[begin:where].strip()))
    if _SAVES.match(part):
        target = _TARGET.search(part)
        if not target:
            return "|" in bare                                 # shown, not saved
        name = (target[1] or target[2]).rpartition("/")[2]
        rest, named = bare[:begin] + "\n" + bare[end:], r"(?<![\w-])" + re.escape(name) + r"(?![\w-])"
        if not re.search(named, rest) and not re.search(r"[*?\[]", bare[end:]):
            return False
        if _CODE.search(name) and not _SHELL_RUNS.search(rest) and not re.search(r"(?:^|[;&|\n])\s*(?:\S*/)?" + re.escape(name), rest):
            return False                                       # compiled or read, not run by a shell
        return not name.endswith(".py") or bool(PYTHON_EXPANDERS.search(body))
    return bool(PYTHON_EXPANDERS.search(body)) if python else None


def live(cmd: str) -> tuple[str, str]:
    """(the parts of a command where a star may matter, those of them the shell itself expands). Both are the whole command when in doubt."""
    read = _read(cmd)
    if read is None:
        both = cmd + "\n" + cmd.replace("\\\n", "")
        return both, both
    raw, bare, bodies = read
    judged = [(body, _runs(where, body, bare)) for where, body in bodies]
    kept = "\n".join([raw] + [body for body, runs in judged if runs is not False])
    plain = _SIMPLE.sub(lambda m: m[0][2:-1], kept)
    return (kept, kept) if any(runs for _, runs in judged) or _USED.search(bare) and _CARRIED.search(kept) or EXPANDERS.search(plain) or _SOURCED.search(kept) or _LATER.search(kept) else (kept, bare)


_SHELL_WORD = re.compile(r"(?:[^\s;&|<>()\"'\\]|\\.|\"(?:[^\"\\]|\\.)*\"|'[^']*')+", re.S)
_NAMED = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
_GIVEN = re.compile(r"(?:^|[\s;&|(])(?:(\w+)=|for\s+(\w+)\s+in\b)")
_OPEN_VALUE = re.compile(r"`|\$\(|\$\{(?!\w+\})|\$[\d@*]|%\w+%|\b(?:read|mapfile|readarray|printf\s+-v|set|shift|IFS|declare|export|local|getopts)\b")


def places(text: str) -> list[str] | None:
    """The folders a command's variables may lead a star to (`out/$f` gives `out/`), or None when that cannot be known: a star and a
    variable in one word, a value from outside the command, a name put together from pieces."""
    text = re.sub(r"\$[?#$!]", "0", text)                      # numbers
    if "$" not in text and "`" not in text and "%" not in text:
        return []
    if not EXPANDERS.search(text):
        text = re.sub(r"'[^']*'", lambda m: m[0] if "$" not in m[0] and "`" not in m[0] else "''", text)       # this shell leaves it alone
    if _OPEN_VALUE.search(text):
        return None
    given = {a or b for a, b in _GIVEN.findall(text)}
    if any((a or b) not in given for a, b in _NAMED.findall(text)):
        return None
    out = []
    for word in _SHELL_WORD.findall(text):
        if "$" not in word:
            continue
        plain = re.sub(r"\$\{(\w+)\}", r"$\1", re.sub(r"[\"']", "", word))
        if any(c in plain for c in "*?[{\\") or re.search(r"\$\{\w+\}\w|\$\w+[\"']+\w|\$\w+\$", re.sub(r"[\"'](?=[$])", "", word)):
            return None
        out.append(plain.partition("$")[0].rpartition("=")[2])
    return [o.rpartition("/")[0] + "/" for o in out if "/" in o]


_GIT_TAKES = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"})


def plain_git(words: list[str]) -> str:
    """`git -C x --no-pager push origin` as `git push origin`; empty when there is nothing to take out."""
    at = next((i for i, w in enumerate(words) if re.fullmatch(r"(?:.*/)?git(?:\.exe)?", w, re.I)), None)
    if at is None:
        return ""
    i = at + 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in _GIT_TAKES else 1
    return " ".join(["git", *words[i:]]) if i > at + 1 else ""


_REDIRECT = re.compile(r"\d*(?:&>>?|<<<|<<-?|<>|>>|>\||[<>]&?)(?:\s*&?\d+(?=[\s;&|)]|$)|\s*)")
_BRACES = re.compile(r"(?<!\$)\{([^{}\s]*,[^{}\s]*)\}")


def commands(cmd: str, depth: int = 2) -> list[list[list[str]]]:
    """The command as pipelines of simple commands of words: quotes and backslashes taken off, `x=..` and `for x in` values and braces filled in.
    A star that was quoted stays a star. Quoted text with spaces in it is read as a command of its own as well (`sh -c '..'`)."""
    pipelines, words, word, inner, i = [[]], [], None, [], 0
    values: dict[str, str] = {}

    def fill(text: str) -> str:
        return _NAMED.sub(lambda m: values.get(m[1] or m[2], m[0]), text)

    def end_word() -> None:
        nonlocal word
        if word is not None:
            text = fill(word)
            name, eq, value = text.partition("=")
            if eq and name.isidentifier() and (not words or words[0] in ("export", "declare", "local", "readonly")):
                values[name] = value
            elif len(words) == 3 and words[0] == "for" and words[2] == "in":
                values[words[1]] = text
            words.extend(_braces(text))
        word = None

    def end_command(pipe: bool = False) -> None:
        nonlocal words
        end_word()
        if words:
            pipelines[-1].append(words)
        words = []
        if not pipe and pipelines[-1]:
            pipelines.append([])

    while i < len(cmd):
        c = cmd[i]
        redirect = _REDIRECT.match(cmd, i) if c in "<>&" or word is None and c.isdigit() else None
        if c == "\\":
            if cmd[i + 1:i + 2] != "\n":
                word = (word or "") + cmd[i + 1:i + 2]
            i += 2
        elif c in "'\"":
            end = i + 1
            while end < len(cmd) and cmd[end] != c:
                end += 2 if c == '"' and cmd[end] == "\\" else 1
            text = cmd[i + 1:end]
            if depth and re.search(r"\s", text):
                inner.append(text)
            word = (word or "") + (re.sub(r"\\([\"$`\\])", r"\1", text) if c == '"' else text)
            i = end + 1
        elif redirect:
            end_word()
            i = max(redirect.end(), i + 1)
        elif c in " \t":
            end_word()
            i += 1
        elif c in ";&|\n()`":
            end_command(pipe=c == "|" and cmd[i + 1:i + 2] != "|" and cmd[i - 1:i] != "|")
            i += 1
        else:
            word = (word or "") + c
            i += 1
    end_command()
    for text in inner:
        pipelines += commands(fill(text), depth - 1)
    return [p for p in pipelines if p]


def _braces(text: str) -> list[str]:
    done, todo = [], [text]
    while todo and len(done) + len(todo) < 64:
        m = _BRACES.search(todo[0])
        if m:
            todo[:1] = [todo[0][:m.start()] + part + todo[0][m.end():] for part in m[1].split(",")]
        else:
            done.append(todo.pop(0))
    return done + todo


# Programs with no option that writes a file or starts another program. Not here, for that reason: find (-delete), sort (-o), uniq, tree, file (-C), sed.
_READERS = frozenset({"cat", "head", "tail", "ls", "wc", "pwd", "echo", "grep", "cut", "stat", "true", "cd"})
# The same in PowerShell, where Codex on Windows starts every job by reading AGENTS.md. Not with a block or a variable: those can run anything.
_PS_READERS = frozenset({"get-content", "gc", "type", "get-childitem", "gci", "dir", "get-location", "test-path", "get-command"})
_IF_THERE = re.compile(r"\bif \(Test-Path [^(){}$;|&<>]*\) ?\{([^{}]*)\}", re.I)
_QUIET = re.compile(r"(?<=\s)(?:2>&1|[12]?>\s?/dev/null)(?=[\s;|]|$)")              # sends output nowhere: writes no file
_NOT_PLAIN = re.compile(r"[\\`\x00-\x08\x0a-\x1f\x7f]|\$[({'\"]")                    # escapes, substitutions, more than one line


def only_reads(cmd: str) -> bool:
    """Whether this command can do nothing but look: one line, every program in it a reader, no output into a file. `False` means "not
    sure". Reading AGENTS.md this way is what the read tool may do anyway; 12 of 66 refusals in two weeks were `cat ~/.codex/AGENTS.md`."""
    cmd = re.sub(r"(?<=[\w.])\\(?=[\w.])", "/", _QUIET.sub(" ", cmd.strip()).replace("\r", "").replace("\n", " ; "))
    cmd = re.sub(r";[;\s]*;", ";", _IF_THERE.sub(r" ; \1 ; ", cmd)).strip("; ")
    if _NOT_PLAIN.search(cmd):
        return False
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lex.whitespace_split, lex.commenters = True, ""
    try:
        words = list(lex)
    except ValueError:                                       # a quote that does not close
        return False
    part: list[str] = []
    for w in [*words, ";"]:
        if w in (";", "&&", "||", "|"):
            if part and not _reads(part):
                return False
            part = []
        elif w and set(w) <= set("();<>|&"):                  # `>`, `&`, `(`: a file, the background, a subshell
            return False
        else:
            part.append(w)
    return bool(words)


def _reads(part: list[str]) -> bool:
    if part[0] != "git":
        return part[0] in _READERS or part[0].lower() in _PS_READERS and not any(re.search(r"[{}$@]", w) for w in part)
    rest = part[3:] if part[1:2] == ["-C"] else part[1:]
    if any(w.startswith("--ou") or re.search(r"[$*?\[{]", w) for w in rest):          # git takes `--outp=x` for --output; a variable or star may hold one
        return False
    return rest[:1] in (["status"], ["log"]) or rest in (["branch"], ["branch", "-a"], ["branch", "--show-current"])
