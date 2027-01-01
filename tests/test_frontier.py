"""Web, recall, checkpoints, MCP, notify, todo, delegate, heartbeat."""
import json
import os
import re
import shutil
import sys
import textwrap
import time
from pathlib import Path

import httpx
import pytest

from harness import checkpoints, notify, recall, tools, web
from harness.checkpoints import Checkpoints
from harness.mcp import Hub
from harness.models.types import ToolCall
from harness.scheduler import _heartbeat, heartbeat_job
from harness.tools import Dispatcher


# ── web ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", ["http://127.0.0.1:8765/", "http://localhost:11434/api/tags", "http://10.0.0.1/",
                                 "http://192.168.1.1/", "http://100.101.1.2/", "http://169.254.169.254/latest",
                                 "http://[::1]/", "file:///C:/Windows/win.ini", "ftp://example.com/"])
def test_web_refuses_local_and_private(url):
    with pytest.raises(web.WebRefused):
        web.address(url)


def test_web_redirect_to_private_is_refused():
    def handler(req):
        return httpx.Response(302, headers={"location": "http://127.0.0.1:8765/api/state"})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    orig = web.address
    web.address = lambda u: None if "public.test" in u else orig(u)
    try:
        with pytest.raises(web.WebRefused):
            web.fetch("http://public.test/", client=c)
    finally:
        web.address = orig


def test_web_sends_a_sites_cookie_back_after_a_redirect_and_to_no_other_site(monkeypatch):
    monkeypatch.setattr(web, "address", lambda u: "203.0.113.7")
    seen = []

    def handler(req):
        seen.append((req.headers["host"], req.headers.get("cookie")))
        if req.headers["host"] == "other.test":
            return httpx.Response(200, text="done")
        if req.headers.get("cookie") == "seen=1":
            return httpx.Response(302, headers={"location": "https://other.test/"})
        return httpx.Response(302, headers={"location": "/item", "set-cookie": "seen=1; Domain=.shop.test; Path=/"})
    web.fetch("https://www.shop.test/item", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == [("www.shop.test", None), ("www.shop.test", "seen=1"), ("other.test", None)]


def test_web_fetch_text_and_untrusted_marker(monkeypatch):
    page = "<html><head><title>Hi</title><script>evil()</script></head><body><p>Hello</p><p>World</p></body></html>"
    c = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text=page, headers={"content-type": "text/html"})))
    monkeypatch.setattr(web, "address", lambda u: None)
    out = web.fetch("http://public.test/", client=c)
    assert out.startswith("[UNTRUSTED WEB CONTENT") and "Hi" in out and "Hello" in out and "evil" not in out


def test_web_reads_mixed_case_html_content_type():
    page = httpx.Response(200, headers={"Content-Type": "Text/HTML; charset=UTF-8"},
                          text="<p>Open</p><script>hidden()</script>")
    assert web.readable(page) == ("", "Open")


def test_ddg_parse():
    page = ('<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fex.com%2Fa&amp;rut=x">'
            'Ex <b>A</b></a><a class="result__snippet" href="#">snip &amp; more</a>')
    assert web._parse_ddg(page) == [("Ex A", "https://ex.com/a", "snip & more")]


# ── recall ───────────────────────────────────────────────────────────────────
def _session(home, sid, msgs):
    os.makedirs(os.path.join(home, "sessions"), exist_ok=True)
    with open(os.path.join(home, "sessions", sid + ".jsonl"), "w", encoding="utf-8") as f:
        for role, text in msgs:
            f.write(json.dumps({"type": "message", "message": {"role": role, "content": text}}) + "\n")


def test_search_sessions(tmp_path):
    home = str(tmp_path)
    _session(home, "20261201-aaa", [("user", "pick a supplier for the posture corrector"),
                                    ("assistant", "CJ has it at 4 dollars")])
    _session(home, "20261202-bbb", [("user", "write a poem")])
    out = recall.search(home, "posture supplier")
    assert "20261201-aaa" in out and "bbb" not in out
    _session(home, "20261202-bbb", [("user", "write a poem"), ("user", "posture supplier again")])
    assert "20261202-bbb" in recall.search(home, "posture supplier")      # re-indexed on change
    assert "nothing found" in recall.search(home, 'zzz" OR "')            # quotes cannot break the query


