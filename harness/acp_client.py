"""Run a configured ACP v1 agent for one cloud chat turn."""
import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import tempfile
import threading
from itertools import islice
from pathlib import Path

from delegation import Gate

from . import cloud, helper, helper_hook, wall
from . import jsonrpc as rpc
from .helper_apps import APPS, PNG
from .helper_questions import edit_of
from .state import _atomic_write


def register(home, apps, models):
    try:
        entries = json.loads((home / "agents.json").read_bytes())
        if not isinstance(entries, dict):
            raise ValueError("expected an object keyed by agent ID")
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as exc:
        return [f"agents.json: {exc}"]
    warnings = []
    for key, entry in entries.items():
        try:
            if not re.fullmatch(r"[\w-]+", key) or key in APPS or key in models:
                raise ValueError("choose a distinct ID with letters, numbers, underscores or hyphens")
            if not isinstance(entry, dict):
                raise ValueError("expected an object with name and command")
            name, command = entry.get("name"), entry.get("command")
            needs = entry.get("needs", [])
            if not isinstance(name, str) or not name.strip():
                raise ValueError("expected a display name")
            for label, items in (("command", command), ("needs", needs)):
                if not isinstance(items, list) or not all(isinstance(v, str) and v.strip() and "\0" not in v for v in items):
                    raise ValueError(f"{label} must be an array of strings")
            if not command:
                raise ValueError("command must include a program")
            for folder in map(Path, needs):
                path = folder.expanduser()
                if not path.is_absolute() or not path.is_dir():
                    raise ValueError("needs must list existing folders by full path or ~/")
            apps[key] = dict(name=name, command=command, needs=needs, brains=[])
        except (ValueError, RuntimeError, OSError) as exc:
            warnings.append(f"agents.json [{key}]: {exc}")
    return warnings


KINDS = {"read": "read_file", "edit": "edit_file", "delete": "edit_file", "move": "edit_file",
         "execute": "bash", "fetch": "web_fetch", "search": "grep"}


def action(tool):
    kind = tool.get("kind", "other")
    raw = tool.get("rawInput")
    args = raw.copy() if isinstance(raw, dict) else {}
    name = tool.get("name") or tool.get("title") or kind
    name = "write_file" if kind == "edit" and name.lower() in ("write", "write_file") else KINDS.get(kind, name)
    if name == "bash" or ("command" in args and kind not in KINDS):
        name = "bash"
        args.setdefault("command", raw if isinstance(raw, str) else tool.get("title", ""))
        if isinstance(args["command"], list):
            args["command"] = " ".join(args["command"])
    elif name in helper_hook.FILES and "path" not in args:
        args["path"] = args.get("file_path") or args.get("filePath") or next(
            (p["path"] for p in tool.get("locations") or []), "")
    change = next((c for c in tool.get("content") or [] if c.get("type") == "diff"), None)
    if change and name in ("edit_file", "write_file") and not {"old_string", "new_string", "content"} & set(args):
        args.update(old_string=change.get("oldText") or "", new_string=change["newText"])
    return cloud.call(name, args, tool["toolCallId"])


