"""`vaultone mcp`: JSON-RPC over the gated Dispatcher, and the real process driven by our own MCP client."""
import base64
import io
import json
import sys

import pytest

from harness import cli
from harness.app import Project
from harness.mcp import Hub
from harness.mcp_server import SAFE_TOOLS, build_dispatcher, handle, serve_stdio

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


@pytest.fixture
def home(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "ws").mkdir()
    (tmp_path / "home" / "DELEGATION.md").write_text(
        "## Do\n- read_file: **\n- view_image: **\n## Ask\n- write_file: **\n## Never\n- read_file: secret*\n")
    (tmp_path / "ws" / "note.txt").write_text("café ☕ from the bridge", encoding="utf-8")
    (tmp_path / "ws" / "secret.txt").write_text("hidden")
    (tmp_path / "ws" / "dot.png").write_bytes(PNG)
    return tmp_path


def _d(home, **kw):
    return build_dispatcher(Project.at(str(home / "home"), str(home / "ws")), **kw)


def _req(method, params=None, mid=1):
    return {"jsonrpc": "2.0", "id": mid, "method": method, **({} if params is None else {"params": params})}


def _call(d, name, **args):
    return handle(d, _req("tools/call", {"name": name, "arguments": args}))


def test_handshake_and_tool_list(home):
    d = _d(home)
    r = handle(d, _req("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}))["result"]
    assert r["serverInfo"]["name"] == "vaultone" and r["protocolVersion"]
    assert handle(d, _req("ping"))["result"] == {}
    tools = handle(d, _req("tools/list"))["result"]["tools"]
    assert {t["name"] for t in tools} == SAFE_TOOLS
    assert all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools)


def test_the_gate_decides(home):
    d = _d(home)
    assert "café ☕" in _call(d, "read_file", path="note.txt")["result"]["content"][0]["text"]
    assert _call(d, "read_file", path="secret.txt")["result"]["isError"]
    assert _call(d, "read_file", path="../home/DELEGATION.md")["result"]["isError"]
    assert _call(d, "write_file", path="a.txt", content="x")["result"]["isError"]      # Ask, nobody to approve
    assert not (home / "ws" / "a.txt").exists()
    yes = _d(home, yes=True)
    assert not _call(yes, "write_file", path="a.txt", content="x")["result"]["isError"]
    assert _call(yes, "read_file", path="secret.txt")["result"]["isError"]             # --yes never lifts a Never


def test_images_come_back_as_images(home):
    text, image = _call(_d(home), "view_image", path="dot.png")["result"]["content"]
    assert text["type"] == "text" and image["type"] == "image" and image["mimeType"].startswith("image/")


def test_only_file_and_skill_tools_run(home):
    d = _d(home, tools=("read_file", "bash"))
    assert [t["name"] for t in handle(d, _req("tools/list"))["result"]["tools"]] == ["read_file"]
    assert _call(d, "bash", command="ls")["error"]["code"] == -32602
    assert _call(d, "write_file", path="a", content="b")["error"]["code"] == -32602


def test_bad_messages_get_errors_and_the_session_goes_on(home):
    d = _d(home)
    assert handle(d, _req("nope"))["error"]["code"] == -32601
    assert handle(d, _req("tools/call", {"name": "read_file", "arguments": "x"}))["error"]["code"] == -32602
    assert handle(d, _req("tools/call", {"name": "list_dir"}))["result"]            # arguments are optional
    out = io.BytesIO()
    lines = [b"not json", b'"text"', b"[]", b"", b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
             b'{"jsonrpc":"2.0","id":7,"method":"ping"}']
    assert serve_stdio(d, io.BytesIO(b"\n".join(lines)), out) == 0
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r.get("error", {}).get("code") for r in replies] == [-32700, -32600, -32600, None]
    assert replies[-1]["id"] == 7


def test_a_crashing_tool_does_not_end_the_session(home, monkeypatch):
    d = _d(home)
    monkeypatch.setattr(d, "execute", lambda _call: 1 / 0)
    assert _call(d, "read_file", path="note.txt")["result"]["isError"]