# ── checkpoints ──────────────────────────────────────────────────────────────
@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_checkpoint_recovers_after_interrupted_init(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    cp = Checkpoints(str(ws), str(tmp_path))
    os.makedirs(cp.store)  # stopped after mkdir, before git init
    assert cp.mark("before turn: edit")


@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_checkpoint_undo(tmp_path):
    ws, home = tmp_path / "ws", tmp_path / "home"
    ws.mkdir()
    (ws / "a.txt").write_text("one")
    cp = Checkpoints(str(ws), str(home))
    assert cp.snapshot("before turn: edit a") is not None
    (ws / "a.txt").write_text("two")
    (ws / "new.txt").write_text("made by the turn")
    assert "undone" in cp.undo()
    assert (ws / "a.txt").read_text() == "one" and not (ws / "new.txt").exists()
    assert not (ws / ".git").exists()                        # the shadow repo is not in the workspace
    assert cp.undo() == "nothing to undo"


@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_undo_keeps_oversized_changes(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    cp = Checkpoints(str(ws), str(tmp_path))
    p = ws / "work"
    for text in ("one", "two"):
        p.write_text(text)
        assert cp.snapshot(checkpoints.TURN + text)
    monkeypatch.setattr(checkpoints, "MAX_BYTES", 3)
    p.write_text("unsaved")
    assert "too large" in cp.undo()
    assert p.read_text() == "unsaved"


@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_a_workspace_with_huge_files_is_not_copied(tmp_path, monkeypatch):
    """A benchmark task's folder can hold gigabytes of video or model files, and the run waited for the copy."""
    ws, home = tmp_path / "ws", tmp_path / "home"
    ws.mkdir()
    (ws / "a name with spaces.txt").write_text("small")
    cp = Checkpoints(str(ws), str(home))
    assert cp.snapshot("before turn: small") is not None
    monkeypatch.setattr(checkpoints, "MAX_BYTES", 1000)
    (ws / "video.bin").write_bytes(b"x" * 2000)
    assert cp.snapshot("before turn: big") is None and len(cp.turns()) == 1
    (ws / ".gitignore").write_text("*.bin\n")
    assert cp.snapshot("before turn: ignored") is not None       # what git leaves out does not count


# ── MCP ──────────────────────────────────────────────────────────────────────
FAKE_SERVER = textwrap.dedent('''
    import json, sys
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        if m["method"] == "initialize":
            r = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}
        elif m["method"] == "tools/list":
            r = {"tools": [{"name": "add", "description": "add two numbers", "inputSchema": {
                "type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                "required": ["a", "b"]}}]}
        elif m["method"] == "tools/call":
            a = m["params"]["arguments"]
            r = {"content": [{"type": "text", "text": str(a["a"] + a["b"])}]}
        print("log noise on stdout")
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
''')


def test_mcp_tools_go_through_gate(tmp_path):
    from delegation import Gate
    srv = tmp_path / "srv.py"
    srv.write_text(FAKE_SERVER)
    cfg = tmp_path / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"calc": {"command": sys.executable, "args": [str(srv)]},
                                              "broken": {"command": "does-not-exist-xyz"}}}))
    hub = Hub(str(cfg))
    try:
        rules = tmp_path / "DELEGATION.md"
        rules.write_text("## Do\n- mcp__calc__*: *\n")
        d = Dispatcher(str(tmp_path / "ws"), Gate(rules_path=str(rules), workspace=str(tmp_path / "ws")), mcp=hub,
                       allowed_tools=("mcp__calc__add", "mcp__broken__x"))
        assert "mcp__calc__add" in [s["name"] for s in d.specs()]
        assert "broken" in " ".join(hub.warnings)
        r = d.execute(ToolCall("mcp__calc__add", {"a": 2, "b": 3}))
        assert r.content.startswith("[UNTRUSTED") and r.content.endswith("\n5") and r.decision == "do"      # somebody else's server: data, not orders
        assert d.execute(ToolCall("mcp__calc__add", {"a": 2})).is_error      # schema checked
    finally:
        hub.stop()


def test_malformed_mcp_list_does_not_prevent_chat(tmp_path):
    from harness.app import Project

    (tmp_path / "mcp.json").write_text('{"mcpServers":[{"name":"local"}]}')
    p = Project.at(str(tmp_path))
    assert p.dispatcher(p.skills()).mcp.warnings


def test_mcp_bad_tool_list_does_not_break_the_other_connectors(tmp_path):
    from harness.mcp import StdioServer
    hub = Hub(str(tmp_path / "none"))
    broken = FAKE_SERVER.replace('"name": "add"', '"name": None')
    hub.servers["bad"] = StdioServer("bad", sys.executable, ["-c", broken])
    hub.servers["ok"] = StdioServer("ok", sys.executable, ["-c", FAKE_SERVER])
    try:
        assert [s["name"] for s in hub.specs(["bad", "ok"])] == ["mcp__ok__add"]
        assert hub.warnings and "bad" in hub.warnings[0]
    finally:
        hub.stop()


def test_mcp_stop_reaps_and_closes_the_pipes():
    from harness.mcp import StdioServer
    server = StdioServer("calc", sys.executable, ["-c", FAKE_SERVER])
    try:
        server.start()
    finally:
        server.stop()
    assert server.proc.returncode is not None
    assert server.proc.stdin.closed and server.proc.stdout.closed


def test_mcp_noise_does_not_extend_the_deadline(monkeypatch):
    from harness import mcp
    server = mcp.StdioServer("noisy", "unused")
    server._send = lambda msg: None
    elapsed = 0
    monkeypatch.setattr(time, "monotonic", lambda: elapsed)

    class Noise:
        def get(self, timeout):
            nonlocal elapsed
            elapsed += mcp.TIMEOUT / 2
            return "noise" if elapsed <= mcp.TIMEOUT else '{"id":1,"result":{}}'

    server.lines = Noise()
    with pytest.raises(mcp.MCPError, match="no answer"):
        server.request("tools/list", {})



def _remote_mcp(sse: bool):
    """A Streamable HTTP MCP server: replies as JSON or as an event stream, and keeps a session id."""
    seen = []

    def handler(req):
        if req.method == "DELETE":
            seen.append(("DELETE", req.headers.get("mcp-session-id")))
            return httpx.Response(200)
        m = json.loads(req.content)
        seen.append((m["method"], req.headers.get("mcp-session-id"), req.headers.get("authorization")))
        if "id" not in m:
            return httpx.Response(202)
        r = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}},
             "tools/list": {"tools": [{"name": "find", "inputSchema": {"type": "object"}}]},
             "tools/call": {"content": [{"type": "text", "text": "3 sellers"}]}}[m["method"]]
        reply = {"jsonrpc": "2.0", "id": m["id"], "result": r}
        headers = {"mcp-session-id": "s1"} if m["method"] == "initialize" else {}
        if sse:
            note = json.dumps({"jsonrpc": "2.0", "method": "notifications/progress", "params": {}})
            body = f"event: message\ndata: {note}\n\nevent: message\ndata: {json.dumps(reply)}\n\n"
            return httpx.Response(200, text=body, headers={**headers, "content-type": "text/event-stream"})
        return httpx.Response(200, json=reply, headers=headers)
    return httpx.Client(transport=httpx.MockTransport(handler)), seen


