"""MCP client: connectors from <home>/mcp.json, the same format as Claude Desktop, Cursor and Claude Code.

    {"mcpServers": {
        "shop":  {"command": "npx", "args": ["-y", "some-mcp-server"], "env": {"SHOP_TOKEN": "${SHOP_TOKEN}"}},
        "fiverr": {"type": "http", "url": "https://mcp.example.com/mcp",
                   "headers": {"Authorization": "Bearer ${FIVERR_TOKEN}"}}}}

A server with `command` runs locally over stdio; one with `url` is a remote Streamable HTTP server. `${VAR}` and
`${VAR:-default}` in command, args, env, url and headers come from the environment, so mcp.json holds no secrets.
Each server's tools appear as mcp__<server>__<tool> and go through the gate like any other tool (no rule = Ask;
add `mcp__shop__*: *` under ## Do to let them run). Servers start on first use and stop with the harness. A server
that fails to start is skipped with a warning; the rest still work.
"""
from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import subprocess
import threading
import time
from collections.abc import Iterable

import httpx

from . import shell
from .instructions import read_text

PROTOCOL = "2025-06-18"
TIMEOUT = 60.0
_NAME = re.compile(r"[^a-zA-Z0-9_-]")
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


class MCPError(RuntimeError):
    pass


def expand(value):
    """${VAR} and ${VAR:-default} from the environment, in a string or any list/dict of strings."""
    if isinstance(value, str):
        return _VAR.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, list):
        return [expand(v) for v in value]
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    return value