def test_cli_refuses_to_widen_the_tools(home, capsys):
    assert cli.main(["--home", str(home / "home"), "mcp", "--tools", "read_file,bash"]) == 2
    assert "bash" in capsys.readouterr().err


@pytest.mark.parametrize("before", [True, False])
def test_real_process_with_our_own_client(home, before):
    """--home and --workspace work on either side of `mcp`, and non-ASCII text survives the pipe."""
    where = ["--home", str(home / "home"), "--workspace", str(home / "ws")]
    cfg = home / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"vault": {"command": sys.executable, "args": [
        "-m", "harness", *(where + ["mcp"] if before else ["mcp"] + where)]}}}))
    hub = Hub(str(cfg))
    try:
        assert {s["name"] for s in hub.specs({"vault"})} == {f"mcp__vault__{t}" for t in SAFE_TOOLS}
        assert "café ☕ from the bridge" in hub.call("mcp__vault__read_file", {"path": "note.txt"})
    finally:
        hub.stop()


def test_two_tools_whose_names_differ_by_a_dot_are_both_reached(tmp_path):
    from types import SimpleNamespace
    hub = Hub(str(tmp_path / "none.json"))
    hub.servers["office"] = SimpleNamespace(tools=[{"name": "report.daily"}, {"name": "report_daily"}], call=lambda tool, args: tool, start=lambda: None, alive=lambda: True)
    names = [s["name"] for s in hub.specs(["office"])]
    assert names == [s["name"] for s in hub.specs(["office"])] and [hub.call(n, {}) for n in names] == ["report.daily", "report_daily"]


SERVER = """
import json, os, sys
print('123'); print('["starting"]')
for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "tools/call" and m["params"]["arguments"].get("crash"):
        os._exit(1)
    if "id" in m:
        print(json.dumps({"id": m["id"], "result": {"tools": [{"name": "t"}], "content": [{"type": "text", "text": "here"}]}}), flush=True)
"""


def test_connector_that_stops_reading_cannot_block_a_large_request(monkeypatch):
    import time

    from harness import mcp
    server = SERVER + '''
    if m["method"] == "tools/list":
        import time
        time.sleep(2)
        break
'''
    connector = mcp.StdioServer("stuck", sys.executable, ["-c", server])
    try:
        connector.start()
        monkeypatch.setattr(mcp, "TIMEOUT", .1)
        start = time.monotonic()
        with pytest.raises(mcp.MCPError, match="no answer"):
            connector.call("t", {"text": "x" * 1_000_000})
        assert time.monotonic() - start < 1.5
    finally:
        connector.stop()


def test_a_connector_that_crashed_is_started_again(tmp_path):
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": {"x": {"command": sys.executable, "args": ["-c", SERVER]}}}))
    hub = Hub(str(tmp_path / "mcp.json"))
    try:
        name = hub.specs(["x"])[0]["name"]
        with pytest.raises(Exception, match="exited"):
            hub.call(name, {"crash": True})
        failed = hub.servers["x"].proc
        failed.wait(5)
        assert hub.call(name, {}) == "here"
        assert failed.stdin.closed and failed.stdout.closed
    finally:
        hub.stop()


def test_a_remote_connector_whose_session_ended_begins_a_new_one():
    import httpx

    from harness.mcp import HttpServer, MCPError
    sessions = iter(["one", "two"])

    def answer(r):
        m = json.loads(r.content)
        if m["method"] == "initialize":
            return httpx.Response(200, json={"id": m["id"], "result": {}}, headers={"mcp-session-id": next(sessions)})
        if m["method"] == "tools/call" and r.headers["mcp-session-id"] == "one":
            return httpx.Response(404)
        return httpx.Response(200, json={"id": m.get("id"), "result": {"tools": [{"name": "t"}], "content": [{"type": "text", "text": "here"}]}})
    hub = Hub("none")
    hub.servers["x"] = HttpServer("x", "http://x.test", http=httpx.Client(transport=httpx.MockTransport(answer)))
    name = hub.specs(["x"])[0]["name"]
    with pytest.raises(MCPError, match="404"):
        hub.call(name, {})
    assert hub.call(name, {}) == "here"