@pytest.mark.parametrize("sse", [False, True])
def test_remote_mcp_server_over_streamable_http(sse):
    from harness.mcp import HttpServer
    http, seen = _remote_mcp(sse)
    s = HttpServer("market", "https://mcp.example/mcp", {"Authorization": "Bearer t"}, http=http)
    s.start()
    assert [t["name"] for t in s.tools] == ["find"]
    assert s.call("find", {"brief": "logo"}) == "3 sellers"
    s.stop()
    assert seen[0] == ("initialize", None, "Bearer t")
    assert all(sid == "s1" for _, sid, *_ in seen[1:])              # the session id rides on every later message
    assert seen[-1][0] == "DELETE"


def test_mcp_json_takes_claude_code_entries_and_expands_env(tmp_path, monkeypatch):
    from harness.mcp import HttpServer, StdioServer
    monkeypatch.setenv("MARKET_TOKEN", "abc")
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": {
        "market": {"type": "http", "url": "https://mcp.example/mcp",
                   "headers": {"Authorization": "Bearer ${MARKET_TOKEN}"}},
        "local": {"command": "${PYTHON:-python}", "args": ["srv.py"], "env": {"K": "${MISSING:-none}"}},
        "old": {"type": "sse", "url": "https://mcp.example/sse"},
        "off": {"command": "x", "disabled": True}}}))
    hub = Hub(str(tmp_path / "mcp.json"))
    market, local = hub.servers["market"], hub.servers["local"]
    assert isinstance(market, HttpServer) and market.headers == {"Authorization": "Bearer abc"}
    assert isinstance(local, StdioServer) and local.command == "python" and local.env == {"K": "none"}
    assert set(hub.servers) == {"market", "local"} and "old" in " ".join(hub.warnings)


# ── notify ───────────────────────────────────────────────────────────────────
def test_notify(tmp_path):
    home = str(tmp_path)
    assert notify.send(home, "t", "x") == 0                  # no notify.json = off
    (tmp_path / "notify.json").write_text(json.dumps({"ntfy": "https://ntfy.example/topic",
                                                      "telegram": {"bot_token": "1:A", "chat_id": "9"}}))
    seen = []

    def handler(req):
        seen.append((req.url.host, req.content.decode()))
        return httpx.Response(200)
    assert notify.send(home, "income", "3 drafts ready", client=httpx.Client(transport=httpx.MockTransport(handler))) == 2
    assert seen[0] == ("ntfy.example", "3 drafts ready") and seen[1][0] == "api.telegram.org"


def test_notify_without_detail_keeps_the_text_off_the_relay(tmp_path):
    (tmp_path / "notify.json").write_text(json.dumps({"ntfy": "https://ntfy.example/topic", "detail": False}))
    seen = []

    def handler(req):
        seen.append((req.headers["Title"], req.content.decode()))
        return httpx.Response(200)
    assert notify.send(str(tmp_path), "income asks", "the supplier price is 4.20",
                       client=httpx.Client(transport=httpx.MockTransport(handler))) == 1
    assert seen == [("income asks", "Open VaultOne to read it.")]


# ── todo, delegate, tool offering ────────────────────────────────────────────
def test_todo_and_optional_tools(tmp_path):
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    names = {s["name"] for s in d.specs()}
    assert "todo_write" in names and not names & {"web_fetch", "delegate", "search_sessions"}
    r = d.execute(ToolCall("todo_write", {"items": [{"text": "find products", "status": "done"},
                                                        {"text": "write copy", "status": "in_progress"}]}))
    assert r.content.startswith("plan (1/2 done)") and "[>] write copy" in r.content


def test_delegate_runs_named_agent(tmp_path):
    calls = []
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), delegate_fn=lambda a, t: calls.append((a, t)) or "ok")
    r = d.execute(ToolCall("delegate", {"agent": "@coder", "task": "fix it"}))
    assert r.content == "ok" and calls == [("coder", "fix it")]


def test_project_delegate_depth_and_agent_index(tmp_path):
    from harness.app import Project
    home = tmp_path / "home"
    (home / "agents").mkdir(parents=True)
    (home / "agents" / "coder.md").write_text("---\nmode: agent\n---\nYou write code.\n")
    p = Project.at(str(home))
    skills = p.skills()
    top = p.dispatcher(skills)
    assert top.delegate_fn is not None and top.web and top.sessions_home
    assert p.dispatcher(skills, depth=1).delegate_fn is None
    assert "@coder: You write code." in p.system_prompt(skills)
    with pytest.raises(LookupError):
        top.delegate_fn("nobody", "x")


# ── heartbeat ────────────────────────────────────────────────────────────────
def test_heartbeat_file(tmp_path):
    from harness.app import Project
    home = tmp_path / "home"
    home.mkdir()
    p = Project.at(str(home))
    assert heartbeat_job(p) is None
    hb = home / "HEARTBEAT.md"
    hb.write_text("# Heartbeat\n<!-- add checks below -->\n")
    assert heartbeat_job(p) is None                           # only headings/comments: off
    hb.write_text("---\nevery: 30m\n---\n# Heartbeat\n- any failed runs in ops/logs?\n")
    assert _heartbeat(str(hb)) == ("30m", "# Heartbeat\n- any failed runs in ops/logs?")
    j = heartbeat_job(p)
    assert j.name == "heartbeat" and j.every == 1800


def test_agent_editor_web_checkbox(tmp_path):
    from harness.app import Project
    from harness.gateway import agent_editor
    p = Project.at(str(tmp_path / "home"))
    reg = p.registry()
    a = agent_editor.save(p, reg, {"name": "scout", "description": "finds products", "can_act": True, "web": True})
    assert "web_fetch" in a.tools and "bash" not in a.tools and agent_editor.view(a)["web"]
    b = agent_editor.save(p, reg, {"name": "writer", "description": "writes", "can_act": True})
    assert "web_fetch" not in b.tools and not agent_editor.view(b)["web"]


