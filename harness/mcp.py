"""MCP client (stdio): connectors from <home>/mcp.json, the same format as
Claude Desktop / Cursor / Claude Code:

    {"mcpServers": {"shopify": {"command": "npx", "args": ["-y", "some-mcp-server"],
                                "env": {"TOKEN_ENV_NAME": "..."}}}}

Each server's tools appear as mcp__<server>__<tool> and go through the gate
like any other tool (no rule = Ask; add `mcp__shopify__*: *` under ## Do to
let them run). Servers start on first use and stop with the harness. A server
that fails to start is skipped with a warning; the rest still work.
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading

PROTOCOL = "2025-06-18"
TIMEOUT = 60.0
_NAME = re.compile(r"[^a-zA-Z0-9_-]")


class MCPError(RuntimeError):
    pass


class Server:
    def __init__(self, name: str, command: str, args=(), env=None, cwd=None):
        self.name, self.command, self.args = name, command, list(args or [])
        self.env, self.cwd = dict(env or {}), cwd
        self.proc = None
        self.lines: queue.Queue = queue.Queue()
        self.next_id = 0
        self.tools: list[dict] = []
        self.lock = threading.Lock()

    def start(self) -> None:
        env = dict(os.environ, **{k: str(v) for k, v in self.env.items()})
        self.proc = subprocess.Popen([self.command, *self.args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                     env=env, cwd=self.cwd, bufsize=1,
                                     shell=os.name == "nt" and not os.path.splitext(self.command)[1])
        threading.Thread(target=self._read, daemon=True, name=f"mcp-{self.name}").start()
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "vaultone", "version": "0.1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = self.request("tools/list", {}).get("tools", [])

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def _send(self, msg: dict) -> None:
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict) -> dict:
        with self.lock:
            self.next_id += 1
            rid = self.next_id
            self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            while True:
                try:
                    line = self.lines.get(timeout=TIMEOUT)
                except queue.Empty:
                    raise MCPError(f"{self.name}: no answer to {method} in {TIMEOUT:.0f}s") from None
                if line is None:
                    raise MCPError(f"{self.name}: server exited")
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue                          # servers sometimes log to stdout
                if msg.get("id") != rid:
                    continue                          # notifications, or requests we do not serve
                if "error" in msg:
                    raise MCPError(f"{self.name}: {msg['error'].get('message', msg['error'])}")
                return msg.get("result") or {}

    def call(self, tool: str, args: dict) -> str:
        res = self.request("tools/call", {"name": tool, "arguments": args})
        parts = []
        for c in res.get("content") or []:
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            else:
                parts.append(f"[{c.get('type')} content not shown]")
        text = "\n".join(parts) or json.dumps(res.get("structuredContent") or {}, ensure_ascii=False)
        if res.get("isError"):
            raise MCPError(text or "tool error")
        return text

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class Hub:
    """Every configured server; tools named mcp__<server>__<tool>."""

    def __init__(self, config_path: str):
        self.servers: dict[str, Server] = {}
        self.warnings: list[str] = []
        self._started = False
        self.route: dict[str, tuple[str, str]] = {}      # mcp__server__tool -> (server, tool)
        if not os.path.isfile(config_path):
            return
        try:
            with open(config_path, encoding="utf-8") as f:
                cfg = json.load(f).get("mcpServers") or {}
        except (OSError, ValueError, AttributeError) as e:
            self.warnings.append(f"mcp.json unreadable: {e}")
            return
        for name, s in cfg.items():
            if isinstance(s, dict) and s.get("command") and not s.get("disabled"):
                self.servers[_NAME.sub("_", name)] = Server(name, s["command"], s.get("args"), s.get("env"), s.get("cwd"))

    def _start(self) -> None:
        if self._started:
            return
        self._started = True
        for name, s in list(self.servers.items()):
            try:
                s.start()
            except Exception as e:                # one broken server never blocks the others
                self.warnings.append(f"mcp server {name} did not start: {e}")
                s.stop()
                del self.servers[name]

    def specs(self) -> list[dict]:
        self._start()
        out = []
        for sname, s in self.servers.items():
            for t in s.tools:
                schema = t.get("inputSchema") or {"type": "object", "properties": {}}
                name = f"mcp__{sname}__{_NAME.sub('_', t['name'])}"[:64]
                self.route[name] = (sname, t["name"])
                out.append({"name": name, "description": (t.get("description") or "")[:1000],
                            "parameters": schema})
        return out

    def call(self, name: str, args: dict) -> str:
        sname, tool = self.route[name]
        return self.servers[sname].call(tool, args)

    def stop(self) -> None:
        for s in self.servers.values():
            s.stop()
