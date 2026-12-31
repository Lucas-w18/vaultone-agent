"""VaultOne as an editor agent. ACP v1, schema 1.39.1, over JSON-RPC stdio."""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from delegation import paths

from . import jsonrpc as rpc
from .app import Project
from .checkpoints import checkpoint
from .cli import _version
from .gateway import rules
from .gpu import LongTurn
from .loop import MODES, NUDGES
from .mcp import _NAME, HttpServer, Hub, StdioServer
from .models import ToolCall
from .sessions import Session
from .tools import Dispatcher

APPROVAL_SECONDS = 300
KINDS = {"read_file": "read", "view_image": "read", "list_dir": "read", "write_file": "edit",
         "edit_file": "edit", "grep": "search", "glob": "search", "repo_map": "search",
         "web_search": "search", "web_fetch": "fetch", "bash": "execute", "todo_write": "think"}


def text_block(text):
    return {"type": "text", "text": text}


def prompt_text(blocks):
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Expected a prompt")
    parts = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
        elif isinstance(block, dict) and block.get("type") == "resource_link" and isinstance(block.get("uri"), str):
            parts.append(f"{block.get('name', 'Resource')}: {block['uri']}")
        else:
            raise ValueError("Send text or resource links")
    return "\n".join(parts)


def connectors(project, servers):
    # A Project's usual hub is shared by every chat in the home. Keep editor additions private to this one.
    if not isinstance(servers, list):
        raise ValueError("Expected a list of MCP servers")
    hub = Hub(os.path.join(project.home, "mcp.json"))
    try:
        for item in servers:
            name = _NAME.sub("_", item["name"])
            if not name or "__" in name or name in hub.servers:
                raise ValueError("Use a distinct MCP server name")
            if item.get("type", "stdio") == "stdio":
                env = {v["name"]: v["value"] for v in item["env"]}
                server = StdioServer(name, item["command"], item["args"], env, project.workspace)
            elif item["type"] == "http":
                server = HttpServer(name, item["url"], {v["name"]: v["value"] for v in item["headers"]})
            else:
                raise ValueError("Use stdio or HTTP for MCP")
            hub.servers[name] = server
    except (KeyError, TypeError, ValueError) as exc:
        hub.stop()
        raise ValueError("Invalid or duplicate MCP server. Use stdio or HTTP with distinct names.") from exc
    return hub


class Cancelled(Exception):
    pass


class EditorDispatcher(Dispatcher):
    """Report each call when it starts, even for a batch. Only inspect edits after the gate and hooks."""

    def execute(self, call):
        self.chat.check()
        self.diff = None
        self.chat.start(call)
        try:
            result = super().execute(call)
        except Exception:
            self.chat.finish(call, "Interrupted", True)
            raise
        self.chat.finish(call, result.content, result.is_error, self.diff)
        return result

    def _run(self, name, args, decision):
        self.chat.check()
        if name not in ("write_file", "edit_file") or self.gate.check("read_file", {"path": args["path"]}) != "do":
            return super()._run(name, args, decision)
        path = Path(self._path(args["path"]))
        try:
            old = path.read_bytes().decode() if path.is_file() else None
        except (OSError, UnicodeError):
            return super()._run(name, args, decision)
        result = super()._run(name, args, decision)
        if not result.is_error:
            with contextlib.suppress(OSError, UnicodeError):
                self.diff = {"type": "diff", "path": str(path), "oldText": old, "newText": path.read_bytes().decode()}
        return result