def test_heartbeat_template_is_off(tmp_path):
    from harness.app import Project
    from harness.init import TEMPLATES_DIR
    home = tmp_path / "home"
    home.mkdir()
    shutil.copy(os.path.join(TEMPLATES_DIR, "HEARTBEAT.md"), home / "HEARTBEAT.md")
    assert heartbeat_job(Project.at(str(home))) is None


# ── learning loop ────────────────────────────────────────────────────────────
def test_learned_skills_are_untrusted_capped_and_curated(tmp_path):
    from harness import learn
    from harness.app import Project
    home = tmp_path / "home"
    p = Project.at(str(home))
    assert "saved" in learn.write_skill(str(home), "Post to TikTok!", "when posting", "1. open\n2. post")
    assert "updated" in learn.write_skill(str(home), "post-to-tiktok", "when posting", "1. open\n2. post v2")
    sk = p.skills().get("post-to-tiktok")
    assert sk is not None and not sk.trusted and "v2" in sk.body
    with pytest.raises(ValueError):
        learn.write_skill(str(home), "big", "x", "y" * 9000)
    learn.mark_used(str(home), sk.path)
    assert learn.curate(str(home)) == []
    assert learn.curate(str(home), now=time.time() + 91 * 86400) == ["post-to-tiktok"]
    assert p.skills().get("post-to-tiktok") is None
    # agents cannot write the folder directly; only skill_write can
    d = p.dispatcher(p.skills(), approve=lambda c, r: True)
    r = d.execute(ToolCall("write_file", {"path": str(home / "learned-skills" / "x" / "SKILL.md"), "content": "hi"}))
    assert r.decision == "never"


def test_learn_picks_working_sessions_once(tmp_path):
    from harness import learn
    home = str(tmp_path)
    sd = tmp_path / "sessions"
    sd.mkdir()

    def sess(sid, model, tools):
        with open(sd / f"{sid}.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "meta", "model": model}) + "\n")
            f.write(json.dumps({"type": "message", "message": {"role": "user", "content": "do it"}}) + "\n")
            for _ in range(tools):
                f.write(json.dumps({"type": "message", "message": {"role": "tool", "name": "grep", "content": "x"}}) + "\n")
    sess("a", "build_model", 3)
    sess("b", "build_model", 1)          # too little work
    sess("c", "@learn", 5)               # its own review sessions are never reviewed
    state = {}
    todo = learn.pending(home, state)
    assert [t[0] for t in todo] == ["a"] and "[tool grep]" in todo[0][2]
    state["a"] = todo[0][1]
    assert learn.pending(home, state) == []


# ── hooks ────────────────────────────────────────────────────────────────────
@pytest.fixture(params=["as is"] + (["wsl launcher first", "git bash first", "no bash"] if os.name == "nt" else []))
def shell(request, tmp_path, monkeypatch):
    """Every shell a hook can meet. The launcher is a stand-in: choosing it fails to start."""
    if request.param == "as is":
        return ""
    launcher = tmp_path / "Microsoft" / "WindowsApps"
    launcher.mkdir(parents=True)
    (launcher / "bash.exe").write_bytes(b"")
    real = tools._windows_bash()
    if request.param == "no bash":
        monkeypatch.setattr(tools, "_windows_bash", lambda: None)
        return "& "                                     # PowerShell needs it to run a quoted path
    if not real:
        pytest.skip("Git Bash is not installed")
    order = [str(launcher), str(Path(real).parent)]
    if request.param == "git bash first":
        order.reverse()
    monkeypatch.setenv("PATH", os.pathsep.join([*order, os.environ["PATH"]]))
    return ""


def test_hooks_block_and_feed_back(tmp_path, shell):
    ws = tmp_path / "ws"
    ws.mkdir()
    py = sys.executable.replace("\\", "/")
    pre = tmp_path / "pre.py"
    pre.write_text("import json,sys\nd=json.load(sys.stdin)\n"
                   "sys.exit(2 if 'secret' in d['tool_input'].get('path','') else 0) or None\n")
    post = tmp_path / "post.py"
    post.write_text("import json,sys\nd=json.load(sys.stdin)\nprint('tests: 1 failed after', d['tool_name'])\n")
    hooks = {"PreToolUse": [{"matcher": "write_file", "hooks": [{"command": f'{shell}"{py}" "{pre}"'}]}],
             "PostToolUse": [{"matcher": "write_file|edit_file", "hooks": [{"command": f'{shell}"{py}" "{post}"'}]}]}
    d = Dispatcher(str(ws), None, jail=str(ws), hooks=hooks)
    r = d.execute(ToolCall("write_file", {"path": "secret.txt", "content": "x"}))
    assert r.decision == "hook-blocked" and not (ws / "secret.txt").exists()
    r = d.execute(ToolCall("write_file", {"path": "a.txt", "content": "x"}))
    assert (ws / "a.txt").exists() and "[hook output]\ntests: 1 failed after write_file" in r.content
    r = d.execute(ToolCall("list_dir", {"path": "."}))
    assert "hook output" not in r.content


def test_a_guard_that_cannot_start_blocks_the_call(tmp_path, shell):
    ws = tmp_path / "ws"
    ws.mkdir()
    missing = [{"hooks": [{"command": "no-such-launcher check"}]}]
    d = Dispatcher(str(ws), None, jail=str(ws), hooks={"PreToolUse": missing})
    r = d.execute(ToolCall("write_file", {"path": "a.txt", "content": "x"}))
    assert r.decision == "hook-blocked" and "could not start: no-such-launcher" in r.content
    assert not (ws / "a.txt").exists()
    d = Dispatcher(str(ws), None, jail=str(ws), hooks={"PostToolUse": missing})
    r = d.execute(ToolCall("write_file", {"path": "a.txt", "content": "x"}))
    assert (ws / "a.txt").exists() and not r.is_error and "could not start" in r.content



def test_a_claude_code_hooks_file_works_unchanged(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    py = sys.executable.replace("\\", "/")
    deny = tmp_path / "deny.py"
    deny.write_text("import json,sys\nd=json.load(sys.stdin)\nif 'prod' in d['tool_input'].get('command',''):\n"
                    "    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',"
                    " 'permissionDecision': 'deny', 'permissionDecisionReason': 'no prod commands'}}))\n")
    block = tmp_path / "block.py"
    block.write_text("import json\nprint(json.dumps({'decision': 'block', 'reason': 'read-only today'}))\n")
    allow = tmp_path / "allow.py"
    allow.write_text("import json\nprint(json.dumps({'decision': 'approve'}))\n")
    hooks = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f'"{py}" "{deny}"'}]},
                            {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": f'"{py}" "{block}"'}]},
                            {"matcher": "Read", "hooks": [{"type": "command", "command": f'"{py}" "{allow}"'}]}]}
    d = Dispatcher(str(ws), None, jail=str(ws), hooks=hooks)
    r = d.execute(ToolCall("bash", {"command": "echo deploy prod"}))
    assert r.decision == "hook-blocked" and "no prod commands" in r.content
    r = d.execute(ToolCall("write_file", {"path": "a.txt", "content": "x"}))
    assert r.decision == "hook-blocked" and "read-only today" in r.content and not (ws / "a.txt").exists()
    (ws / "b.txt").write_text("hi")
    assert d.execute(ToolCall("read_file", {"path": "b.txt"})).decision != "hook-blocked"

