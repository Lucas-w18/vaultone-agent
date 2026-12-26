"""The terminal chat's screen: shows a turn as it happens and asks for approvals."""
from __future__ import annotations

import re
import time

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from .models.types import ToolCall
from .tools import No

COLORS = {"do": "green", "ask-approved": "yellow", "ask-denied": "red", "never": "bold red",
          "error": "red", "simulated": "magenta", "hook-blocked": "bold red"}
OUTPUT_LINES = 12
# Tools a person may allow for the rest of the chat. Posting, money and connectors ask every time.
ALWAYS_TOOLS = ("read_file", "write_file", "edit_file", "list_dir", "glob", "grep", "view_image", "bash",
                "web_search", "web_fetch", "browse")
SHELL_OPERATORS = re.compile(r"[;&|<>`$\n]")


def scope(call: ToolCall) -> tuple[str, str] | None:
    """What "always" would allow for this call: the tool, or the first two words of a simple command.
    None if it can't be allowed ahead."""
    if call.name not in ALWAYS_TOOLS:
        return None
    if call.name != "bash":
        return call.name, ""
    command = str(call.arguments.get("command", "")).strip()
    return "bash", command if SHELL_OPERATORS.search(command) else " ".join(command.split()[:2])


def _headline(args: dict) -> str:
    """The one argument that says what a call does."""
    for key in ("command", "path", "query", "url", "pattern", "name", "agent", "to", "title"):
        if args.get(key):
            return " ".join(str(args[key]).split())[:140]
    return " ".join(str(v) for v in args.values())[:140].replace("\n", " ")


def _details(call: ToolCall) -> str:
    """Everything a person needs to judge the call, uncut."""
    args = dict(call.arguments)
    change = [f"[{color}]{escape(f'{sign} {row}')}[/]"
              for key, sign, color in (("old_string", "-", "red"), ("new_string", "+", "green"))
              for row in str(args.pop(key, "")).splitlines()]
    return "\n".join([f"[bold]{escape(k)}[/]: {escape(str(v))}" for k, v in args.items()] + change)


def _clip(text: str, lines: int = OUTPUT_LINES) -> list[str]:
    rows = text.rstrip().splitlines()
    return rows if len(rows) <= lines else [*rows[:lines], f"... {len(rows) - lines} more lines"]


class Screen:
    """Give `on_event` to a turn and `approve` to its dispatcher."""

    def __init__(self, con: Console):
        self.con = con
        self.turn = None                        # the LongTurn in progress: approvals give the model up meanwhile
        self.allowed: set[tuple[str, str]] = set()
        self._status = None
        self._writing = False
        self.steps, self.tokens, self._began = 0, 0, 0.0

    # ── one turn ─────────────────────────────────────────────────────────────
    def begin(self) -> None:
        self.steps, self.tokens, self._began = 0, 0, time.monotonic()

    def end(self, context_length: int) -> None:
        self._quiet()
        used = f" · context {round(100 * self.tokens / context_length)}%" if self.tokens else ""
        self.con.print(f"[dim]{self.steps} steps · {time.monotonic() - self._began:.0f}s{used}[/]")

    def busy(self, text: str) -> None:
        self._quiet()
        self._status = self.con.status(f"[dim]{escape(text)}[/]")
        self._status.start()

    def _quiet(self) -> None:
        if self._status:
            self._status.stop()
            self._status = None
        if self._writing:
            self.con.print()
            self._writing = False

    def on_event(self, kind: str, data: dict) -> None:
        if kind == "thinking":
            self.steps = data["step"]
            self.busy("thinking")
        elif kind == "delta":
            if not self._writing:
                self._quiet()
                self._writing = True
            self.con.print(data["text"], end="", markup=False, highlight=False, soft_wrap=True)
        elif kind == "assistant":
            usage = data.get("usage") or {}
            self.tokens = (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0) or self.tokens
            streamed = self._writing
            self._quiet()
            if data["text"] and not streamed:
                self.con.print(data["text"], markup=False, highlight=False)
            if data["calls"]:
                self.busy(data["calls"][0]["name"])
        elif kind == "tool":
            self._tool(data)
        elif kind == "notice":
            self._quiet()
            self.con.print(f"[yellow]{escape(data['text'])}[/]")
        elif kind == "error":
            self._quiet()
            self.con.print(f"[red]error:[/] {escape(data['error'])}")

    def _tool(self, data: dict) -> None:
        self._quiet()
        call, args = data["call"], data["call"]["arguments"]
        color = "red" if data["is_error"] and data["decision"] == "do" else COLORS.get(data["decision"], "white")
        said = "" if data["decision"] == "do" else f" [{color}]{data['decision']}[/]"
        self.con.print(f"[{color}]●[/] [bold]{call['name']}[/] "
                       f"{escape(_headline(args) if isinstance(args, dict) else str(args)[:140])}{said}")
        if call["name"] == "edit_file" and not data["is_error"]:
            self._diff(data["content"])
        elif data["is_error"] or call["name"] == "bash":
            for row in _clip(data["content"]):
                self.con.print(f"  [dim]{escape(row)}[/]", highlight=False)

    def _diff(self, text: str) -> None:
        for row in _clip(text, 40):
            color = {"+": "green", "-": "red", "@": "cyan"}.get(row[:1], "dim")
            self.con.print(f"  [{color}]{escape(row)}[/]", highlight=False)

    # ── approvals ────────────────────────────────────────────────────────────
    def approve(self, call: ToolCall, reason: str) -> bool | No:
        """Show the exact action and ask. The model is free for other agents while the person decides."""
        allow = scope(call)
        if allow and allow in self.allowed:
            return True
        self._quiet()
        self.con.print(Panel(f"{_details(call)}\n\n[dim]{escape(reason)}[/]", title=f"allow {call.name}?",
                             border_style="yellow"))
        always = f" / a = always in this chat ({' '.join(x for x in allow if x)})" if allow else ""
        if self.turn is None:
            answer = self._ask(always)
        else:
            with self.turn.released():
                answer = self._ask(always)
        if len(answer) < 7:
            answer = answer.lower()
        if allow and answer in ("a", "always"):
            self.allowed.add(allow)
            return True
        if answer in ("y", "yes"):
            return True
        return No("" if answer in ("", "n", "no", "a", "always") else answer)

    def _ask(self, always: str) -> str:
        try:
            return self.con.input(escape(f"y = yes / n = no{always} / or type what you want instead: ")).strip()
        except EOFError:
            return "n"