class Turn(cloud.Turn):
    sid = ""
    prompting = False
    config = None

    def attempt(self, home, apps, text, ask, resume, policy):
        chat = self.chat
        self.app, self.policy, self.ask = apps[self.session.model], policy, ask
        program, *args = self.app["command"]
        if not (exe := shutil.which(program)):
            raise ValueError(f"Cannot find {program}. Check the command in agents.json.")
        self.command = [str(Path(exe).absolute()), *args]
        self.gate = Gate(helper.rules_file(Path(chat["folder"]), home), policy["cwd"])
        self.tools, self.decisions = {}, {}
        if policy["git"]:
            self.warn("git_notice", "This folder has hidden files. Git history is hidden too.")
        needs = [str(Path(p).expanduser().resolve()) for p in self.app["needs"]]
        room = wall.room(home, dict(chat, see=chat["see"] + needs)) if needs else policy
        try:
            with tempfile.TemporaryDirectory(dir=home) as tmp:
                prefix = wall.sandbox(apps.get("codex"), room, home, Path(tmp))
                if prefix:
                    return self.launch(prefix, resume, chat["brain"], text)
        except (OSError, sp.SubprocessError):
            # Once a prompt has gone out a retry could repeat an edit.
            if self.prompting or self.stopped.is_set():
                raise
        fingerprint = hashlib.sha256(json.dumps(self.command).encode()).hexdigest()
        if chat.get("unsandboxed") != fingerprint:
            reason = "The sandbox is unavailable for this agent, so it can access files outside this chat without asking."
            self.say(reason)
            if ask(dict(tool="ACP", target=self.app["name"], reason=reason)) != "y" or self.stopped.is_set():
                raise ValueError("Agent not started.")
            cloud.save(self.session, unsandboxed=fingerprint)
        return self.launch([], resume, chat["brain"], text)

    def launch(self, prefix, resume, brain, text):
        if self.stopped.is_set():
            return
        group = dict(creationflags=sp.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else dict(start_new_session=True)
        with sp.Popen([*prefix, *self.command], cwd=self.policy["cwd"], env=wall.environment(),
                      stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, **group) as proc:
            self.proc = proc
            timeout = threading.Timer(45, helper.stop, [proc])
            timeout.start()
            try:
                with rpc.stdio(proc.stdout, proc.stdin, client=True) as (self.messages, self.send):
                    self.setup(resume, brain)
                    timeout.cancel()
                    self.prompting = True
                    result = self.request("session/prompt", sessionId=self.sid, prompt=[*self.shown(), dict(type="text", text=text)])
                    self.usage = result.get("usage") or self.usage
                    if result["stopReason"] == "cancelled":
                        self.stopped.set()
                    elif result["stopReason"] != "end_turn":
                        raise ValueError(f"Agent stopped early ({result['stopReason']}).")
            finally:
                timeout.cancel()
                with contextlib.suppress(OSError, sp.TimeoutExpired):
                    proc.stdin.close()
                    proc.wait(.5)
                if proc.poll() is None:
                    helper.stop(proc)

    def setup(self, resume, brain):
        hello = self.request("initialize", protocolVersion=1,
                             clientCapabilities=dict(fs=dict(readTextFile=True, writeTextFile=True)))
        if hello.get("protocolVersion") != 1:
            raise ValueError("Expected ACP version 1.")
        self.sees = hello.get("agentCapabilities", {}).get("promptCapabilities", {}).get("image")
        can_load = hello.get("agentCapabilities", {}).get("loadSession")
        params = dict(cwd=self.policy["cwd"], mcpServers=[])
        if resume and can_load:
            session = self.request("session/load", sessionId=resume, **params)
            self.sid = resume
        else:
            session = self.request("session/new", **params)
            self.sid = session["sessionId"]
            if not isinstance(self.sid, str) or not self.sid:
                raise ValueError("Missing ACP session ID.")
            if can_load:
                cloud.save(self.session, resume=self.sid)
        choices = self.options(session if "configOptions" in session or "models" in session else hello)
        if brain:
            if brain not in dict(choices):
                raise ValueError("Choose a model offered by this agent.")
            if self.config:
                changed = self.request("session/set_config_option", sessionId=self.sid, configId=self.config, value=brain)
                if "configOptions" in changed:
                    self.options(changed)
            else:
                self.request("session/set_model", sessionId=self.sid, modelId=brain)

    def shown(self):
        if self.images and not self.sees:
            raise ValueError("This agent can't look at pictures.")
        return [dict(type="image", data=i, mimeType="image/png" if base64.b64decode(i[:16]).startswith(PNG) else "image/jpeg") for i in self.images]

    def stop(self):
        self.stopped.set()
        if self.prompting:
            # Even sending cancel can block if the agent has stopped reading its pipe.
            threading.Timer(.5, super().stop).start()
            with contextlib.suppress(OSError, ValueError):
                self.send(dict(jsonrpc="2.0", method="session/cancel", params=dict(sessionId=self.sid)))
        else:
            super().stop()

    def request(self, method, **params):
        if self.stopped.is_set():
            raise ValueError("Stopped.")
        self.send(dict(jsonrpc="2.0", id=method, method=method, params=params))
        for msg in self.messages:
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError("Invalid ACP message.")
            mid, name, data = msg.get("id"), msg.get("method"), msg.get("params", {})
            if not name and mid == method:
                if "error" in msg:
                    message = msg["error"]["message"]
                    if method == "session/load":
                        self.error = message
                    raise ValueError(message)
                return msg["result"] or {}
            if name == "session/update" and self.prompting and data.get("sessionId") == self.sid:
                self.update(data["update"])
            elif name and mid is not None:
                try:
                    if not self.prompting or data.get("sessionId") != self.sid:
                        raise ValueError("No active prompt for this session.")
                    result = self.respond(name, data)
                    reply = rpc.ok(mid, result) if result is not None else rpc.error(mid, rpc.METHOD_NOT_FOUND, "Unsupported method")
                except (ValueError, OSError, TypeError, KeyError) as exc:
                    reply = rpc.error(mid, rpc.INVALID_PARAMS, str(exc))
                self.send(reply)
            elif not name:
                raise ValueError("Unexpected ACP response.")
        raise BrokenPipeError(f"ACP agent exited during {method}.")

    def options(self, data):
        option = next((o for o in data.get("configOptions") or [] if o.get("category", o["id"]) == "model"), None)
        self.config = option and option["id"]
        if option:
            choices = [[v["value"], v["name"]] for group in option["options"] for v in group.get("options", [group])]
        else:
            choices = [[v["modelId"], v["name"]] for v in (data.get("models") or {}).get("availableModels", [])]
        self.app["brains"] = choices
        return choices

    def update(self, data):
        kind = data["sessionUpdate"]
        if kind == "agent_message_chunk":
            chunk = data["content"].get("text", "")
            self.pending += chunk
            self.emit("delta", {"text": chunk})
        elif kind == "agent_thought_chunk":
            self.emit("thinking", {"step": self.step})
        elif kind == "usage_update":
            self.usage = {k: v for k, v in data.items() if k != "sessionUpdate"}
        elif kind == "config_option_update":
            self.options(data)
        elif kind in ("tool_call", "tool_call_update"):
            self.flush()
            ident = data["toolCallId"]
            tool = self.tools.setdefault(ident, {})
            tool.update(data)
            if ident not in self.calls:
                call = action(tool)
                self.tool({}, dict(type="tool_use", id=ident, name=call["name"], input=call["arguments"]))
            if tool.get("status") in ("completed", "failed"):
                output = "\n".join(c.get("content", {}).get("text", "") for c in tool.get("content") or [])
                decision = self.decisions.get(ident, "reported")
                self.tool(dict(type="tool_result", check=dict(decision=decision)), dict(type="tool_result", id=ident,
                          output=output or tool.get("rawOutput", ""), is_error=tool["status"] == "failed"))

    def decide(self, name, args, locations=()):
        if self.stopped.is_set() or self.policy["talk"]:
            raise ValueError("Tools are disabled.")
        calls = [(name, args)]
        if name in helper_hook.FILES:
            if not args.get("path"):
                raise ValueError("Missing file path.")
            calls.extend((name, dict(path=p["path"])) for p in locations)
        automatic = helper_hook.automatic(self.policy, calls)
        decisions = [self.gate.decide(tool, given) for tool, given in calls]
        if name == "bash" and (shell := self.gate.decide("powershell", args)).rule:
            decisions.append(shell)
        for d in decisions:
            if d.decision == "never":
                raise ValueError(d.reason)
        if not automatic and (question := next((d for d in decisions if d.decision == "ask"), None)):
            target = args.get("command") or args.get("url") or args
            if name in helper_hook.FILES:
                target = ", ".join(dict.fromkeys(a["path"] for _, a in calls))
            if self.ask(dict(tool=name, target=target, reason=question.reason, edit=edit_of(args))) != "y":
                return "ask-denied"
            return "ask-approved"
        return "do"

    def respond(self, method, data):
        if method == "session/request_permission":
            ident = data["toolCall"]["toolCallId"]
            tool = self.tools.setdefault(ident, {})
            tool.update(data["toolCall"])
            call = action(tool)
            try:
                decision = self.decide(call["name"], call["arguments"], tool.get("locations") or [])
            except ValueError:
                decision = "never"
            self.decisions[ident] = decision
            kind = "allow_once" if decision in ("do", "ask-approved") else "reject_once"
            for option in data["options"]:
                if option["kind"] == kind and not self.stopped.is_set():
                    return dict(outcome=dict(outcome="selected", optionId=option["optionId"]))
            return dict(outcome=dict(outcome="cancelled"))
        if method in ("fs/read_text_file", "fs/write_text_file"):
            name = "read_file" if method == "fs/read_text_file" else "write_file"
            args = dict(path=data["path"], **({"content": data["content"]} if name == "write_file" else {}))
            if self.decide(name, args) == "ask-denied" or self.stopped.is_set():
                raise ValueError("Permission denied.")
            path = wall.check(self.policy, name, args)
            if name == "write_file":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data["content"].encode())
                return {}
            start, limit = (data.get("line") or 1) - 1, data.get("limit")
            with path.open(encoding="utf-8", newline="") as stream:
                return dict(content="".join(islice(stream, start, None if limit is None else start + limit)))
        return None


