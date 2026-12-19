"""Web, recall, checkpoints, MCP, notify, todo, delegate, heartbeat."""
import json
import os
import shutil
import sys
import textwrap
import time

import httpx
import pytest

from harness import notify, recall, web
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
        web.check_url(url)


def test_web_redirect_to_private_is_refused():
    def handler(req):
        return httpx.Response(302, headers={"location": "http://127.0.0.1:8765/api/state"})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    orig = web._checked_ip
    web._checked_ip = lambda u: None if "public.test" in u else orig(u)
    try:
        with pytest.raises(web.WebRefused):
            web.fetch("http://public.test/", client=c)
    finally:
        web._checked_ip = orig


def test_web_fetch_text_and_untrusted_marker(monkeypatch):
    page = "<html><head><title>Hi</title><script>evil()</script></head><body><p>Hello</p><p>World</p></body></html>"
    c = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text=page, headers={"content-type": "text/html"})))
    monkeypatch.setattr(web, "_checked_ip", lambda u: None)
    out = web.fetch("http://public.test/", client=c)
    assert out.startswith("[UNTRUSTED WEB CONTENT") and "Hi" in out and "Hello" in out and "evil" not in out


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
        d = Dispatcher(str(tmp_path / "ws"), Gate(rules_path=str(rules), workspace=str(tmp_path / "ws")), mcp=hub)
        assert "mcp__calc__add" in [s["name"] for s in d.specs()]
        assert "broken" in " ".join(hub.warnings)
        r = d.execute(ToolCall("mcp__calc__add", {"a": 2, "b": 3}))
        assert (r.content, r.decision) == ("5", "do")
        assert d.execute(ToolCall("mcp__calc__add", {"a": 2})).is_error      # schema checked
    finally:
        hub.stop()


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
    from harness.init import TEMPLATES_DIR
    from harness.app import Project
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
            for i in range(tools):
                f.write(json.dumps({"type": "message", "message": {"role": "tool", "name": "grep", "content": "x"}}) + "\n")
    sess("a", "stack-agent", 3)
    sess("b", "stack-agent", 1)          # too little work
    sess("c", "@learn", 5)               # its own review sessions are never reviewed
    state = {}
    todo = learn.pending(home, state)
    assert [t[0] for t in todo] == ["a"] and "[tool grep]" in todo[0][2]
    state["a"] = todo[0][1]
    assert learn.pending(home, state) == []


