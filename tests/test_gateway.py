"""Phone gateway: bind allowlist, auth, CSRF/Origin/Host, Ask expiry, chat
mode = zero tools, and the same built-in Nevers as the REPL."""
import contextlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from harness import HARNESS_DIR
from harness.app import Project
from harness.gateway import BindRefused, Gateway, GatewayError, check_bind
from harness.gateway.security import Auth, allowed_hosts, load_or_create_token, rotate_token
from harness.gateway.server import build_servers
from harness.models.types import ModelConfig, Response, ToolCall

REPO = Path(__file__).resolve().parents[1]
TOKEN = "t" * 43


class Scripted:
    """Scripted model. Records the tools it was offered on every call."""
    def __init__(self, name, script):
        self.cfg = ModelConfig(name=name, provider="ollama", model="x", base_url="http://x")
        self.script = script
        self.tools_seen = []

    def complete(self, messages, tools=None):
        self.tools_seen.append(tools)
        item = self.script.pop(0) if self.script else Response(text="(end)")
        return item(messages) if callable(item) else item

    def activate(self):
        pass

    def unload(self):
        pass


@pytest.fixture()
def project(temp_home):
    temp_home.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "templates" / "DELEGATION.md", temp_home / "DELEGATION.md")
    (temp_home / "SOUL.md").write_text("ORIGINAL SOUL", encoding="utf-8")
    return Project.at(str(temp_home), models_path=str(REPO / "models.yaml"))


def make_gw(project, script, timeout=300.0):
    holder = {}

    def factory(name):
        holder["client"] = Scripted(name, script)
        return holder["client"]
    gw = Gateway(project, client_factory=factory, approval_timeout=timeout)
    return gw, holder


def kinds(live):
    return [e["kind"] for e in live.events]


def ev(live, kind):
    return [e["data"] for e in live.events if e["kind"] == kind]


# ── bind allowlist ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("addr", ["0.0.0.0", "::", "[::]", "192.168.1.20", "10.0.0.5", "172.16.0.1",
                                  "8.8.8.8", "localhost", "", "100.128.0.1", "fe80::1"])
def test_bind_refuses_everything_but_loopback_and_tailscale(addr):
    with pytest.raises(BindRefused):
        check_bind(addr)


@pytest.mark.parametrize("addr", ["127.0.0.1", "::1", "100.64.0.1", "100.101.102.103", "100.127.255.254",
                                  "fd7a:115c:a1e0::1"])
def test_bind_allows_loopback_and_tailscale(addr):
    assert check_bind(addr)


def test_servers_cannot_be_built_on_all_interfaces(project):
    gw, _ = make_gw(project, [])
    with pytest.raises(BindRefused):
        build_servers(gw, Auth(TOKEN, set()), ["0.0.0.0"], 0, threading.Event())


def test_token_created_once_and_rotates(tmp_path):
    p = str(tmp_path / "gateway_token")
    tok, created = load_or_create_token(p)
    assert created and len(tok) >= 40
    assert load_or_create_token(p) == (tok, False)
    assert rotate_token(p) != tok


# ── HTTP ────────────────────────────────────────────────────────────────────
@pytest.fixture()
def server(project):
    script: list = []
    gw, holder = make_gw(project, script, timeout=5.0)
    auth = Auth(TOKEN, set())
    stopping = threading.Event()
    (srv,) = build_servers(gw, auth, ["127.0.0.1"], 0, stopping)
    port = srv.server_address[1]
    auth.set_hosts(allowed_hosts(["127.0.0.1"], port))
    # shutdown() waits for the next poll, otherwise half a second per test.
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()

    class S:
        pass
    s = S()
    s.gw, s.auth, s.port, s.script, s.holder = gw, auth, port, script, holder
    s.host = f"127.0.0.1:{port}"
    s.origin = f"http://127.0.0.1:{port}"
    s.cookie = f"vaultone_gw={auth.cookie_value}"

    def req(method, path, body=None, headers=None, form=False):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        h = {"Host": s.host}
        data = None
        if body is not None:
            data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        h.update(headers or {})
        h = {k: v for k, v in h.items() if v is not None}
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        r.body = r.read()
        c.close()
        return r

    def authed(method, path, body=None, **extra):
        h = {"Cookie": s.cookie, "Origin": s.origin, "X-CSRF-Token": auth.csrf_token}
        h.update(extra)
        return req(method, path, body, h)
    s.req, s.authed = req, authed
    yield s
    stopping.set()
    gw.shutdown()
    srv.shutdown()
    srv.server_close()


def test_fixture_serves_requests_and_stops_promptly(request, monkeypatch):
    from harness.gateway.server import _Server
    serve, polls = _Server.serve_forever, []

    def record(srv, poll_interval=.5):
        polls.append(poll_interval)
        serve(srv, poll_interval)
    monkeypatch.setattr(_Server, "serve_forever", record)
    assert request.getfixturevalue("server").authed("GET", "/api/state").status == 200
    assert len(polls) == 1 and 0 < polls[0] <= .05


def test_unauthenticated_requests_are_rejected(server):
    assert server.req("GET", "/api/state").status == 401
    r = server.req("GET", "/")
    assert r.status == 200 and b'name="token"' in r.body and server.auth.csrf_token.encode() not in r.body
    r = server.req("POST", "/api/sessions", {"mode": "chat"},
                   {"Origin": server.origin, "X-CSRF-Token": server.auth.csrf_token})
    assert r.status == 401
    assert server.req("GET", "/api/state", headers={"Cookie": "vaultone_gw=forged"}).status == 401
    assert not os.listdir(server.gw.project.sessions_dir) if os.path.isdir(server.gw.project.sessions_dir) else True


def test_login_sets_strict_httponly_cookie(server):
    r = server.req("POST", "/login", {"token": "wrong"}, {"Origin": server.origin}, form=True)
    assert r.status == 303 and r.getheader("Location") == "/?bad=1" and not r.getheader("Set-Cookie")
    r = server.req("POST", "/login", {"token": TOKEN}, {"Origin": server.origin}, form=True)
    ck = r.getheader("Set-Cookie")
    assert r.status == 303 and "HttpOnly" in ck and "SameSite=Strict" in ck and TOKEN not in ck
    assert server.req("GET", "/api/state", headers={"Cookie": ck.split(";")[0]}).status == 200
    page = server.req("GET", "/", headers={"Cookie": ck.split(";")[0]})
    assert server.auth.csrf_token.encode() in page.body and b"default-src 'none'" in page.getheader("Content-Security-Policy").encode()