@pytest.mark.skipif(os.name != "nt", reason="Windows shell lookup")
def test_bash_is_found_beside_git_but_never_in_the_current_folder(tmp_path, monkeypatch):
    for exe in ("Git/cmd/git.exe", "Git/bin/bash.exe", "repo/bash.exe", "WindowsApps/bash.exe"):
        (tmp_path / exe).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / exe).write_bytes(b"")
    monkeypatch.chdir(tmp_path / "repo")
    for var in ("ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.delenv(var)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(tmp_path / "WindowsApps"), str(tmp_path / "Git/cmd")]))
    assert tools._windows_bash() == str(tmp_path / "Git/bin/bash.exe")
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(tmp_path / "WindowsApps")]))
    assert tools._windows_bash() is None
    assert tools.shell_command("ls")[0] == "powershell"


def test_repo_map_ranks_used_code_first(tmp_path):
    from harness.repomap import build
    (tmp_path / "core.py").write_text("class PaymentLedger:\n    pass\n\ndef settle_invoice():\n    pass\n")
    for i in range(3):
        (tmp_path / f"user{i}.py").write_text(f"from core import PaymentLedger\n\ndef helper_{i}():\n    PaymentLedger()\n")
    (tmp_path / "web.ts").write_text("export function renderCart() {}\nexport class CartView {}\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("function hidden() {}")
    out = build(str(tmp_path))
    lines = out.splitlines()
    assert lines[1] == "core.py: PaymentLedger, settle_invoice"
    assert "web.ts: renderCart, CartView" in out and "hidden" not in out


# ── telegram ─────────────────────────────────────────────────────────────────
def test_telegram_bridge_turn_and_approval(tmp_path):
    import threading as th

    from harness.gateway.telegram import TelegramBridge
    sent = []

    def handler(req):
        if req.url.path.endswith("sendMessage"):
            sent.append(json.loads(req.content)["text"])
        return httpx.Response(200, json={"ok": True, "result": []})

    class FakeLive:
        def __init__(self):
            from harness.gateway.core import Live
            self.inner = Live(session=None, dispatcher=None)
        def __getattr__(self, k):
            return getattr(self.inner, k)

    class FakeGw:
        def __init__(self):
            self.live, self.resolved = FakeLive(), []
        def create(self, model, mode):
            return self.live
        def resolve(self, aid, ok):
            self.resolved.append((aid, ok))
            self.live.emit("done", {"text": "posted it", "stop": "done"})
        def send(self, live, text):
            if text.startswith("/"):
                live.emit("info", {"text": "mode: agent"})
                return {"started": False}
            live.emit("ask", {"id": "a1", "tool": "social_post", "arguments": {"x": 1}, "reason": "Ask rule"})
            return {"started": True}

    gw = FakeGw()
    b = TelegramBridge(gw, "T", "42", client=httpx.Client(transport=httpx.MockTransport(handler)))
    b.handle("/mode")
    assert sent[-1] == "mode: agent"
    b.handle("post the video")
    for _ in range(100):
        if b.waiting:
            break
        th.Event().wait(0.02)
    assert "Approve social_post?" in sent[-1]
    b.handle("/yes")
    for _ in range(100):
        if sent[-1] == "posted it":
            break
        th.Event().wait(0.02)
    assert gw.resolved == [("a1", True)] and sent[-1] == "posted it"


# ── sandbox and scoped auto ──────────────────────────────────────────────────
def test_auto_approves_inside_its_folder_only(tmp_path):
    from harness.app import auto_approver
    ws = tmp_path / "ws"
    ws.mkdir()
    ok = auto_approver(str(ws))
    assert ok(ToolCall("write_file", {"path": "drafts/a.md"}), "")
    assert not ok(ToolCall("read_file", {"path": str(tmp_path / "secrets.txt")}), "")
    assert not ok(ToolCall("read_file", {"path": "../outside.txt"}), "")
    assert ok(ToolCall("bash", {"command": "pip install x"}), "") and ok(ToolCall("web_fetch", {"url": "u"}), "")
    assert auto_approver(str(ws), full=True)(ToolCall("read_file", {"path": str(tmp_path / "x")}), "")


def test_sandbox_runs_over_ssh_and_fails_closed(tmp_path, monkeypatch):
    from harness import sandbox
    (tmp_path / "sandbox.json").write_text(json.dumps({"user": "vaultone-agent", "key": "C:/k/sandbox_key"}))
    cfg = sandbox.load(str(tmp_path))
    seen, said = {}, []

    def fake(argv, timeout, cwd=None, stdin=None, last=""):
        seen["cmd"], seen["input"], mark = argv, stdin, re.search(r"__vaultone_[0-9a-f]{12}", stdin).group(0)
        code, text = said.pop(0)
        return code, text.replace("MARK", mark), str(tmp_path / "none")
    monkeypatch.setattr(sandbox.shell, "execute", fake)
    d = Dispatcher(str(tmp_path / "ws"), None, jail=str(tmp_path), sandbox=cfg)
    said += [(0, "vaultone-agent\n\nMARK 0 15 /tmp/x.log\n"), (1, "no such file\n\nMARK 3 13 /tmp/x.log\n")]
    r = d.execute(ToolCall("bash", {"command": "whoami"}))
    assert r.content == "[exit 0]\nvaultone-agent"
    assert "vaultone-agent@127.0.0.1" in seen["cmd"] and "\nwhoami\n" in seen["input"]
    assert seen["input"].startswith("cd '") and "\\" not in seen["input"].splitlines()[0]
    assert d.execute(ToolCall("bash", {"command": "cat x"})).content == "[exit 3]\nno such file"     # not PowerShell's 1
    said += [(255, "Connection refused"), (1, sandbox.NO_WS + "\n")]
    assert d.execute(ToolCall("bash", {"command": "rm -rf x"})).content.startswith("[sandbox unreachable: nothing ran]")
    assert d.execute(ToolCall("bash", {"command": "ls"})).content.startswith("[the sandbox account may not open")


def test_sandbox_names_the_folders_it_cannot_open(tmp_path, monkeypatch):
    from harness import sandbox
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    cfg = {"user": "vaultone-agent", "key": "k", "known_hosts": "kh", "bash": "bash"}
    seen = {}

    class P:
        def __init__(self, rc, out="", err=""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    def fake(cmd, input=None, **kw):
        seen["input"] = input
        return P(1, f"CLOSED {b}\n")
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    assert sandbox.closed(cfg, [str(a), str(b), str(tmp_path / "missing")]) == [str(b)]
    assert seen["input"].count("cd '") == 2                       # missing folders are not asked about
    monkeypatch.setattr(sandbox.subprocess, "run", lambda *x, **k: P(255, err="refused"))
    assert sandbox.closed(cfg, [str(a)]) == [str(a)]               # unreachable: nothing is open


def test_sandbox_quotes_apostrophes_in_folder_names(tmp_path, monkeypatch):
    import shlex

    from harness import sandbox
    folder = tmp_path / "O'Brien Büro"
    folder.mkdir()
    cfg = {"user": "agent", "key": "k", "known_hosts": "kh", "bash": "bash"}
    scripts = []

    def check(cmd, input, **kw):
        scripts.append(input)
        return sandbox.subprocess.CompletedProcess(cmd, 0, "")

    def execute(cmd, timeout, stdin, **kw):
        scripts.append(stdin)
        return 255, "", str(tmp_path / "none")

    monkeypatch.setattr(sandbox.subprocess, "run", check)
    monkeypatch.setattr(sandbox.shell, "execute", execute)
    sandbox.closed(cfg, [str(folder)])
    sandbox.run(cfg, str(folder), "pwd", 5)
    for script in scripts:
        assert shlex.split(script.splitlines()[0])[:2] == ["cd", folder.as_posix()]

# ── browser ─────────────────────────────────────────────────────────────────
def _site(tmp_path):
    import functools
    import http.server
    import threading
    (tmp_path / "index.html").write_text(
        "<html><head><title>Shop</title></head><body><h1>Shop</h1>"
        "<div id=js></div><script>document.getElementById('js').innerText='made by javascript'</script>"
        "<a href='/two.html'>Second page</a>"
        "<form action='/two.html'><input name=q placeholder='search here'><button>Go</button></form>"
        "</body></html>")
    (tmp_path / "two.html").write_text("<html><title>Two</title><body>welcome to page two</body></html>")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/index.html"


@pytest.mark.skipif(not __import__("harness.browser", fromlist=["x"]).available(), reason="playwright missing")
def test_browser_reads_js_clicks_types_and_stays_off_private_addresses(tmp_path):
    from harness.browser import Browser
    srv, url = _site(tmp_path)
    b = Browser(check=lambda u: "127.0.0.1")
    try:
        page = b.browse(url)
        assert "UNTRUSTED" in page and "Title: Shop" in page and "made by javascript" in page
        assert "[1] a Second page -> /two.html" in page and "input[text] search here" in page
        assert "welcome to page two" in b.act("click", ref=1)
        assert "Title: Shop" in b.act("back")
        out = b.act("type", ref=2, text="lamp", submit=True)
        assert "welcome to page two" in out and "q=lamp" in out
        assert b.act("click").startswith("error: click needs ref")
    finally:
        b.close(); srv.shutdown()
    strict = Browser()                                   # the real check: no local addresses
    try:
        assert strict.browse(url).startswith("error:") and "private or local" in strict.browse(url)
    finally:
        strict.close()


@pytest.mark.skipif(not __import__("harness.browser", fromlist=["x"]).available(), reason="playwright missing")
def test_nothing_a_page_does_reaches_a_refused_host():
    """A public page that answers 302 opened a page of the home network (12-27): Playwright does not show redirects to a route."""
    import http.server
    import threading

    from harness import web
    from harness.browser import Browser
    asked = []

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.headers["Host"].split(":")[0] + self.path)
            self.send_response(302 if self.path == "/go" else 200)
            if self.path == "/go":
                self.send_header("Location", home + "/secret")
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if self.path == "/":
                self.wfile.write(f"<p>public</p><img src='/go'><iframe src='/go'></iframe><img src='{home}/pic'>"
                                 f"<script>new WebSocket('{home.replace('http', 'ws')}/ws')</script>".encode())

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url, home = f"http://127.0.0.1:{srv.server_port}", f"http://localhost:{srv.server_port}"

    def check(u):                                        # the site is fine, "localhost" stands for the home network
        if "localhost" in u:
            raise web.WebRefused("private")
        return "127.0.0.1"
    b = Browser(check=check)
    try:
        assert "public" in b.browse(url + "/")
        assert b.browse(url + "/go").startswith("error:")
        assert "127.0.0.1/go" in asked and not [x for x in asked if x.startswith("localhost")]
    finally:
        b.close()
        srv.shutdown()


def test_browser_tools_offered_only_when_enabled(tmp_path):
    from harness.tools import Dispatcher
    names = lambda d: {s["name"] for s in d.specs()}
    assert "browse" not in names(Dispatcher(str(tmp_path), None, jail=str(tmp_path)))
    use = ("browse", "browser_act")
    assert set(use) == names(Dispatcher(str(tmp_path), None, jail=str(tmp_path), browser=True, allowed_tools=use))


def test_media_generation_through_a_fake_comfyui(tmp_path):
    from harness import media, workflows
    comfy = tmp_path / "comfy"
    for d in ("ComfyUI/models/diffusion_models", "ComfyUI/models/text_encoders", "ComfyUI/models/vae"):
        (comfy / d).mkdir(parents=True)
    (comfy / "ComfyUI" / "main.py").write_text("")
    for f in workflows.Z_IMAGE:
        sub = "vae" if f == "ae.safetensors" else "diffusion_models"
        (comfy / "ComfyUI" / "models" / sub / f).write_text("")
    (tmp_path / "media.json").write_text(json.dumps({"comfy_dir": str(comfy)}))
    cfg = media.config(str(tmp_path))
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "media.json").write_text(json.dumps({"comfy_dir": str(tmp_path / "missing")}))
    assert cfg and media.config(str(tmp_path / "other")) is None

    g = workflows.image(cfg, "a red fox", "fast", 1000, 700)
    assert g["latent"]["inputs"]["width"] == 992 and g["pos"]["inputs"]["text"] == "a red fox"
    with pytest.raises(RuntimeError, match="not installed"):
        workflows.video(cfg, "a fox runs")

    sent, freed = [], []
    def handler(req):
        if req.url.path == "/system_stats":
            return httpx.Response(200, json={})
        if req.url.path == "/prompt":
            sent.append(json.loads(req.content)["prompt"])
            return httpx.Response(200, json={"prompt_id": "p1"})
        if req.url.path == "/history/p1":
            return httpx.Response(200, json={"p1": {"status": {"completed": True}, "outputs": {
                "save": {"images": [{"filename": "x_00001_.png", "subfolder": "", "type": "output"}]}}}})
        if req.url.path == "/view":
            return httpx.Response(200, content=b"PNGDATA")
        if req.url.path == "/free":
            freed.append(1)
            return httpx.Response(200)
        return httpx.Response(404)
    c = media.Comfy(cfg, http=httpx.Client(transport=httpx.MockTransport(handler)))
    out = media.generate(cfg, str(tmp_path / "ws"), g, "A red fox!", comfy=c, unload=lambda: None)
    assert len(out) == 1 and out[0].startswith("media/") and out[0].endswith("-a-red-fox.png")
    assert (tmp_path / "ws" / out[0]).read_bytes() == b"PNGDATA" and sent == [g] and freed

    names = lambda d: {s["name"] for s in d.specs()}
    use = ("generate_image", "generate_video")
    assert not names(Dispatcher(str(tmp_path), None, jail=str(tmp_path), allowed_tools=use))
    assert set(use) == names(Dispatcher(str(tmp_path), None, jail=str(tmp_path), media=cfg, allowed_tools=use))