# ── hooks ────────────────────────────────────────────────────────────────────
def test_hooks_block_and_feed_back(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    py = sys.executable.replace("\\", "/")
    pre = tmp_path / "pre.py"
    pre.write_text("import json,sys\nd=json.load(sys.stdin)\n"
                   "sys.exit(2 if 'secret' in d['tool_input'].get('path','') else 0) or None\n")
    post = tmp_path / "post.py"
    post.write_text("import json,sys\nd=json.load(sys.stdin)\nprint('tests: 1 failed after', d['tool_name'])\n")
    hooks = {"PreToolUse": [{"matcher": "write_file", "hooks": [{"command": f'"{py}" "{pre}"'}]}],
             "PostToolUse": [{"matcher": "write_file|edit_file", "hooks": [{"command": f'"{py}" "{post}"'}]}]}
    d = Dispatcher(str(ws), None, jail=str(ws), hooks=hooks)
    r = d.execute(ToolCall("write_file", {"path": "secret.txt", "content": "x"}))
    assert r.decision == "hook-blocked" and not (ws / "secret.txt").exists()
    r = d.execute(ToolCall("write_file", {"path": "a.txt", "content": "x"}))
    assert (ws / "a.txt").exists() and "[hook output]\ntests: 1 failed after write_file" in r.content
    r = d.execute(ToolCall("list_dir", {"path": "."}))
    assert "hook output" not in r.content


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
    seen = {}

    class P:
        def __init__(self, rc, out="", err=""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    def fake(cmd, input=None, **kw):
        seen["cmd"], seen["input"] = cmd, input
        return P(0, "vaultone-agent\n")
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    d = Dispatcher(str(tmp_path / "ws"), None, jail=str(tmp_path), sandbox=cfg)
    r = d.execute(ToolCall("bash", {"command": "whoami"}))
    assert r.content == "[exit 0]\nvaultone-agent"
    assert "vaultone-agent@127.0.0.1" in seen["cmd"] and seen["input"].endswith("whoami\n")
    assert seen["input"].startswith("cd '") and "\\" not in seen["input"].splitlines()[0]
    monkeypatch.setattr(sandbox.subprocess, "run", lambda *a, **k: P(255, err="Connection refused"))
    assert d.execute(ToolCall("bash", {"command": "rm -rf x"})).content.startswith("[sandbox unreachable: nothing ran]")
    # PowerShell reports the failed cd as exit 1; the marker still says why
    monkeypatch.setattr(sandbox.subprocess, "run", lambda *a, **k: P(1, sandbox.NO_WS + "\n", "cd: Permission denied"))
    assert d.execute(ToolCall("bash", {"command": "ls"})).content.startswith("[sandbox cannot open the workspace")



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

# ── browser ─────────────────────────────────────────────────────────────────
def _site(tmp_path):
    import functools, http.server, threading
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
    b = Browser(check=lambda u: u)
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
def test_browser_blocks_websockets_to_refused_hosts(tmp_path):
    from harness import web
    from harness.browser import Browser
    (tmp_path / "ws.html").write_text(
        "<html><body><p id=s>waiting</p><script>const w = new WebSocket('ws://localhost:9/x');"
        "w.onclose = e => document.getElementById('s').textContent = 'closed ' + e.code;</script></body></html>")
    srv, url = _site(tmp_path)

    def check(u):                                  # the page's own host is fine, "localhost" is refused
        if "localhost" in u:
            raise web.WebRefused("private")
        return u
    b = Browser(check=check)
    try:
        b.browse(url.replace("index.html", "ws.html"))
        import time
        for _ in range(20):
            if "closed" in (page := b.browse()):
                break
            time.sleep(0.25)
        assert "closed 1008" in page                  # our block; an unrouted socket would close with 1006
    finally:
        b.close(); srv.shutdown()


def test_browser_tools_offered_only_when_enabled(tmp_path):
    from harness.tools import Dispatcher
    names = lambda d: {s["name"] for s in d.specs()}
    assert "browse" not in names(Dispatcher(str(tmp_path), None, jail=str(tmp_path)))
    assert {"browse", "browser_act"} <= names(Dispatcher(str(tmp_path), None, jail=str(tmp_path), browser=True))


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
    assert "generate_image" not in names(Dispatcher(str(tmp_path), None, jail=str(tmp_path)))
    assert {"generate_image", "generate_video"} <= names(Dispatcher(str(tmp_path), None, jail=str(tmp_path), media=cfg))


def test_video_frames_and_size_fit_wan():
    from harness import workflows
    assert workflows._size(1280, 720, step=32) == (1280, 704)
    assert all((s * 24 // 4 * 4 + 1) % 4 == 1 for s in range(1, 11))


def test_web_connects_to_the_checked_address_not_a_new_lookup(monkeypatch):
    seen = []

    def handler(req):
        seen.append((str(req.url), req.headers["host"], req.extensions.get("sni_hostname")))
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})
    monkeypatch.setattr(web, "_checked_ip", lambda u: "93.184.215.14")
    web.fetch("https://shop.example.com:8443/p?x=1", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == [("https://93.184.215.14:8443/p?x=1", "shop.example.com:8443", "shop.example.com")]


def test_non_global_addresses_are_refused():
    for url in ("http://198.18.0.1/", "http://192.0.0.8/", "http://[::1]/", "http://0.0.0.0/"):
        with pytest.raises(web.WebRefused):
            web.check_url(url)