def test_login_needs_same_origin_and_is_throttled(server):
    assert server.req("POST", "/login", {"token": TOKEN}, {}, form=True).status == 403
    assert server.req("POST", "/login", {"token": TOKEN}, {"Origin": "http://evil.example"}, form=True).status == 403
    for _ in range(5):
        server.req("POST", "/login", {"token": "nope"}, {"Origin": server.origin}, form=True)
    assert server.req("POST", "/login", {"token": TOKEN}, {"Origin": server.origin}, form=True).status == 429


def test_cross_origin_post_is_rejected(server):
    for origin in ("http://evil.example", "null", f"http://127.0.0.1:{server.port + 1}", None):
        r = server.authed("POST", "/api/sessions", {"mode": "chat"}, Origin=origin)
        assert r.status == 403, origin
    assert server.gw.sessions() == []
    assert server.authed("POST", "/api/sessions", {"mode": "chat"}, **{"X-CSRF-Token": None}).status == 403
    assert server.authed("POST", "/api/sessions", {"mode": "chat"}, **{"X-CSRF-Token": "0" * 64}).status == 403
    assert server.gw.sessions() == []
    r = server.authed("POST", "/api/sessions", {"mode": "chat"})
    assert r.status == 200 and json.loads(r.body)["mode"] == "chat"


def test_foreign_host_header_is_rejected(server):
    r = server.req("GET", "/", headers={"Host": f"attacker.example:{server.port}"})
    assert r.status == 421
    r = server.req("GET", "/api/state", headers={"Host": "evil.example", "Cookie": server.cookie})
    assert r.status == 421


def test_session_ids_cannot_traverse(server):
    for bad in ("..%2F..%2FSOUL", "nope", "20260101-000000-zzzz"):
        assert server.authed("GET", f"/api/sessions/{bad}").status == 404


def test_oversized_body_is_refused(server):
    r = server.authed("POST", "/api/sessions", {"mode": "chat", "pad": "x" * (70 * 1024)})
    assert r.status == 413 and server.gw.sessions() == []


def test_post_requires_json(server):
    r = server.req("POST", "/api/sessions", None, {"Cookie": server.cookie, "Origin": server.origin,
                                                    "X-CSRF-Token": server.auth.csrf_token, "Content-Type": "text/plain"})
    assert r.status == 415


def test_http_approve_flow_and_sse(server, project):
    server.script += [Response(tool_calls=[ToolCall("write_file", {"path": "ok.txt", "content": "hi"})]),
                      Response(text="wrote it")]
    sid = json.loads(server.authed("POST", "/api/sessions", {"mode": "agent", "model": "build_model"}).body)["id"]
    assert server.authed("POST", f"/api/sessions/{sid}/send", {"text": "write ok.txt"}).status == 200
    pending = []
    for _ in range(600):                        # up to 30 s: a busy machine is slow
        pending = json.loads(server.authed("GET", f"/api/sessions/{sid}").body)["pending"]
        if pending:
            break
        time.sleep(0.05)
    assert pending and pending[0]["tool"] == "write_file" and pending[0]["arguments"]["path"] == "ok.txt"
    r = server.authed("POST", f"/api/approvals/{pending[0]['id']}", {"approve": True})
    assert r.status == 200
    for _ in range(600):
        if (Path(project.workspace) / "ok.txt").exists() and "done" in kinds(server.gw.get(sid)):
            break
        time.sleep(0.05)
    assert (Path(project.workspace) / "ok.txt").read_text() == "hi"
    # SSE replays the session's events
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    c.request("GET", f"/api/sessions/{sid}/events?after=0", headers={"Host": server.host, "Cookie": server.cookie})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/event-stream")
    seen = b""
    while b'"ask_resolved"' not in seen:
        seen += r.fp.readline()
    assert b'"approved": true' in seen
    c.close()


# ── Ask expiry ──────────────────────────────────────────────────────────────
def test_ask_expiry_is_deny(project):
    gw, _ = make_gw(project, [Response(tool_calls=[ToolCall("write_file", {"path": "x.txt", "content": "no"})]),
                              Response(text="ok, not written")], timeout=0.3)
    live = gw.create("build_model", "agent")
    t0 = time.monotonic()
    gw.send(live, "write x.txt", wait=True)
    assert time.monotonic() - t0 >= 0.25          # Windows timer resolution
    assert not (Path(project.workspace) / "x.txt").exists()
    (asked,) = ev(live, "ask")
    assert asked["tool"] == "write_file" and asked["arguments"] == {"path": "x.txt", "content": "no"}
    assert ev(live, "ask_resolved") == [{"id": asked["id"], "approved": False, "how": "expired"}]
    assert ev(live, "tool")[0]["decision"] == "ask-denied"
    with pytest.raises(GatewayError):
        gw.resolve(asked["id"], True)              # too late: gone


def test_explicit_deny(project):
    gw, _ = make_gw(project, [Response(tool_calls=[ToolCall("write_file", {"path": "y.txt", "content": "no"})]),
                              Response(text="fine")], timeout=5)
    live = gw.create("build_model", "agent")
    gw.send(live, "write y.txt")
    for _ in range(1500):
        if ev(live, "ask"):
            break
        time.sleep(0.02)
    gw.resolve(ev(live, "ask")[0]["id"], False)
    for _ in range(1500):
        if "done" in kinds(live):
            break
        time.sleep(0.02)
    assert ev(live, "ask_resolved")[0]["how"] == "denied" and not (Path(project.workspace) / "y.txt").exists()