# The public registry's agents (github.com/agentclientprotocol/registry, 2026-12-31) that install a program of their own:
# ID | name | program | how it speaks ACP | where its login is, beside the folders named after it
KNOWN = """
amp|Amp|amp-acp||~/.config/amp ~/.local/share/amp
auggie|Auggie|auggie|--acp|~/.augment
autohand|Autohand Code|autohand|--acp|
bob|Bob|bob|acp|
cline|Cline|cline|--acp|
codebuddy|CodeBuddy|codebuddy|--acp|
copilot|GitHub Copilot|copilot|--acp|
cursor|Cursor|cursor-agent|acp|~/.cursor
devin|Devin|devin|acp|
dimcode|DimCode|dimcode|acp|
dirac|Dirac|dirac|--acp|
droid|Factory Droid|droid|exec --output-format acp-daemon|~/.factory
gemini|Gemini|gemini|--acp|
goose|goose|goose|acp|~/AppData/Roaming/Block/goose
grok|Grok Build|grok|agent stdio|
junie|Junie|junie|--acp=true|
kilo|Kilo|kilo|acp|
kimi|Kimi|kimi|acp|
muse-code|Muse Code|muse|acp|
nova|Nova|nova|acp|
opencode|OpenCode|opencode|acp|
pi|Pi|pi-acp||
qoder|Qoder|qodercli|--acp|
qwen|Qwen Code|qwen|--acp|
stakpak|Stakpak|stakpak|acp|
vibe|Mistral Vibe|vibe-acp||~/.vibe
vtcode|VT Code|vtcode|acp|
"""
LOGINS = ("~/.{}", "~/.config/{}", "~/.local/share/{}", "~/.local/state/{}", "~/AppData/Roaming/{}", "~/Library/Application Support/{}")