def test_video_frames_and_size_fit_wan():
    from harness import workflows
    assert workflows._size(1280, 720, step=32) == (1280, 704)
    assert all((s * 24 // 4 * 4 + 1) % 4 == 1 for s in range(1, 11))


def test_web_connects_to_the_checked_address_not_a_new_lookup(monkeypatch):
    seen = []

    def handler(req):
        seen.append((str(req.url), req.headers["host"], req.extensions.get("sni_hostname")))
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})
    monkeypatch.setattr(web, "address", lambda u: "93.184.215.14")
    web.fetch("https://shop.example.com:8443/p?x=1", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == [("https://93.184.215.14:8443/p?x=1", "shop.example.com:8443", "shop.example.com")]


def test_non_global_addresses_are_refused():
    for url in ("http://198.18.0.1/", "http://192.0.0.8/", "http://[::1]/", "http://0.0.0.0/"):
        with pytest.raises(web.WebRefused):
            web.address(url)


def test_comfyui_is_found_without_media_json(tmp_path, monkeypatch):
    from harness import media
    comfy = tmp_path / "somewhere" / "ComfyUI_windows_portable"
    (comfy / "ComfyUI").mkdir(parents=True)
    (comfy / "ComfyUI" / "main.py").write_text("")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(media, "DEFAULT_DIR", str(tmp_path / "missing"))
    monkeypatch.setenv("VAULTONE_COMFY_DIR", str(tmp_path / "missing-too"))
    monkeypatch.setattr(media, "comfy_dirs", lambda: [str(tmp_path / "missing-too"), str(comfy)])
    assert media.config(str(home))["comfy_dir"] == str(comfy)
    (home / "media.json").write_text(json.dumps({"comfy_dir": str(tmp_path / "missing")}))
    assert media.config(str(home)) is None                    # a named folder is never second-guessed
    monkeypatch.setattr(media, "comfy_dirs", list)
    (home / "media.json").unlink()
    assert media.config(str(home)) is None


def test_comfy_dirs_start_with_the_environment(monkeypatch):
    from harness import media
    monkeypatch.setenv("VAULTONE_COMFY_DIR", "X:/comfy")
    dirs = media.comfy_dirs()
    assert dirs[0] == "X:/comfy" and dirs[1] == media.DEFAULT_DIR and len(dirs) == len(set(dirs))


def test_a_connector_runs_only_for_the_agent_that_uses_it(tmp_path):
    from delegation import Gate
    (tmp_path / "srv.py").write_text(FAKE_SERVER)
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": {
        "calc": {"command": sys.executable, "args": [str(tmp_path / "srv.py")]}}}))
    rules = tmp_path / "DELEGATION.md"
    rules.write_text("## Do\n- find_tools: *\n")
    hub = Hub(str(tmp_path / "mcp.json"))

    def names(**kw):
        d = Dispatcher(str(tmp_path / "ws"), Gate(rules_path=str(rules), workspace=str(tmp_path / "ws")), mcp=hub, **kw)
        return d, [s["name"] for s in d.specs() if s["name"].startswith(("mcp__", "find"))]
    try:
        d, offered = names()
        assert offered == ["find_tools"]
        assert names(allowed_tools=("read_file",))[1] == [] and not hub._started
        assert "mcp__calc__add" in d.execute(ToolCall("find_tools", {"from": "calc", "need": "add numbers"})).content
        assert "mcp__calc__add" in [s["name"] for s in d.specs()]
        assert d.execute(ToolCall("mcp__calc__add", {"a": 2, "b": 3})).decision == "ask-denied"   # loaded, not allowed
        assert names()[1] == ["find_tools"]                                                       # not for the next chat
        assert names(allowed_tools=("mcp__calc__add",))[1] == ["mcp__calc__add"]
    finally:
        hub.stop()