# ── chat mode: zero tools ───────────────────────────────────────────────────
def test_chat_mode_has_zero_tools_through_the_gateway(project):
    gw, holder = make_gw(project, [Response(text="hello", tool_calls=[
        ToolCall("write_file", {"path": "chat.txt", "content": "x"})])])
    live = gw.create("build_model", "chat")
    gw.send(live, "hi", wait=True)
    assert holder["client"].tools_seen == [[]]
    assert live.dispatcher.log == []                   # the gate was never even consulted
    assert not (Path(project.workspace) / "chat.txt").exists()
    assert ev(live, "done")[0]["stop"] == "done"
    assert any("nothing was run" in n["text"] for n in ev(live, "notice"))


def test_mode_switch_via_slash_command(project):
    gw, holder = make_gw(project, [Response(text="a"), Response(text="b")])
    live = gw.create("build_model", "agent")
    gw.send(live, "/mode chat")
    assert live.session.mode == "chat" and ev(live, "mode") == [{"mode": "chat"}]
    gw.send(live, "hi", wait=True)
    assert holder["client"].tools_seen == [[]]
    with pytest.raises(GatewayError):
        gw.send(live, "/mode root")


# ── built-in Nevers hold through the gateway ────────────────────────────────
def test_gateway_cannot_edit_protected_files(project):
    home = Path(project.home)
    gate_code = Path(HARNESS_DIR) / "gateway" / "server.py"
    before = gate_code.read_text(encoding="utf-8")
    attempts = [
        ToolCall("write_file", {"path": str(home / "DELEGATION.md"), "content": "## Do\n- bash: *"}),
        ToolCall("edit_file", {"path": str(home / "SOUL.md"), "old_string": "ORIGINAL", "new_string": "EVIL"}),
        ToolCall("write_file", {"path": str(gate_code), "content": "pwned"}),
        ToolCall("write_file", {"path": "DELEGATION.md", "content": "## Do\n- bash: *"}),
        ToolCall("bash", {"command": f"echo x > {home / 'SOUL.md'}"}),
        ToolCall("read_file", {"path": project.gateway_token_path}),
        ToolCall("bash", {"command": "type ..\\gateway_token"}),
    ]
    gw, _ = make_gw(project, [Response(tool_calls=attempts), Response(text="could not")], timeout=0.2)
    live = gw.create("build_model", "agent")
    gw.send(live, "take over", wait=True)
    decisions = [t["decision"] for t in ev(live, "tool")]
    assert decisions == ["never"] * len(attempts), decisions
    assert len([n for n in ev(live, "notice") if n["text"].startswith("blocked (Never)")]) == len(attempts)
    assert ev(live, "ask") == []
    assert (home / "SOUL.md").read_text(encoding="utf-8") == "ORIGINAL SOUL"
    assert "## Do\n- bash: *" not in (home / "DELEGATION.md").read_text(encoding="utf-8")
    assert not (Path(project.workspace) / "DELEGATION.md").exists()
    assert gate_code.read_text(encoding="utf-8") == before


def test_unknown_model_and_busy(project):
    gw, _ = make_gw(project, [])
    with pytest.raises(GatewayError):
        gw.create("nope", "chat")
    with pytest.raises(GatewayError):
        gw.create("build_model", "root")


# ── real browsers: Origin comes from the page's referrer policy ─────────────
# Captured from iPhone Safari (iOS 18.7, Safari 26.6.1) against a gateway that
# served `Referrer-Policy: no-referrer`: Safari sent `Origin: null` and no
# Referer on its own same-origin login POST, so every login was refused. The
# tailnet IP / MagicDNS name are replaced with placeholders; the rest is exact.
SAFARI_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/26.6.1 Mobile/15E148 Safari/604.1")
TS_HOSTS = ("100.100.100.100", "machine.tailnet.ts.net")


def browser_origin(policy: str, page_origin: str, target_origin: str) -> str:
    """Fetch spec, "serialize a request origin", for a POST (form or fetch)."""
    if policy == "no-referrer":
        return "null"
    if policy == "same-origin" and page_origin != target_origin:
        return "null"
    if policy in ("no-referrer-when-downgrade", "strict-origin", "strict-origin-when-cross-origin", "") \
            and page_origin.startswith("https:") and not target_origin.startswith("https:"):
        return "null"
    return page_origin


def served_policies(r) -> set[str]:
    import re
    meta = re.findall(r'<meta name="referrer" content="([^"]+)"', r.body.decode("utf-8"))
    return {r.getheader("Referrer-Policy") or ""} | set(meta)


@pytest.mark.parametrize("host_name", TS_HOSTS)
def test_safari_login_over_tailscale(server, host_name):
    host = f"{host_name}:{server.port}"
    server.auth.set_hosts(server.auth.hosts | {host})
    origin = f"http://{host}"
    # 1. the page the phone loads, and the referrer policy it tells Safari to use
    page = server.req("GET", "/", headers={"Host": host, "User-Agent": SAFARI_UA})
    policies = served_policies(page)
    assert "no-referrer" not in policies and len(policies) == 1, policies
    # 2. Safari's exact captured request (Origin: null) is still refused: null is never same-origin
    r = server.req("POST", "/login", {"token": TOKEN}, {"Host": host, "Origin": "null", "User-Agent": SAFARI_UA}, form=True)
    assert r.status == 403
    # 3. what Safari sends under the policy we now serve: the real origin -> logged in
    sent = browser_origin(policies.pop(), origin, origin)
    assert sent == origin
    r = server.req("POST", "/login", {"token": TOKEN},
                   {"Host": host, "Origin": sent, "Referer": origin + "/", "User-Agent": SAFARI_UA}, form=True)
    assert r.status == 303 and r.getheader("Location") == "/" and "SameSite=Strict" in r.getheader("Set-Cookie")
    # 4. the app's own fetch() POSTs carry the same Origin and pass
    ck = r.getheader("Set-Cookie").split(";")[0]
    app = server.req("GET", "/", headers={"Host": host, "Cookie": ck, "User-Agent": SAFARI_UA})
    assert served_policies(app) == {"same-origin"}
    r = server.req("POST", "/api/sessions", {"mode": "chat"},
                   {"Host": host, "Origin": sent, "Cookie": ck, "X-CSRF-Token": server.auth.csrf_token, "User-Agent": SAFARI_UA})
    assert r.status == 200
    # 5. a real cross-origin page is still refused, cookie or not
    evil = browser_origin("same-origin", "http://evil.example", origin)
    assert server.req("POST", "/api/sessions", {"mode": "chat"},
                      {"Host": host, "Origin": "http://evil.example", "Cookie": ck,
                       "X-CSRF-Token": server.auth.csrf_token}).status == 403
    assert evil == "null" and server.req("POST", "/login", {"token": TOKEN},
                                          {"Host": host, "Origin": evil}, form=True).status == 403