class Server:
    """One MCP server. Subclasses move JSON-RPC messages; this class speaks the protocol."""

    def __init__(self, name: str):
        self.name = name
        self.next_id = 0
        self.tools: list[dict] = []
        self.lock = threading.Lock()

    def start(self) -> None:
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "vaultone", "version": "0.1"}})
        self._notify("notifications/initialized")
        self.tools = self.request("tools/list", {}).get("tools", [])
        if not isinstance(self.tools, list) or any(not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"] for t in self.tools):
            raise MCPError(f"{self.name}: invalid tools/list response")

    def request(self, method: str, params: dict) -> dict:
        with self.lock:
            self.next_id += 1
            msg = self._exchange({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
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

    def _exchange(self, msg: dict) -> dict:
        """Send a request; return the response with its id."""
        raise NotImplementedError

    def _notify(self, method: str) -> None:
        raise NotImplementedError

    def alive(self) -> bool:
        return True

    def stop(self) -> None:
        pass


class StdioServer(Server):
    """A local server: newline-delimited JSON-RPC over the child process's stdin and stdout."""

    def __init__(self, name: str, command: str, args=(), env=None, cwd=None):
        super().__init__(name)
        self.command, self.args = command, list(args or [])
        self.env, self.cwd = dict(env or {}), cwd
        self.proc = None

    def start(self) -> None:
        if self.proc:
            self.stop()
        env = dict(os.environ, **{k: str(v) for k, v in self.env.items()})
        self.proc = subprocess.Popen([self.command, *self.args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                     env=env, cwd=self.cwd, bufsize=1, start_new_session=os.name != "nt",
                                     shell=os.name == "nt" and not os.path.splitext(self.command)[1])
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc.stdout, self.lines), daemon=True, name=f"mcp-{self.name}").start()
        super().start()

    @staticmethod
    def _read(out, lines: queue.Queue) -> None:
        for line in out:
            lines.put(line)
        lines.put(None)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def _send(self, msg: dict) -> None:
        # A full pipe blocks the write itself, before we ever wait for a reply.
        timer = threading.Timer(TIMEOUT, shell._stop, [self.proc])
        timer.start()
        try:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise MCPError(f"{self.name}: no answer to {msg['method']}: {e}") from e
        finally:
            timer.cancel()
            timer.join()

    def _notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def _exchange(self, msg: dict) -> dict:
        deadline = time.monotonic() + TIMEOUT
        self._send(msg)
        while True:
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise queue.Empty
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                raise MCPError(f"{self.name}: no answer to {msg['method']} in {TIMEOUT:.0f}s") from None
            if line is None:
                raise MCPError(f"{self.name}: server exited")
            try:
                reply = json.loads(line)
            except ValueError:
                continue                              # servers sometimes log to stdout
            if isinstance(reply, dict) and reply.get("id") == msg["id"]:
                return reply                          # anything else: notifications, or requests we do not serve

    def stop(self) -> None:
        if self.proc:
            with self.proc:
                if self.proc.poll() is None:
                    shell._stop(self.proc)  # a launcher can leave its child holding both pipes


class HttpServer(Server):
    """A remote server over Streamable HTTP: each message is a POST; the reply is JSON or an event stream."""

    def __init__(self, name: str, url: str, headers=None, http: httpx.Client | None = None):
        super().__init__(name)
        self.url, self.headers = url, {k: str(v) for k, v in (headers or {}).items()}
        self.http = http or httpx.Client(timeout=TIMEOUT, follow_redirects=True)
        self.session, self.ended = "", False

    def start(self) -> None:
        self.session, self.ended = "", False
        super().start()

    def alive(self) -> bool:
        return not self.ended

    def _post(self, msg: dict) -> httpx.Response:
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                   "MCP-Protocol-Version": PROTOCOL, **self.headers}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        r = self.http.post(self.url, content=json.dumps(msg), headers=headers)
        if r.status_code >= 400:
            self.ended = r.status_code == 404 and bool(self.session)      # the protocol's word for: this session is over, begin a new one
            raise MCPError(f"{self.name}: HTTP {r.status_code} on {msg.get('method')}")
        self.session = r.headers.get("mcp-session-id", self.session)
        return r

    def _notify(self, method: str) -> None:
        self._post({"jsonrpc": "2.0", "method": method})

    def _exchange(self, msg: dict) -> dict:
        r = self._post(msg)
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            replies = [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")
                       and line[5:].strip()]
        else:
            body = r.json()
            replies = body if isinstance(body, list) else [body]
        reply = next((m for m in replies if isinstance(m, dict) and m.get("id") == msg["id"]), None)
        if reply is None:
            raise MCPError(f"{self.name}: no answer to {msg['method']}")
        return reply

    def stop(self) -> None:
        if self.session:                              # a failed goodbye is fine: idle sessions expire
            with contextlib.suppress(httpx.HTTPError):
                self.http.delete(self.url, headers={"Mcp-Session-Id": self.session, **self.headers})
        self.http.close()


class Hub:
    """Every configured server; tools named mcp__<server>__<tool>. A server starts when its tools are first asked for."""

    def __init__(self, config_path: str):
        self.servers: dict[str, Server] = {}
        self.warnings: list[str] = []
        self._started: set[str] = set()
        self._starting = threading.Lock()
        self.route: dict[str, tuple[str, str]] = {}      # mcp__server__tool -> (server, tool)
        if not os.path.isfile(config_path):
            return
        try:
            cfg = json.loads(read_text(config_path)).get("mcpServers") or {}
            if not isinstance(cfg, dict):
                raise ValueError("mcpServers must be an object keyed by server name")
        except (OSError, ValueError, AttributeError) as e:
            self.warnings.append(f"mcp.json unreadable: {e}")
            return
        for name, entry in cfg.items():
            if not isinstance(entry, dict) or entry.get("disabled"):
                continue
            s = expand(entry)
            if s.get("command"):
                server = StdioServer(name, s["command"], s.get("args"), s.get("env"), s.get("cwd"))
            elif s.get("url") and s.get("type", "http") in ("http", "streamable-http"):
                server = HttpServer(name, s["url"], s.get("headers"))
            else:
                self.warnings.append(f"mcp server {name}: needs a command or an http url "
                                     "(the old SSE transport is not supported)")
                continue
            self.servers[_NAME.sub("_", name)] = server

    def _start(self, name: str) -> None:
        with self._starting:
            if name in self._started or name not in self.servers:
                return
            try:
                self.servers[name].start()
                self._started.add(name)
            except Exception as e:                # one broken server never blocks the others
                self.warnings.append(f"mcp server {name} did not start: {e}")
                self.servers.pop(name).stop()

    def specs(self, servers: Iterable[str]) -> list[dict]:
        """The tools of these servers, started if they aren't running."""
        out = []
        for sname in sorted(servers):
            self._start(sname)
            for t in self.servers[sname].tools if sname in self.servers else ():
                schema = t.get("inputSchema") or {"type": "object", "properties": {}}
                base = name = f"mcp__{sname}__{_NAME.sub('_', t['name'])}"[:64]
                n = 1
                while self.route.get(name, (sname, t["name"])) != (sname, t["name"]):      # `report.daily` and `report_daily`: the second answered for both
                    n += 1
                    name = f"{base[:61]}_{n}"
                self.route[name] = (sname, t["name"])
                out.append({"name": name, "description": (t.get("description") or "")[:1000],
                            "parameters": schema})
        return out

    def call(self, name: str, args: dict) -> str:
        sname, tool = self.route[name]
        server = self.servers[sname]
        with self._starting:                          # one that crashed or was restarted stayed gone until VaultOne was started again (12-31)
            if not server.alive():
                server.start()
        return server.call(tool, args)

    def stop(self) -> None:
        for s in self.servers.values():
            s.stop()