def test_an_edit_matches_across_lines_in_a_windows_file(tmp_path):
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    (tmp_path / "a.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
    r = d.execute(ToolCall("edit_file", {"path": "a.txt", "old_string": "one\ntwo", "new_string": "1\n2"}))
    assert not r.is_error and (tmp_path / "a.txt").read_bytes() == b"1\r\n2\r\nthree\r\n"


def test_a_search_with_too_many_quotes_is_asked_again_in_plain_words(monkeypatch):
    import httpx
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    asked = []

    def answer(r):
        import urllib.parse
        asked.append(urllib.parse.parse_qs(r.content.decode())["q"][0])
        return httpx.Response(200, text="No  results." if '"' in asked[-1] or "nowhere" in asked[-1] else '<a class="result__a" href="https://ex.com/a">Ex</a>')
    with httpx.Client(transport=httpx.MockTransport(answer)) as c:
        found = web.search('"dog bowl" OR "slow feeder" price', client=c)
        assert asked == ['"dog bowl" OR "slow feeder" price', "dog bowl slow feeder price"] and "https://ex.com/a" in found and found.startswith("(nothing has those exact words")
        assert web.search("nowhere", client=c).startswith("(no results") and len(asked) == 3
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(202, text="Unfortunately, bots"))) as c, pytest.raises(RuntimeError, match="did not answer"):
        web.search("anything", client=c)