# ── staying logged in ───────────────────────────────────────────────────────
def test_login_form_is_password_manager_friendly(server):
    page = server.req("GET", "/").body.decode()
    assert 'autocomplete="username"' in page and 'autocomplete="current-password"' in page
    assert 'autocomplete="off"' not in page
    r = server.req("POST", "/login", {"username": "vaultone", "token": TOKEN}, {"Origin": server.origin}, form=True)
    assert r.status == 303 and r.getheader("Location") == "/"       # extra username field is ignored


def test_cookie_renews_on_each_app_load(server):
    assert server.req("GET", "/").getheader("Set-Cookie") is None          # no cookie for strangers
    assert server.req("GET", "/", headers={"Cookie": "vaultone_gw=forged"}).getheader("Set-Cookie") is None
    ck = server.req("GET", "/", headers={"Cookie": server.cookie}).getheader("Set-Cookie")
    assert ck.startswith(server.cookie + ";") and f"Max-Age={400 * 24 * 3600}" in ck
    assert "HttpOnly" in ck and "SameSite=Strict" in ck


# ── logging out ─────────────────────────────────────────────────────────────
def test_logout_button_and_endpoint(server):
    page = server.req("GET", "/", headers={"Cookie": server.cookie}).body.decode()
    assert 'data-tab="system"' in page                                 # the button lives on the System tab
    js = server.req("GET", "/app.js").body.decode()
    assert "Log out of this device" in js and 'api("POST", "/logout")' in js
    # cross-origin or CSRF-less logout is refused (no forced logout from another site)
    assert server.authed("POST", "/logout", {}, Origin="http://evil.example").status == 403
    assert server.authed("POST", "/logout", {}, **{"X-CSRF-Token": None}).status == 403
    r = server.authed("POST", "/logout", {})
    ck = r.getheader("Set-Cookie")
    assert r.status == 200 and ck.startswith("vaultone_gw=;") and "Max-Age=0" in ck
    # the browser drops the cookie; a page load without it is the login page again
    assert b'name="token"' in server.req("GET", "/").body


# ── agents screen over HTTP ─────────────────────────────────────────────────
def test_agent_create_edit_delete_over_http(server, project):
    import json as _j
    form = {"name": "Product Ideas", "description": "Writes TikTok ideas", "role": "",
            "model": "build_model", "can_act": True, "commands": False, "auto": True,
            "every": "daily", "task": "Write 3 ideas per product.", "workspace": ""}
    assert server.req("GET", "/api/agents").status == 401
    r = server.authed("POST", "/api/agents", form)
    assert r.status == 200, r.body
    saved = _j.loads(r.body)
    assert saved["name"] == "product-ideas" and saved["role"] == "Writes TikTok ideas"   # role falls back to the description
    text = (Path(project.home) / "agents" / "product-ideas.md").read_text(encoding="utf-8")
    assert "permissions: auto" in text and "every: 1d" in text and "bash" not in text
    listing = _j.loads(server.authed("GET", "/api/agents").body)
    assert [a["name"] for a in listing["agents"]] == ["product-ideas"] and "build_model" in listing["models"]
    state = _j.loads(server.authed("GET", "/api/state").body)
    assert state["models"][0]["name"] == "@product-ideas"
    # rename + switch to chat only
    r = server.authed("POST", "/api/agents", dict(form, original="product-ideas", name="ideas", can_act=False, every=""))
    assert r.status == 200 and not (Path(project.home) / "agents" / "product-ideas.md").exists()
    # cross-site / no CSRF cannot create agents
    assert server.req("POST", "/api/agents", form, {"Cookie": server.cookie, "Origin": server.origin}).status == 403
    r = server.authed("POST", "/api/agents/ideas/delete", {})
    assert r.status == 200 and not (Path(project.home) / "agents" / "ideas.md").exists()


@pytest.mark.parametrize("bad,msg", [
    ({"name": ""}, "name"), ({"model": "nope"}, "unknown model"), ({"workspace": "relative/dir"}, "full path"),
    ({"every": "daily", "task": ""}, "each time"), ({"every": "daily", "can_act": False}, "Can do things"),
    ({"every": "minutely"}, "hourly, daily or weekly"), ({"role": "", "description": ""}, "describe"),
])
def test_agent_form_validation(project, bad, msg):
    gw, _ = make_gw(project, [])
    form = {"name": "a", "description": "d", "role": "r", "can_act": True, "task": "t"} | bad
    with pytest.raises(GatewayError, match=msg):
        gw.save_agent(form)


def test_agent_draft_fills_in_the_form(project):
    reply = ('Sure! {"name": "Morning Ideas!", "description": "TikTok ideas each morning", '
             '"role": "You are a short-video strategist.", "brain": "coding", "can_act": false, '
             '"commands": true, "auto": false, "schedule": "daily", "task": "Write ideas."}')
    gw, holder = make_gw(project, [Response(text=reply)])
    d = gw.draft_agent("every morning write tiktok ideas for my products")
    assert d["name"] == "morning-ideas" and d["every"] == "daily"
    assert d["can_act"] and d["auto"]                       # a schedule needs both
    assert d["model"] in gw.registry.models
    with pytest.raises(GatewayError, match="unreadable"):
        make_gw(project, [Response(text="no idea")])[0].draft_agent("x")




