"""Start each helper CLI and translate its event stream to the steps saved by VaultOne."""
import base64
import json
import os
import re
import shlex
import shutil
from pathlib import Path

from .helper_questions import WAIT

TIMEOUT = WAIT + 30


PNG = b"\x89PNG"


class Unchecked(Exception):
    """An event could not be accounted for by a hook invocation."""


def paths(copy, names, *, cloud=False):
    if cloud:  # A second shared folder need not sit under the working directory.
        return sorted({str((copy / p).resolve()) for p in names})
    return sorted({str((copy / p).resolve().relative_to(copy)) for p in names})


def consume(folder, key, *, refused=False, event=None, refusal=None):
    for record in (folder / "checks").glob("*.*"):
        if record.suffix not in (".allowed", ".denied"):
            continue
        data = json.loads(record.read_bytes())
        detail = data if isinstance(data, dict) else {}
        if refusal is not None:
            if not detail.get("reason") or detail["reason"] not in refusal:
                continue
        elif detail.get("key", data) != key:
            continue
        denied = record.suffix == ".denied"
        if denied and not refused:
            continue
        record.rename(record.with_suffix(".used"))
        if detail and event is not None:
            event["check"] = detail
        return denied
    raise Unchecked


def _plain(command):
    """The command without the shell around it. Codex reports it quoted for a Unix shell, also on Windows, and the hook gets it bare:
    compared as text, every command with a quote in it looked unchecked (12-31)."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    shell = re.fullmatch(r"(?i)(?:.*[/\\])?(powershell|pwsh|bash|zsh|sh|cmd)(?:\.exe)?", words[0]) if len(words) > 2 else None
    return words[-1] if shell and all(w.startswith(("-", "/")) for w in words[1:-1]) else command


class Codex:
    name = "Codex"
    login = "Run 'codex login' first."
    approval = ""

    def __init__(self, folder, workspace=None):
        self.folder, self.active = folder, {}
        self.cloud = workspace is not None
        self.workspace = workspace or folder / "copy"

    def argv(self, command, *, resume=None, settings=(), brain="", photos=()):
        quoted = "'" + command + "'" if "'" not in command else json.dumps(command, ensure_ascii=False)
        hook = f'type="command",timeout={TIMEOUT},command={quoted}'
        config = 'hooks.PreToolUse=[{matcher="*",hooks=[{' + hook + '}]}]'
        args = ["exec", "--json", "--ephemeral", "-C", str(self.workspace)]
        if resume is not None:
            args = ["exec", *(["resume", resume] if resume else []), "--json", "--skip-git-repo-check", *(["-m", brain] if brain else []), *(f"--image={p}" for p in photos), *settings]
        return [*args, "-c", config,
                "--dangerously-bypass-hook-trust", "-"]

    def say(self, text, _images=()):
        return text

    def probe(self, command):
        return ["powershell", "-NoProfile", "-Command", command] if os.name == "nt" else ["sh", "-c", command]

    @staticmethod
    def key(call, files=None):
        given = call["tool_input"]
        return files or given.get("command") or given.get("query")

    def steps(self, event):
        what = event["type"]
        if what in ("thread.started", "turn.started"):
            return
        item = event.get("item", event)
        kind = item["type"]
        if kind == "stderr" and "blocked by PreToolUse hook:" in item["message"]:
            refusal = dict(type="refused", message=item["message"].split("hook:", 1)[1])
            if self.cloud:
                consume(self.folder, None, refused=True, event=refusal, refusal=refusal["message"])
            yield refusal
            return
        if kind == "error" and "--dangerously-bypass-hook-trust" in item.get("message", ""):
            return
        if kind in ("command_execution", "file_change") or (self.cloud and kind == "web_search"):
            if kind == "web_search":
                key = item["query"]
            elif kind == "command_execution":
                key = _plain(item["command"])
            else:
                key = paths(self.workspace, [c["path"] for c in item["changes"]], cloud=self.cloud)
            ident = item.get("id")
            if ident in self.active:
                if what == "item.started" or self.active.pop(ident) != key:
                    raise Unchecked
                event["shown"] = True
            else:
                consume(self.folder, key, event=event)
                if what == "item.started":
                    self.active[ident] = key
        elif kind not in ("turn.completed", "agent_message", "error", "stderr", "reasoning", "todo_list", "turn.failed"):
            raise Unchecked
        yield event


class Claude:
    name = "Claude Code"
    login = "Start 'claude' and run /login first."
    approval = "allow"

    def __init__(self, folder, workspace=None):
        self.folder, self.active = folder, set()
        self.cloud = workspace is not None
        # Claude Code has the PowerShell tool only when this is set; without it a chat had no shell at all.
        self.env = {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"} if os.name == "nt" and self.cloud else {}
        self.workspace = workspace or folder / "copy"
        self.last = ""

    def argv(self, command, *, resume=None, brain="", photos=()):
        # Inline JSON loses its quotes when the Windows launcher is claude.cmd.
        settings = self.folder / "settings.json"
        hook = dict(type="command", command=command, timeout=TIMEOUT)
        settings.write_text(json.dumps({"hooks": {"PreToolUse": [dict(matcher="*", hooks=[hook])]}}), encoding="utf-8")
        persistence = ["--no-session-persistence"] if resume is None else (["--resume", resume] if resume else [])
        # Git's bash does not start behind the Windows wall (0xC0000142, measured 12-31); PowerShell does.
        shells = ["--disallowedTools", "Bash"] if os.name == "nt" and self.cloud else []
        live = ["--include-partial-messages"] if self.cloud else []      # the words as they are written
        # Its own settings stay out (--setting-sources ""), and with them the folder's CLAUDE.md: it is given by hand.
        said = self.folder / "instructions.md"
        told = ["--append-system-prompt-file", str(said)] if said.is_file() and said.stat().st_size else []
        return ["-p", "--output-format", "stream-json", "--verbose", *told, *live, *shells, "--setting-sources", "",
                "--strict-mcp-config", *persistence, *(["--model", brain] if brain else []), *(["--input-format", "stream-json"] if photos else []), "--settings", str(settings)]

    def say(self, text, images=()):
        if not images:
            return text
        kind = lambda i: "image/png" if base64.b64decode(i[:16]).startswith(PNG) else "image/jpeg"       # noqa: E731
        shown = [dict(type="image", source=dict(type="base64", media_type=kind(i), data=i)) for i in images]
        return json.dumps(dict(type="user", message=dict(role="user", content=[*shown, dict(type="text", text=text)]))) + "\n"

    def probe(self, command):
        return f'cmd /d /s /c "{command}"' if os.name == "nt" else ["sh", "-c", command]

    @staticmethod
    def key(call, _files=None):
        ident = call["tool_use_id"]
        if not isinstance(ident, str) or not ident:
            raise Unchecked("missing tool id")
        return ident

    def steps(self, event):
        what = event["type"]
        # Its stream has more kinds than these (a sign of life while a question is open stopped a good job, 12-31).
        # None of them runs a tool: that is always a tool_use and its tool_result.
        if what not in ("assistant", "user", "result", "stderr"):
            return
        if what == "stderr":
            # A refusal also appears in the checked tool_result.
            if not re.search(r"PreToolUse:.*hook error: DELEGATION\.md:", event["message"]):
                yield event
            return
        if what == "result":
            final = event.get("result", "")
            if event.get("is_error") or event["subtype"] != "success":
                yield dict(type="error", message=final or str(event.get("errors", "")))
                return
            if final and final != self.last:
                yield dict(type="agent_message", text=final)
            yield dict(type="turn.completed", usage=event.get("usage", {}), permission_denials=event.get("permission_denials", []))
            return
        if event.get("parent_tool_use_id"):
            raise Unchecked
        for block in event["message"]["content"]:
            if block["type"] != "thinking":
                yield self._step(block)

    def _step(self, block):
        kind = block["type"]
        if kind == "text":
            self.last = block["text"]
            return dict(type="agent_message", text=self.last)
        if kind == "tool_use":
            ident, given = block["id"], block["input"]
            if ident in self.active:
                raise Unchecked
            self.active.add(ident)
            target = given.get("command") or given.get("file_path") or given.get("pattern") or given.get("url", "")
            return dict(type="tool_use", id=ident, name=block["name"], text=f"{block['name']} {target}", input=given)
        if kind != "tool_result":
            raise Unchecked
        # Claude can announce the tool before the hook starts. The result must follow it.
        ident = self.key(block)
        event = dict(id=ident)
        denied = consume(self.folder, ident, refused=block.get("is_error") is True, event=event)
        self.active.discard(ident)
        content = block.get("content", "")
        if denied:
            return dict(event, type="refused", message=re.sub(r"^PreToolUse:\S+ hook error: ", "", str(content)))
        return dict(event, type="tool_result", output=content, is_error=block.get("is_error", False))


APPS = {"codex": Codex, "claude": Claude}


def brains(name):
    """The models the app offers, [id, name]. Codex keeps its list on the disk; Claude Code always knows these names."""
    if name == "claude":
        return [[n, n.capitalize()] for n in ("opus", "sonnet", "haiku")]
    try:
        cache = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
        return [[m["slug"], m["display_name"]] for m in json.loads(cache.read_bytes())["models"] if m["visibility"] == "list"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


BEHIND = {"codex": "@openai/codex/node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe", "claude": "@anthropic-ai/claude-code/bin/claude.exe"}


def program(name):
    """Where the app is. npm puts a .cmd in front of it on Windows, and cmd cuts an argument at a line break and runs what stands behind
    a `|` in it: every command with one of them failed (12-31). So the program itself is started when it is there."""
    found = shutil.which(name)
    if found and found.lower().endswith((".cmd", ".bat")):
        return next(map(str, (Path(found).parent / "node_modules").glob(BEHIND[name])), found)
    return found