def found(apps, models):
    """Known agents installed on this computer and not among the chats yet: {ID: entry for agents.json}."""
    entries = {}
    for row in KNOWN.split("\n")[1:-1]:
        key, name, program, args, login = row.split("|")
        if key in apps or key in models or not shutil.which(program):
            continue
        needs = [*login.split(), *(place.format(n) for place in LOGINS for n in dict.fromkeys((key, program)))]
        entries[key] = dict(name=name, command=[program, *args.split()], needs=[p for p in dict.fromkeys(needs) if Path(p).expanduser().is_dir()])
    return entries


def change(home, apps, models, key, remove=False):
    entry = None if remove else found(apps, models).get(key)
    if not entry and not remove:
        raise ValueError("That agent is not installed here, or already in your chats.")
    path = home / "agents.json"
    entries = json.loads(path.read_bytes()) if path.exists() else {}         # a broken file is the owner's to mend, not to overwrite
    if not isinstance(entries, dict):
        raise ValueError("agents.json: expected an object keyed by agent ID")
    if not remove and key in entries:
        raise ValueError(f"agents.json already contains {key}. Check its settings before adding it.")
    entries.pop(key, None)
    _atomic_write(str(path), json.dumps({**entries, **({key: entry} if entry else {})}, indent=2, ensure_ascii=False))