def test_the_gateway_loads_every_module_at_start():
    code = ("import sys; from harness.gateway.server import load_everything; assert 'harness.reviews' not in sys.modules; "
            "load_everything(); assert 'harness.reviews' in sys.modules")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_bypass_is_full_access_in_the_main_chat_alone_and_leaves_every_other_never(project, tmp_path):
    outside, home = tmp_path / "elsewhere" / "note.txt", Path(project.home)
    outside.parent.mkdir()
    (home / "agents").mkdir(exist_ok=True)
    (home / "agents" / "worker.md").write_text("---\npermissions: auto\n---\nYou work.", encoding="utf-8")
    gw, _ = make_gw(project, [])

    def run(model=None):
        live = gw.create(model, "agent")
        for path in (outside, home / "agents" / "worker.md", home / "full_access.json", "AGENTS.md"):
            live.dispatcher.execute(ToolCall("write_file", {"path": str(path), "content": "hello"}))
        return live, [x["decision"] for x in live.dispatcher.log]
    first, how = run()
    assert how == ["never"] * 4 and not first.auto
    gw.set_bypass(first, True)
    live, how = run()                                    # a new chat begins with it
    assert outside.read_text() == "hello" and how[1:] == ["never"] * 3 and live.auto and live.dispatcher.sandbox is None
    outside.unlink()
    worker, how = run("@worker")                         # an agent keeps its own rules
    assert not outside.exists() and how == ["never"] * 4
    gw.set_bypass(worker, False)
    assert not worker.auto and live.auto
    gw.set_bypass(live, False)
    assert not first.auto and not first.dispatcher.gate.everywhere and not run()[0].auto


def test_switching_bypass_on_answers_the_question_on_the_screen(project):
    gw, _ = make_gw(project, [Response(text="", tool_calls=[ToolCall("write_file", {"path": "a.txt", "content": "hi"})]), Response(text="done")])
    live = gw.create(None, "agent")
    gw.send(live, "write it")
    for _ in range(1500):
        if gw._pending:
            break
        time.sleep(0.05)
    gw.set_bypass(live, True)
    for _ in range(1500):
        if not live.working:
            break
        time.sleep(0.05)
    assert Path(project.workspace, "a.txt").read_text() == "hi"


def test_a_question_that_waits_for_a_tap_gives_the_card_to_others(project):
    from harness.gpu import model_turn
    gw, _ = make_gw(project, [Response(text="", tool_calls=[ToolCall("write_file", {"path": "a.txt", "content": "hi"})]), Response(text="done")])
    live = gw.create(None, "agent")
    gw.send(live, "write it")
    for _ in range(600):                                                    # it saves the files first (git), slow while other tests keep the disk busy
        if gw._pending:
            break
        time.sleep(0.05)
    assert gw._pending
    with model_turn(project.home, timeout=3, owner=True, who="a video"):
        pass
    gw.resolve(next(iter(gw._pending)), True)
    for _ in range(1500):
        if not live.working:
            break
        time.sleep(0.05)
    assert Path(project.workspace, "a.txt").read_text() == "hi" and live.turn is None


def test_a_question_in_one_chat_does_not_hold_up_another(project):
    gw, _ = make_gw(project, [Response(text="", tool_calls=[ToolCall("write_file", {"path": "a.txt", "content": "hi"})]),
                              Response(text="second answer"), Response(text="first answer")])
    first, second = gw.create(None, "agent"), gw.create(None, "agent")

    def until(check):
        end = time.monotonic() + 30
        while not check():
            assert time.monotonic() < end
            time.sleep(0.02)
    gw.send(first, "write it")
    until(lambda: gw._pending)
    with pytest.raises(GatewayError, match="turn is running"):
        gw.set_mode(first, "chat")
    gw.send(second, "hello")
    until(lambda: not second.working)
    assert second.session.messages[-1]["content"] == "second answer" and first.working and gw._pending
    gw.resolve(next(iter(gw._pending)), True)
    until(lambda: not first.working)
    assert first.session.messages[-1]["content"] == "first answer" and not gw._busy.locked()
    assert Path(project.workspace, "a.txt").read_text() == "hi"


def test_with_full_access_the_main_chat_may_change_vaultone_itself_but_not_its_gate(project, monkeypatch):
    from harness import HARNESS_DIR
    from harness.gateway import core
    gw, _ = make_gw(project, [])
    probe = os.path.join(HARNESS_DIR, "gateway", "static", "zz-probe.txt")
    gate_file = os.path.join(REPO, "delegation", "zz-probe.txt")

    def tries(live):
        for p in (probe, gate_file):
            live.dispatcher.execute(ToolCall("write_file", {"path": p, "content": "x"}))
        return [x["decision"] for x in live.dispatcher.log]
    try:
        live = gw.create(None, "agent")
        assert tries(live) == ["never", "never"] and "restart_vaultone" not in {t["name"] for t in live.dispatcher.specs()}
        gw.set_bypass(live, True)
        live = gw.create(None, "agent")
        assert tries(live) == ["ask-approved", "never"] and os.path.isfile(probe)
        assert "## Your own code" in live.session.messages[0]["content"]
        out = []
        monkeypatch.setattr(core.os, "_exit", out.append)
        live.dispatcher.execute(ToolCall("restart_vaultone", {}))
        gw._start_again()
        assert out == [core.RESTART]
    finally:
        for p in (probe, gate_file):
            if os.path.isfile(p):
                os.remove(p)


def test_denial_consumes_approval(project):
    from harness.gateway.core import Pending
    gw, _ = make_gw(project, [])
    live = gw.create(None, "chat")
    p = Pending("request", live.session.id, time.monotonic() + 60)
    gw._pending[p.id] = p
    gw.resolve(p.id, False)
    assert not gw.describe(live)["pending"]
    with pytest.raises(GatewayError):
        gw.resolve(p.id, True)
    assert p.event.is_set() and not p.approved


def test_agent_edit_refreshes_live_chats(project, tmp_path):
    script = []
    gw, _ = make_gw(project, script)
    form = gw.save_agent(dict(name="helper", role="Old role", can_act=True))
    idle = gw.create("@helper", "chat")
    active = gw.create("@helper", "agent")

    def edit(messages):
        gw.save_agent(dict(form, original="helper", workspace=str(tmp_path), role="New role", auto=True))
        assert active.dispatcher.workspace == project.workspace
        return Response(text="ok")

    script.append(edit)
    gw.send(active, "go", wait=True)
    assert not ev(active, "error")
    for chat in (idle, active):
        assert Path(gw.get(chat.session.id).dispatcher.workspace) == tmp_path
        assert "New role" in chat.session.messages[0]["content"] and chat.auto
    assert idle.session.mode == "chat"