def test_a_page_without_the_end_of_its_head_is_read():
    from harness.web import html_to_text
    assert html_to_text("<!doctype html><html><head><title>Shop</title><style>x{}</style><body><p>Open at nine") == ("Shop", "Open at nine")


def test_the_live_view_cannot_end_the_run_it_shows(tmp_path):
    from harness.live import Recorder, path
    rec = Recorder(str(tmp_path), "@a")
    os.remove(path(str(tmp_path), "@a"))
    os.mkdir(path(str(tmp_path), "@a"))                  # nothing can be written there now
    rec("tool", {"call": {"name": "bash"}, "content": "x"})


@pytest.mark.skipif(not __import__("harness.browser", fromlist=["x"]).available(), reason="playwright missing")
def test_a_browser_that_died_or_did_not_start_is_opened_again(tmp_path, monkeypatch):
    import playwright.sync_api as play

    from harness.browser import Browser
    srv, url = _site(tmp_path)
    b, launch = Browser(check=lambda u: "127.0.0.1"), play.BrowserType.launch
    try:
        def missing(self, **_):
            raise play.Error("Executable doesn't exist")
        monkeypatch.setattr(play.BrowserType, "launch", missing)
        assert "doesn't exist" in b.browse(url) and "doesn't exist" in b.browse(url)
        monkeypatch.setattr(play.BrowserType, "launch", launch)
        assert "Title: Shop" in b.browse(url)
        b._pool.submit(lambda: b._browser.close()).result()
        assert "closed" in b.browse(url) and "Title: Shop" in b.browse(url)
    finally:
        b.close()
        srv.shutdown()


@pytest.mark.skipif(not __import__("harness.browser", fromlist=["x"]).available(), reason="playwright missing")
def test_a_dead_link_does_not_stop_the_next_page(tmp_path):
    from harness.browser import Browser
    srv, url = _site(tmp_path)
    b = Browser(check=lambda u: "127.0.0.1")
    try:
        for _ in range(3):
            assert b.browse("http://127.0.0.1:1/").startswith("error: browser")
            assert "Title: Shop" in b.browse(url)
    finally:
        b.close()
        srv.shutdown()


def test_a_timed_out_browser_click_does_not_run_later(monkeypatch):
    import threading

    from harness import browser
    b, release, clicked = browser.Browser(), threading.Event(), []
    monkeypatch.setattr(browser, "ACTION_TIMEOUT", .02)
    monkeypatch.setattr(b, "_act", lambda *args: clicked.append(args))
    b._pool.submit(release.wait, 5)
    try:
        assert "TimeoutError" in b.act("click", ref=1)
    finally:
        release.set()
        b.close()
        b._timer.cancel()
        b._pool.shutdown()
    assert not clicked
