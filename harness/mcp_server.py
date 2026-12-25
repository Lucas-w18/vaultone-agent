"""MCP server: `vaultone mcp` offers the harness's file and skill tools to other MCP clients
(Claude Desktop, Cursor, Claude Code) as newline-delimited JSON-RPC over stdio. See docs/mcp.md.

Every call goes through the same Dispatcher and Gate as a chat: the home's DELEGATION.md decides,
built-in Nevers hold, and Ask rules are refused unless --yes. No shell, web, media, messages,
delegation or connectors: a client can't use this to leave the workspace.
"""
from __future__ import annotations

import contextlib
import json
import sys

from .cli import _version
from .mcp import PROTOCOL
from .tools import Dispatcher, ToolCall

SAFE_TOOLS = frozenset({"read_file", "list_dir", "glob", "grep", "view_image", "write_file", "edit_file",
                        "load_skill", "todo_write", "repo_map"})
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602


def build_dispatcher(project, yes: bool = False, tools=SAFE_TOOLS) -> Dispatcher:
    d = project.dispatcher(project.skills(), approve=lambda _call, _reason: yes)
    d.allowed_tools = tuple(sorted(SAFE_TOOLS & set(tools)))     # the dispatcher offers and runs nothing else
    d.mcp = None                                                 # don't start the home's own connectors
    return d


def handle(d: Dispatcher, msg) -> dict | None:
    """The reply to one decoded message; None for notifications, which never get one."""
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        return _error(None, INVALID_REQUEST, "expected a JSON-RPC request object")
    if "id" not in msg:
        return None
    mid, method, params = msg["id"], msg["method"], msg.get("params") or {}
    if not isinstance(params, dict):
        return _error(mid, INVALID_PARAMS, "params must be an object")
    if method == "initialize":
        return _ok(mid, {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                         "serverInfo": {"name": "vaultone", "version": _version()}})
    if method == "ping":
        return _ok(mid, {})
    if method == "tools/list":
        return _ok(mid, {"tools": [{"name": s["name"], "description": s["description"],
                                    "inputSchema": s["parameters"]} for s in d.specs()]})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            return _error(mid, INVALID_PARAMS, "tools/call needs a string name and an object of arguments")
        if not d.offers(name):
            return _error(mid, INVALID_PARAMS, f"unknown tool: {name}")
        try:
            res = d.execute(ToolCall(name, args))
        except Exception as e:  # noqa: BLE001 - one bad call must not end the client's session
            return _ok(mid, {"content": [{"type": "text", "text": f"error: {type(e).__name__}: {e}"}], "isError": True})
        images = [{"type": "image", "data": b64, "mimeType": _mime(b64)} for b64 in res.images]
        return _ok(mid, {"content": [{"type": "text", "text": res.content}, *images], "isError": res.is_error})
    return _error(mid, METHOD_NOT_FOUND, f"unknown method: {method}")


def serve_stdio(d: Dispatcher, inp=None, out=None) -> int:
    """Answer requests line by line until end of input. Bytes, not text: the protocol is UTF-8 whatever the
    console's code page. Anything a tool prints goes to stderr, so it can't corrupt the stream."""
    inp, out = inp or sys.stdin.buffer, out or sys.stdout.buffer
    with contextlib.redirect_stdout(sys.stderr):
        for line in inp:
            if not line.strip():
                continue
            try:
                reply = handle(d, json.loads(line))
            except ValueError:
                reply = _error(None, PARSE_ERROR, "parse error")
            if reply is not None:
                out.write(json.dumps(reply).encode() + b"\n")
                out.flush()
    return 0


def _mime(b64: str) -> str:
    return next((m for start, m in (("iVBOR", "image/png"), ("UklGR", "image/webp")) if b64.startswith(start)), "image/jpeg")


def _ok(mid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}