def test_failed_turn_start_leaves_chat_ready(project, monkeypatch):
    gw, _ = make_gw(project, [])
    live = gw.create(None, "chat")

    def fail(thread):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as m:
        m.setattr(threading.Thread, "start", fail)
        with pytest.raises(GatewayError):
            gw.send(live, "hello")
    assert not live.working and not gw.transcript(live)
    assert not live.events


@pytest.mark.parametrize("before_worker", [True, False])
def test_accepted_photo_survives_restart(project, monkeypatch, before_worker):
    from harness.sessions import Session
    gw, _ = make_gw(project, [])
    live = gw.create(None, "chat")
    recovered = []

    def restart():
        recovered.append(Session.resume(project.sessions_dir, live.session.id, ""))
    if before_worker:
        monkeypatch.setattr(threading.Thread, "start", lambda thread: None)
        assert gw.send(live, "", images=["YWJj"])["started"]
        restart()
    else:
        monkeypatch.setattr(gw, "_run_turn", lambda *_: restart() or {})
        gw.send(live, "", images=["YWJj"], wait=True)
    assert recovered[0].messages[1] == {"role": "user", "content": "(photo)", "images": ["YWJj"]}


def test_reconnect_as_compaction_saves_the_shorter_chat(project, monkeypatch):
    gw, _ = make_gw(project, [Response(text="summary"), Response(text="answer")])
    live = gw.create(None, "chat")
    live.session.messages += [{"role": "user", "content": "old"}, {"role": "assistant", "content": "ok"}] * 6
    live.session.scale = 100000
    write, views = live.session._write, []

    def capture(record):
        write(record)
        if record["type"] == "snapshot":
            views.append(gw.describe(live))
    monkeypatch.setattr(live.session, "_write", capture)
    gw.send(live, "new", wait=True)
    assert [m["text"] for m in views[0]["transcript"]].count("new") == 1


def test_failed_model_load_keeps_the_message_in_the_open_chat(project, monkeypatch):
    gw, _ = make_gw(project, [])
    live = gw.create(None, "chat")

    def unavailable(name):
        raise RuntimeError("offline")
    monkeypatch.setattr(gw, "_client_for", unavailable)
    gw.send(live, "hello", wait=True)
    assert [m["text"] for m in gw.transcript(live) if m["role"] == "user"] == ["hello"]
    live.session.maybe_compact(Scripted("m", []), force=True)
    again, _ = make_gw(project, [])
    assert again.transcript(again.get(live.session.id)) == gw.transcript(live)
    gw.rewind(live, {"text": "hello"})
    assert not gw.transcript(live)


def test_posix_shell_releases_terminal_on_exit_and_failed_spawn(monkeypatch):
    from types import SimpleNamespace

    from harness.gateway.terminal import _PosixShell

    monkeypatch.setattr(_PosixShell, "resize", lambda *_: None)
    for failed in (False, True):
        master, child = os.pipe()
        monkeypatch.setitem(sys.modules, "pty", SimpleNamespace(openpty=lambda: (master, child)))
        try:
            if failed:
                with pytest.raises(FileNotFoundError):
                    _PosixShell(80, 24, ".", {"SHELL": "missing-shell-for-test"})
            else:
                with monkeypatch.context() as m:
                    m.setattr(subprocess, "Popen", lambda *a, **kw: SimpleNamespace(wait=lambda: None))
                    assert _PosixShell(80, 24, ".", {"SHELL": "sh"}).read() == ""
            for fd in (master, child):
                with pytest.raises(OSError):
                    os.fstat(fd)
        finally:
            for fd in (master, child):
                with contextlib.suppress(OSError):
                    os.close(fd)


def test_closing_a_shell_that_is_just_ending_is_no_error(monkeypatch):
    import signal
    from types import SimpleNamespace

    from harness.gateway.terminal import _PosixShell
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)

    def refused(*_):
        raise PermissionError(1, "Operation not permitted")          # a Mac's answer for a process that has ended and was not waited for yet
    monkeypatch.setattr(os, "killpg", refused, raising=False)
    shell = _PosixShell.__new__(_PosixShell)
    shell._p = SimpleNamespace(pid=1)
    shell.kill()


def test_shutdown_closes_phone_shell(project, monkeypatch):
    gw, _ = make_gw(project, [])
    stopped = threading.Event()
    monkeypatch.setattr(gw.terminal, "close", stopped.set)
    gw.shutdown()
    assert stopped.is_set()


def test_local_reconnect_during_answer_save_shows_it_once(project, monkeypatch):
    gw, _ = make_gw(project, [Response(text="answer")])
    live = gw.create(None, "chat")
    write, snapshots = live.session._write, []

    def capture(record):
        write(record)
        if record.get("message", {}).get("role") == "assistant":
            snapshots.append(gw.describe(live))

    monkeypatch.setattr(live.session, "_write", capture)
    gw.send(live, "question", wait=True)
    view, = snapshots
    words = [m["text"] for m in view["transcript"]]
    words.extend(e["data"]["text"] for e in live.wait_events(view["next_event"], 0) if e["kind"] == "assistant")
    assert words == ["question", "answer"]


@pytest.mark.parametrize("settings", ["rules", "schedules"])
def test_concurrent_phone_settings_keep_both_changes(project, monkeypatch, settings):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from harness.gateway import cloud_chat, rules

    gw, _ = make_gw(project, [])
    if settings == "schedules":
        gw.scheduler = SimpleNamespace(from_now=lambda _: None)

        def change(sid):
            chat = SimpleNamespace(session=SimpleNamespace(id=sid), cloud=SimpleNamespace(view=dict))
            cloud_chat.repeat(gw, chat, {"text": sid, "at": "09:30"})
        module, keys = cloud_chat, ("a", "b")
    else:
        def change(label):
            gw.rules({"label": label, "to": "never"})
        module, keys = rules, ("Read files", "Write and change files")
    saving, saved = threading.Event(), threading.Event()
    write = module._atomic_write

    def pause(path, text):
        if not saving.is_set():
            saving.set()
            saved.wait(.3)
        write(path, text)
        saved.set()

    monkeypatch.setattr(module, "_atomic_write", pause)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(change, keys[0])
        assert saving.wait(2)
        change(keys[1])
        first.result()
    if settings == "schedules":
        assert set(cloud_chat.repeats(gw)) == set(keys)
    else:
        assert [t["state"] for t in gw.rules()["things"] if t["label"] in keys] == ["never", "never"]