class Chat:
    def __init__(self, agent, params, load):
        self.agent = agent
        args = agent.args
        cwd = params.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute() or not os.path.isdir(cwd):
            raise ValueError("cwd must be an existing absolute directory")
        p = self.project = Project.at(args.home, cwd, args.models)
        self.skills = p.skills()
        if load:
            sid = params.get("sessionId")
            if not isinstance(sid, str) or not re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{4}", sid):
                raise ValueError("Invalid session ID")
            with open(os.path.join(p.sessions_dir, sid + ".jsonl"), encoding="utf8") as f:
                if json.loads(f.readline()).get("workspace") != p.workspace:
                    raise ValueError("Open this session in its original folder")
            self.history = []
            self.session = Session.resume(p.sessions_dir, sid, "", history=self.history)
            self.session.messages[0]["content"] = p.system_prompt(self.skills, self.session.mode)
            self.client = p.client(self.session.model)
        else:
            registry = p.registry()
            model = args.model or registry.default
            self.client = registry.client(model)
        self.dispatcher = p.dispatcher(self.skills, approve=self.approve, as_owner=True, cls=EditorDispatcher)
        self.dispatcher.chat = self
        self.dispatcher.mcp = connectors(p, params.get("mcpServers", []))
        if not load:
            self.session = Session.create(p.sessions_dir, model, p.system_prompt(self.skills, args.mode), args.mode,
                                          workspace=p.workspace)

    def update(self, event, **fields):
        self.agent.send({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": self.session.id, "update": {"sessionUpdate": event, **fields}}})

    def start(self, call):
        self.current = call
        self.update("tool_call", **self.details(call))

    def details(self, call):
        args = call.arguments if isinstance(call.arguments, dict) else {}
        path = args.get("path")
        target = path or args.get("command") or args.get("url") or args.get("pattern") or ""
        locations = [{"path": paths.resolve(path, self.project.workspace)}] if isinstance(path, str) and path else []
        return dict(toolCallId=call.id, name=call.name, title=f"{call.name} {target}".strip(), kind=KINDS.get(call.name, "other"),
                    status="in_progress", locations=locations, rawInput=call.arguments)

    def finish(self, call, text, failed, diff=None):
        content = [diff] if diff else [{"type": "content", "content": text_block(text)}]
        self.update("tool_call_update", toolCallId=call.id, status="failed" if failed else "completed", content=content)
        if not failed and call.name == "todo_write":
            self.update("plan", entries=[dict(content=i["text"], priority="medium",
                                              status="completed" if i["status"] == "done" else i["status"])
                                         for i in call.arguments["items"]])

    def replay(self):
        calls = {}
        for msg in self.history:
            role = msg["role"]
            text = msg.get("display", msg.get("content")) or ""
            if role in ("user", "assistant") and text and text not in NUDGES:
                self.update("user_message_chunk" if role == "user" else "agent_message_chunk", content=text_block(text))
            for c in msg.get("tool_calls", []):
                call = calls[c["id"]] = ToolCall(c["name"], c["arguments"], c["id"])
                self.start(call)
            if role == "tool" and (call := calls.pop(msg.get("tool_call_id"), None)):
                self.finish(call, text, msg.get("is_error"))
        del self.history

    def check(self):
        if self.cancel.is_set():
            raise Cancelled

    def approve(self, call, reason):
        self.check()
        gate = self.dispatcher.gate
        rule = None
        if self.current is call and not self.dispatcher._floor(call.name, call.arguments):
            rule = rules.always(gate, call.name, call.arguments)
        choices = [("allow_once", "Allow once"), ("reject_once", "Reject")]
        if rule:
            choices.insert(1, ("allow_always", f"Always allow {rule[0]} {rule[1]}"))
        details = self.details(call)
        details["title"] += f" ({reason})"
        with self.card.released():
            choice = self.agent.ask(self, details, [dict(optionId=k, kind=k, name=n) for k, n in choices])
            self.check()
        self.client.activate()
        self.check()
        if choice == "allow_always" and rule and rule == rules.always(gate, call.name, call.arguments):
            rules.allow(gate.rules_path, *rule)
            return True
        return choice == "allow_once"

    def event(self, kind, data):
        self.check()
        if kind == "thinking":
            self.streamed = False
            if data["step"] > 1:
                self.card.next_step(self.client)
        elif kind in ("delta", "assistant"):
            if data["text"] and (kind == "delta" or not self.streamed):
                self.update("agent_message_chunk", content=text_block(data["text"]))
            self.streamed = kind == "delta"

    def prompt(self, text, cancel):
        self.cancel = cancel
        self.check()
        p = self.project
        with LongTurn(p.home, owner=True, who="Editor chat", on_poll=self.check) as self.card:
            self.check()
            self.client.activate()
            agent = self.session.mode == "agent"
            files = checkpoint(p.workspace, p.home, text) if agent else ""
            self.check()
            result = self.session.run_turn(self.client, self.dispatcher if agent else None, text, files=files,
                                           stream=True, on_event=self.event, handoff_path=p.handoff_path,
                                           step_cap=self.agent.args.step_cap)
        self.check()
        if result.stop_reason == "error":
            raise RuntimeError("Model request failed")
        return {"stopReason": {"step_cap": "max_turn_requests", "blocked": "refusal"}.get(result.stop_reason, "end_turn")}


class Agent:
    """One worker owns the sessions and model. The reader stays free for replies and cancellation."""

    def __init__(self, args, send):
        self.args, self.send = args, send
        self.ready = False
        self.chats = {}
        self.turns = {}
        self.lock = threading.Lock()
        self.pending = None

    def ask(self, chat, details, options):
        mid = uuid.uuid4().hex
        answer = threading.Event()
        with self.lock:
            chat.check()
            self.pending, self.choice = (mid, answer, chat.session.id), None
        try:
            self.send({"jsonrpc": "2.0", "id": mid, "method": "session/request_permission",
                       "params": dict(sessionId=chat.session.id, toolCall=details, options=options)})
            return self.choice if answer.wait(APPROVAL_SECONDS) else None
        finally:
            with self.lock:
                self.pending = None

    def receive(self, msg, worker):
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            self.send(rpc.error(None, rpc.INVALID_REQUEST, "Expected a JSON-RPC 2.0 message"))
            return
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params", {})
        if "method" not in msg and ("result" in msg or "error" in msg):
            with self.lock:
                if self.pending and mid == self.pending[0] and not self.pending[1].is_set():
                    result = msg.get("result")
                    outcome = result.get("outcome") if isinstance(result, dict) and "error" not in msg else None
                    if isinstance(outcome, dict) and outcome.get("outcome") == "selected":
                        self.choice = outcome.get("optionId")
                    self.pending[1].set()
            return
        if not isinstance(method, str) or type(mid) not in (int, str, type(None)):
            self.send(rpc.error(None, rpc.INVALID_REQUEST, "Invalid request"))
            return
        if "id" not in msg:
            if method == "session/cancel" and isinstance(params, dict) and isinstance(params.get("sessionId"), str):
                self.cancel(params["sessionId"])
            return
        if not isinstance(params, dict):
            self.send(rpc.error(mid, rpc.INVALID_PARAMS, "Expected an object"))
            return
        cancel = threading.Event()
        if method == "session/prompt":
            with self.lock:
                self.turns[cancel] = params.get("sessionId")
        worker.submit(self.respond, mid, method, params, cancel)

    def cancel(self, sid=None):
        with self.lock:
            for flag, session in self.turns.items():
                if sid is None or session == sid:
                    flag.set()
            if self.pending and (sid is None or sid == self.pending[2]):
                self.pending[1].set()

    def respond(self, mid, method, params, cancel):
        try:
            result = self.dispatch(method, params, cancel)
            reply = rpc.error(mid, rpc.METHOD_NOT_FOUND, "Unknown method") if result is None else rpc.ok(mid, result)
        except Cancelled:
            reply = rpc.ok(mid, {"stopReason": "cancelled"})
        except (ValueError, FileNotFoundError) as exc:
            reply = rpc.error(mid, rpc.INVALID_PARAMS, str(exc))
        except Exception as exc:
            print(f"ACP {method} failed ({type(exc).__name__})", file=sys.stderr)
            reply = rpc.error(mid, -32603, "Could not complete the request")
        with self.lock:
            self.turns.pop(cancel, None)
            if cancel.is_set():
                reply = rpc.ok(mid, {"stopReason": "cancelled"})
        try:
            self.send(reply)
        except OSError:
            self.cancel()

    def dispatch(self, method, params, cancel):
        if method == "initialize":
            if type(params.get("protocolVersion")) is not int:
                raise ValueError("Expected a protocol version")
            self.ready = True
            return dict(protocolVersion=1, agentInfo=dict(name="vaultone", version=_version()), authMethods=[],
                        agentCapabilities=dict(loadSession=True, promptCapabilities={},
                                               mcpCapabilities=dict(http=True, sse=False)))
        if not self.ready:
            raise ValueError("Initialize first")
        if method in ("session/new", "session/load"):
            load = method == "session/load"
            chat = Chat(self, params, load)
            sid = chat.session.id
            if old := self.chats.get(sid):
                old.dispatcher.mcp.stop()
            self.chats[sid] = chat
            if load:
                chat.replay()
            modes = dict(currentModeId=chat.session.mode, availableModes=[dict(id=m, name=m.title()) for m in MODES])
            return {"modes": modes} if load else {"sessionId": sid, "modes": modes}
        if method not in ("session/set_mode", "session/prompt"):
            return None
        sid = params.get("sessionId")
        if not isinstance(sid, str) or sid not in self.chats:
            raise ValueError("Unknown session")
        chat = self.chats[sid]
        if method == "session/set_mode":
            mode = params.get("modeId")
            if mode not in MODES:
                raise ValueError("Choose chat or agent")
            chat.session.set_mode(mode, chat.project.system_prompt(chat.skills, mode))
            return {}
        return chat.prompt(prompt_text(params.get("prompt")), cancel)


def serve(args):
    # A native library or a child can write to descriptor 1 without going through sys.stdout.
    with os.fdopen(os.dup(1), "wb") as out:
        sys.stdout.flush()
        os.dup2(2, 1)
        try:
            return _serve(args, out)
        finally:
            sys.stdout.flush()
            os.dup2(out.fileno(), 1)


def _serve(args, out):
    with rpc.stdio(out=out) as (messages, send):
        agent = Agent(args, send)
        with ThreadPoolExecutor(max_workers=1) as worker:
            try:
                for msg in messages:
                    agent.receive(msg, worker)
            finally:
                agent.cancel()
        for chat in agent.chats.values():
            chat.dispatcher.mcp.stop()
    return 0