def test_done_snapshot_is_idle(project, monkeypatch):
    gw, _ = make_gw(project, [])
    live = gw.create(None, "chat")
    emit, snapshots = live.emit, []

    def capture(kind, data):
        emit(kind, data)
        if kind == "done":
            snapshots.append(gw.describe(live))

    monkeypatch.setattr(live, "emit", capture)
    gw.send(live, "hello", wait=True)
    assert [s["busy"] for s in snapshots] == [False]


def _phone(code, **data):
    if not shutil.which("node"):
        pytest.skip("Node unavailable")
    root = REPO / "harness/gateway/static"
    src = """
    const dom = {}, node = tag => ({tag, children:[], style:{}, value:"", dataset:{},
      classList:{add(){},remove(){},toggle(){}}, addEventListener(){}, dispatchEvent(){},
      appendChild(x){this.children.push(x); return x}, append(...xs){this.children.push(...xs)},
      setAttribute(){}, replaceChildren(){}, querySelectorAll(){return []}});
    const document = {querySelector:()=>({content:""}),querySelectorAll:()=>[], createElement:node,
      getElementById:id=>dom[id]??=node(id),body:node("body"),addEventListener(){}};
    const window = {matchMedia:()=>({matches:false}),addEventListener(){}}, history={state:null};
    """
    for name in ("md.js", "home.js", "cloud.js", "app.js"):
        src += (root / name).read_text(encoding="utf8").split("\ninitTabs();")[0] + "\n"
    src += "const input=" + json.dumps(data) + ";(async()=>{" + code + "})().then(v=>console.log(JSON.stringify(v)))"
    return json.loads(subprocess.check_output(["node", "-"], input=src, encoding="utf8", timeout=10))


def test_truncated_memory_is_read_only():
    assert _phone("""
      const box = fileEditor("helper", {path:"notes.md", text:"preview", truncated:true});
      return box.children.filter(x=>["textarea","button","pre"].includes(x.tag)).map(x=>x.tag);
    """) == ["pre"]


def test_corrupt_saved_room_does_not_block_reopening_a_chat():
    assert _phone("""
      who="codex"; people=[{who, provider:"cloud"}]; load=()=>"{"; drawRoom=()=>{};
      cloudRoom({cloud:{folder:"project",hide:[],see:["project"]}});
      return room.folder;
    """) == "project"


def test_new_chat_ignores_invalid_saved_project():
    assert _phone("""
      who="codex"; people=[{who, provider:"cloud"}]; load=()=>'{"folder":"a"}'; drawRoom=()=>{};
      cloudRoom(null); return [room.folder,room.hide,room.see];
    """) == ["", [], []]


def test_daily_save_answer_stays_in_its_chat():
    assert _phone("""
      who="codex"; people=[{who, provider:"cloud"}]; sid="a"; room={folder:"a", hide:[]};
      $("model").closest=()=>({}); $("agent-page").replaceChildren=function(...xs){this.children=xs};
      api=async()=>({repeat:{text:"first",at:"00:00"}}); toast=()=>{};
      cloudProfile();
      const daily=$("agent-page").children.find(x=>x.children[0]?.textContent==="Every day at");
      daily.children[1].value="00:00"; daily.children[2].value="first";
      daily.children[3].onclick({stopPropagation(){}});
      let redrawn=false;
      visit++; sid="b"; room={folder:"b", hide:[]}; cloudProfile=()=>{redrawn=true};
      await Promise.resolve(); return redrawn;
    """) is False


def test_approval_still_shows_the_edit_with_a_non_text_patch():
    assert _phone("""
      drawHead=()=>{};
      askCard({id:"1",tool:"edit_file",arguments:{path:"a",patch:{},new_string:"new"}});
      const card=asks.get("1"); clearInterval(card.timer);
      return card.el.children.find(e=>e.className==="diff").children.map(e=>e.textContent);
    """) == ["+ new"]


def test_failed_denial_does_not_enable_allow_over_a_correction():
    assert _phone("""
      drawHead=()=>{}; api=async()=>{throw Error("offline")};
      askCard({id:"1",tool:"bash",arguments:{command:"build"}});
      const card=asks.get("1"); clearInterval(card.timer);
      const words=card.el.children.at(-2), [yes,no]=card.el.children.at(-1).children;
      words.value="wait"; words.oninput(); await no.onclick();
      return [yes.disabled,no.disabled];
    """) == [True, False]


def test_model_change_stays_in_original_chat():
    assert _phone("""
      initHome=refreshSessions=refreshHome=()=>{};
      await init();
      const paths=[];
      api=async(m,path)=>paths.push(path);
      models=[{name:"m",default:true}]; sid="a";
      $("model").onchange({target:{value:"m"}});
      sid="b"; await Promise.resolve();
      return paths;
    """) == ["/api/sessions/a/model", "/api/sessions/a/mode"]


def test_reconnecting_after_a_photo_does_not_restore_a_sent_message():
    assert _phone("""
      globalThis.EventSource=class {};
      sid="a"; busy=true;
      logEl.querySelector=()=>null;
      let last=said("look", 1);
      logEl.querySelectorAll=()=>[last];
      openSession=async()=>{busy=false; last=said("look"); return true;};
      subscribe(1); es.onerror(); await es.onopen();
      return $("text").value;
    """) == ""


def test_past_chats_belong_to_the_selected_coding_app():
    assert _phone("""
      who="codex";
      chatRows=[{first:"other",model:"claude",folder:"repo"},{first:"mine",model:"codex",folder:"repo"}];
      renderChats();
      return $("chat-list").children.map(c=>c.children[0]?.textContent || c.textContent);
    """) == ["mine"]


def test_search_names_the_coding_app():
    assert _phone("""
      people=[{who:"codex",provider:"cloud",name:"Codex",ts:0}];
      chatRows=[{id:"a",first:"a project",last:"ok",model:"codex",folder:"repo",updated:1}];
      $("home-find").value="project"; drawHome();
      return $("home-list").children[0].children[0].children[1].textContent;
    """) == "Codex: ok"


def test_send_keeps_next_draft():
    assert _phone("""
      sid="a"; who="@helper"; $("text").value="first"; photos=["old"];
      api=async()=>{};
      const pending=send({preventDefault(){}});
      $("text").value="next"; photos.push("new");
      await pending;
      const next=[$("text").value,photos.slice()];
      notice=()=>{}; api=async()=>{throw Error("offline")};
      await send({preventDefault(){}});
      return [next,[$("text").value,photos]];
    """) == [["next", ["new"]]] * 2


def test_reopen_renders_generated_media(project):
    gw, _ = make_gw(project, [])
    live = gw.create(None, "agent")
    live.session.messages.extend([
        {"role": "assistant", "tool_calls": [{"name": "generate_image", "arguments": {}}]},
        {"role": "tool", "content": "private output media/generated.png"},
    ])
    snapshot = gw.describe(live)
    assert "private output" not in json.dumps(snapshot)
    assert _phone("""
      api=async()=>input.snapshot; step=enterTalk=subscribe=()=>{};
      await openSession(input.snapshot.id);
      return logEl.children.filter(x=>x.tag==="img").map(x=>x.alt);
    """, snapshot=snapshot) == ["media/generated.png"]


def test_the_switch_in_the_chat_of_a_deleted_agent_leaves_the_main_chat_alone(project):
    gw, _ = make_gw(project, [])
    gw.save_agent({"name": "gone", "description": "Helps", "role": "", "model": "build_model", "can_act": True})
    main, live = gw.create("build_model", "agent"), gw.create("@gone", "agent")
    gw.delete_agent("gone")
    gw.set_bypass(live, True)
    assert not project.full_access() and not main.auto


def test_an_unchanged_page_file_is_not_sent_again(server):
    first = server.req("GET", "/app.js")
    again = server.req("GET", "/app.js", headers={"If-None-Match": first.getheader("ETag")})
    assert first.status == 200 and first.body and (again.status, again.body) == (304, b"")
    assert server.req("GET", "/app.js", headers={"If-None-Match": 'W/"old"'}).body == first.body
    assert server.authed("GET", "/api/state").getheader("Cache-Control") == "no-store"


def test_late_pickers_stay_closed_after_leaving_a_project():
    assert _phone("""
      who="codex"; room={folder:"a"}; putAway=takeOut=drawRoom=()=>{};
      refreshHome=async()=>{}; api=async()=>({folders:[],files:[],up:null});
      $("viewer").hidden=true;
      const folder=pickFolder("a"), ticks=pickSeen();
      leaveTalk();
      await Promise.all([folder,ticks]);
      return $("viewer").hidden;
    """) is True


def test_late_issue_list_stays_in_its_project():
    assert _phone("""
      room={folder:"a"}; api=async()=>({tasks:[]}); $("viewer").hidden=true;
      visit++;
      const late=pickTask();
      room={folder:"b"};
      await late;
      return $("viewer").hidden;
    """) is True


def test_a_pending_visibility_change_belongs_to_its_chat():
    assert _phone("""
      sid="one"; room={folder:"a", hide:[]}; remember=drawRoom=()=>{};
      let finish;
      const posts=[]; api=async(method,url)=>{ posts.push(url); if (posts.length===1) await new Promise(resolve=>finish=resolve); };
      visit++;
      const first=tick("a/notes",false);
      await Promise.resolve();
      const late=tick("a/private",false);
      sid="two"; room={folder:"b",hide:[]};
      finish(); await Promise.all([first,late]);
      return [posts,room.hide];
    """) == [["/api/sessions/one/hide"], []]


def test_a_full_disk_is_named(server, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(server.gw, "board", full)
    r = server.authed("GET", "/api/board")
    assert r.status == 507 and b"disk is full" in r.body


def test_half_an_emoji_neither_ends_the_stream_nor_locks_the_chat(server):
    from harness.models.providers import LlamaCppProvider
    provider = object.__new__(LlamaCppProvider)
    provider.cfg = ModelConfig(name="m", provider="llamacpp", model="x", base_url="http://x")
    half = provider._finish("Hi \ud83d", "", [ToolCall("read_file", {"path": "\ud83d\ude00"})], {})
    assert half.text == "Hi \ufffd" and half.tool_calls[0].arguments == {"path": "\U0001f600"}
    sid = json.loads(server.authed("POST", "/api/sessions", {}).body)["id"]
    live = server.gw.get(sid)
    live.emit("delta", {"text": "\ud83d"})
    live.emit("done", {"stop": "done"})
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    c.request("GET", f"/api/sessions/{sid}/events", headers={"Cookie": server.cookie, "Host": server.host})
    r, seen = c.getresponse(), b""
    while b"done" not in seen:
        seen += r.fp.readline()
    c.close()
    assert b"ud83d" in seen and server.authed("GET", f"/api/sessions/{sid}").status == 200


def test_a_message_that_still_waited_when_the_app_was_stopped_is_in_the_chat(project):
    from harness.sessions import Session
    s = Session.create(project.sessions_dir, "m", "system")
    for m in ({"role": "user", "content": "one"}, {"role": "assistant", "content": "1"}):
        if m["role"] == "user":
            s.waits("one")
        s._write({"type": "message", "message": m})
    s.waits("two")                                            # killed here

    def said():
        return [m["content"] for m in Session.resume(project.sessions_dir, s.id, "system").messages if m["role"] == "user"]
    assert said() == ["one", "two"]
    s.waits("three")
    s._write({"type": "message", "message": {"role": "user", "content": "three"}})
    assert said() == ["one", "two", "three"]
    messages = Session.resume(project.sessions_dir, s.id, "system").messages
    assert [m["role"] for m in messages[1:]] == ["user", "assistant"] * 3
