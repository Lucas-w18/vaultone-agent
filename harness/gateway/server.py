"""`harness serve`: the phone gateway over HTTP (stdlib only).

    GET  /                          app page (or the login page)
    GET  /app.js /app.css           static, no secrets
    POST /login /logout             token -> cookie
    GET  /api/state                 models, modes, sessions
    POST /api/sessions              {model, mode} -> new session
    GET  /api/sessions/<id>         transcript, mode, model, pending asks
    GET  /api/sessions/<id>/events  server-sent events (?after=N)
    POST /api/sessions/<id>/send    {text}
    POST /api/sessions/<id>/mode    {mode}
    POST /api/sessions/<id>/model   {model}
    POST /api/sessions/<id>/delete  delete the conversation
    POST /api/approvals/<aid>       {approve: true|false}
    GET  /api/agents                agents (as form fields), models
    POST /api/agents                {name, description, role, model, can_act, commands, auto, every, task, workspace, original}
    POST /api/agents/draft          {text} -> every field filled in by the default model
    POST /api/agents/<name>/delete

Checks, in order, on every request: Host is the gateway (else 421); for a
POST, Origin is the gateway (else 403); then the auth cookie (else 401), and
for every POST but /login the X-CSRF-Token header (else 403) and a JSON body.
"""
from __future__ import annotations

import json
import re
import os
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .core import Gateway, GatewayError
from .security import Auth

STATIC_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "static")
MAX_BODY = 64 * 1024


def _app_version() -> str:
    """Changes whenever the page's files change: an open phone app reloads itself."""
    import hashlib
    h = hashlib.sha256()
    for n in sorted(os.listdir(STATIC_DIR)):
        if n.endswith((".js", ".css", ".html")):
            h.update(open(os.path.join(STATIC_DIR, n), "rb").read())
    return h.hexdigest()[:12]


APP_VERSION = _app_version()
SEND_BODY = 12 * 1024 * 1024      # a message with up to MAX_IMAGES photos
MAX_IMAGES = 4
B64_RE = re.compile(r"[A-Za-z0-9+/]+={0,2}")
SSE_KEEPALIVE = 15.0
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' blob:; img-src 'self' data: blob:; media-src 'self'; manifest-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
# A game the agent wrote (Godot web build) is untrusted code. `sandbox allow-scripts` gives it an opaque origin:
# it can't read the app, its cookie or its CSRF token, so it can't approve its own Asks. Its files are fetched
# through a per-game capability URL (Auth.play_key) instead of the login cookie.
GAME_CSP = ("sandbox allow-scripts allow-pointer-lock; default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' blob:; worker-src 'self' blob:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
STATIC = {"/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/model-viewer.js": ("model-viewer.js", "text/javascript; charset=utf-8"),   # Apache-2.0, Google
          "/icon-180.png": ("icon-180.png", "image/png"),
          "/icon-512.png": ("icon-512.png", "image/png")}


def _static(name: str) -> bytes:
    with open(os.path.join(STATIC_DIR, name), "rb") as f:
        return f.read()


def make_handler(gw: Gateway, auth: Auth, stopping: threading.Event):
    class Handler(BaseHTTPRequestHandler):
        server_version = "vaultone-gateway"
        sys_version = ""

        def log_message(self, fmt, *args):            # quiet, and never log cookies
            pass

        # ── responses ────────────────────────────────────────────────────────
        def _headers(self, status: int, ctype: str, length: int | None, extra: dict | None = None, csp: str = CSP):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Content-Security-Policy", csp)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
            self._headers(status, ctype, len(body), extra)
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, obj, extra: dict | None = None):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                       {"X-App-Version": APP_VERSION, **(extra or {})})

        def _err(self, status: int, msg: str):
            self._json(status, {"error": msg})

        def _redirect(self, to: str, extra: dict | None = None):
            self._headers(303, "text/plain", 0, dict(extra or {}, Location=to))

        # ── checks ───────────────────────────────────────────────────────────
        def _host_ok(self) -> bool:
            if auth.host_ok(self.headers.get("Host")):
                return True
            self._err(421, "unknown host")
            return False

        def _authed(self) -> bool:
            return auth.cookie_ok(self.headers.get("Cookie"))

        def _body(self, limit: int = MAX_BODY) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > limit:
                left = min(max(n, 0), 16 * MAX_BODY)      # discard a bounded amount so the 413 is seen
                while left > 0:
                    chunk = self.rfile.read(min(left, 65536))
                    if not chunk:
                        break
                    left -= len(chunk)
                raise GatewayError("request body too large", 413)
            return self.rfile.read(n) if n else b""

        # ── GET ──────────────────────────────────────────────────────────────
        def do_GET(self):
            if not self._host_ok():
                return
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            try:
                if path in STATIC:
                    name, ctype = STATIC[path]
                    return self._send(200, _static(name), ctype)
                if path == "/":
                    if not self._authed():
                        msg = b"Wrong token." if "bad=1" in url.query else b""
                        page = _static("login.html").replace(b"{{MSG}}", msg)
                        return self._send(200, page, "text/html; charset=utf-8")
                    page = (_static("app.html").replace(b"{{CSRF}}", auth.csrf_token.encode())
                            .replace(b"{{VERSION}}", APP_VERSION.encode()))
                    # sliding expiry: every app load renews the cookie for another COOKIE_MAX_AGE
                    return self._send(200, page, "text/html; charset=utf-8", {"Set-Cookie": auth.set_cookie()})
                if path.startswith("/play/"):              # before the login check: see GAME_CSP
                    parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
                    if len(parts) < 4 or not auth.play_ok(parts[1], parts[2]):
                        return self._err(404, "not found")
                    return self._file(*gw.game_file(parts[1], "/".join(parts[3:])), csp=GAME_CSP,
                                      extra={"Access-Control-Allow-Origin": "*"})
                if not self._authed():
                    return self._err(401, "not logged in")
                if path == "/api/state":
                    return self._json(200, {"models": gw.models(), "modes": ["chat", "agent"],
                                            "sessions": gw.sessions(),
                                            "approval_timeout": gw.approval_timeout})
                if path == "/api/agents":
                    return self._json(200, gw.agent_list())
                if path == "/api/dashboard":
                    return self._json(200, gw.dashboard())
                if path == "/api/system":
                    return self._json(200, gw.system_status())
                if path == "/api/media":
                    return self._json(200, gw.all_media())
                if path == "/api/posts":
                    return self._json(200, gw.posts())
                if path == "/api/studio":
                    st = gw.studio_jobs()
                    st["jobs"] = [{**j, "play": f"/play/{j['id']}/{auth.play_key(j['id'])}/index.html"}
                                  if j.get("kind") == "game" else j for j in st["jobs"]]   # copies: keys stay off disk
                    return self._json(200, st)
                parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
                if len(parts) == 4 and parts[:2] == ["api", "posts"] and parts[3] == "media":
                    return self._file(*gw.post_media(parts[2]))
                if len(parts) == 3 and parts[:2] == ["api", "agents"]:
                    return self._json(200, gw.agent_detail(parts[2]))
                if len(parts) == 4 and parts[:2] == ["api", "agents"] and parts[3] == "live":
                    return self._json(200, gw.agent_live(parts[2]))
                if len(parts) == 4 and parts[:2] == ["api", "agents"] and parts[3] == "file":
                    rel = (urllib.parse.parse_qs(url.query).get("path") or [""])[0]
                    return self._json(200, gw.agent_file(parts[2], rel))
                if len(parts) == 5 and parts[:2] == ["api", "agents"] and parts[3] == "media":
                    return self._file(*gw.agent_media(parts[2], parts[4]))
                if len(parts) == 3 and parts[:2] == ["api", "sessions"]:
                    return self._json(200, gw.describe(gw.get(parts[2])))
                if len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "events":
                    return self._sse(gw.get(parts[2]), url.query)
                if len(parts) >= 6 and parts[:2] == ["api", "sessions"] and parts[3] == "media":
                    return self._file(*gw.media_file(parts[2], urllib.parse.unquote("/".join(parts[4:]))))
                return self._err(404, "not found")
            except GatewayError as e:
                return self._err(e.status, str(e))

        def _file(self, path: str, ctype: str, csp: str = CSP, extra: dict | None = None):
            """A generated image or video. Byte ranges, because iPhone video needs them."""
            size = os.path.getsize(path)
            start, end, status = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start, end = int(m.group(1)), min(int(m.group(2) or end), end)
                else:
                    start = max(0, size - int(m.group(2)))
                status = 206
            if start > end:
                return self._headers(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
            extra = {"Accept-Ranges": "bytes", **(extra or {})}
            if status == 206:
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            self._headers(status, ctype, end - start + 1, extra, csp)
            if self.command == "HEAD":
                return
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def _sse(self, live, query: str):
            q = urllib.parse.parse_qs(query)
            try:
                after = int((q.get("after") or ["0"])[0])
                if self.headers.get("Last-Event-ID"):
                    after = max(after, int(self.headers["Last-Event-ID"]) + 1)
            except ValueError:
                after = 0
            self._headers(200, "text/event-stream; charset=utf-8", None, {"X-Accel-Buffering": "no"})
            try:
                self.wfile.write(b"retry: 2000\n\n")
                self.wfile.flush()
                while not stopping.is_set():
                    evs = live.wait_events(after, SSE_KEEPALIVE)
                    if not evs:
                        self.wfile.write(b": keepalive\n\n")
                    for e in evs:
                        self.wfile.write(f"id: {e['id']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n".encode())
                        after = e["id"] + 1
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return

        # ── POST ─────────────────────────────────────────────────────────────
        def do_POST(self):
            # Read the (bounded) body before any refusal: closing a socket with
            # unread data makes Windows send RST, and the client never sees the 403.
            try:
                big = self.path.endswith(("/send", "/file")) or self.path.startswith("/api/studio/")
                raw = self._body(4 * SEND_BODY if self.path == "/api/studio/train"    # up to 30 training photos
                                 else SEND_BODY if big else MAX_BODY)
            except (GatewayError, ValueError):
                self.close_connection = True
                return self._err(413, "request body too large")
            if not self._host_ok():
                return
            if not auth.origin_ok(self.headers.get("Origin")):
                return self._err(403, "cross-origin request refused")
            path = urllib.parse.urlsplit(self.path).path
            try:
                if path == "/login":
                    return self._login(raw)
                if not self._authed():
                    return self._err(401, "not logged in")
                if not auth.csrf_ok(self.headers.get("X-CSRF-Token")):
                    return self._err(403, "missing or bad CSRF token")
                if path == "/logout":
                    return self._json(200, {"ok": True}, {"Set-Cookie": auth.clear_cookie()})
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._err(415, "JSON body required")
                try:
                    data = json.loads(raw or b"{}")
                except ValueError:
                    return self._err(400, "bad JSON")
                if not isinstance(data, dict):
                    return self._err(400, "JSON object required")
                return self._route_post(path, data)
            except GatewayError as e:
                return self._err(e.status, str(e))

        def _login(self, raw: bytes):
            client = self.client_address[0]
            if not auth.login_allowed(client):
                return self._err(429, "too many attempts; wait a minute")
            form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"))
            if auth.token_ok((form.get("token") or [""])[0]):
                return self._redirect("/", {"Set-Cookie": auth.set_cookie()})
            auth.login_failed(client)
            return self._redirect("/?bad=1")

        def _route_post(self, path: str, data: dict):
            parts = path.strip("/").split("/")
            if parts == ["api", "sessions"]:
                live = gw.create(data.get("model"), data.get("mode") or "chat")
                return self._json(200, gw.describe(live))
            if parts == ["api", "agents"]:
                return self._json(200, gw.save_agent(data))
            if len(parts) == 3 and parts[:2] == ["api", "studio"] and parts[2] in ("draft", "make", "make3d", "train", "quick", "posted"):
                imgs = data.get("images") or []
                if not isinstance(imgs, list) or len(imgs) > 3 or not all(
                        isinstance(i, str) and B64_RE.fullmatch(i) for i in imgs):
                    return self._err(400, "images: up to 3 base64 JPEG/PNG strings")
                return self._json(200, {"draft": gw.studio_draft, "make": gw.studio_make, "make3d": gw.studio_make3d, "train": gw.studio_train, "quick": gw.studio_quick,
                                        "posted": gw.studio_posted}[parts[2]](data))
            if parts == ["api", "agents", "draft"]:
                return self._json(200, gw.draft_agent(str(data.get("text") or "")))
            if len(parts) == 4 and parts[:2] == ["api", "agents"] and parts[3] == "delete":
                return self._json(200, gw.delete_agent(parts[2]))
            if len(parts) == 4 and parts[:2] == ["api", "agents"] and parts[3] == "run":
                return self._json(200, gw.run_now(parts[2]))
            if len(parts) == 4 and parts[:2] == ["api", "agents"] and parts[3] == "file":
                return self._json(200, gw.save_agent_file(parts[2], str(data.get("path") or ""),
                                                          str(data.get("text") or "")))
            if parts == ["api", "connect", "facebook"]:
                return self._json(200, gw.connect_facebook(data))
            if len(parts) == 3 and parts[:2] == ["api", "posts"]:
                return self._json(200, gw.answer_post(parts[2], data.get("approve") is True))
            if len(parts) == 3 and parts[:2] == ["api", "approvals"]:
                return self._json(200, gw.resolve(parts[2], data.get("approve") is True))
            if len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "delete":
                return self._json(200, gw.delete_session(parts[2]))
            if len(parts) == 4 and parts[:2] == ["api", "sessions"]:
                live = gw.get(parts[2])
                if parts[3] == "send":
                    imgs = data.get("images") or []
                    if not isinstance(imgs, list) or len(imgs) > MAX_IMAGES or not all(
                            isinstance(i, str) and B64_RE.fullmatch(i) for i in imgs):
                        return self._err(400, f"images: up to {MAX_IMAGES} base64 JPEG/PNG strings")
                    return self._json(200, gw.send(live, str(data.get("text") or ""), images=imgs))
                if parts[3] == "mode":
                    gw.set_mode(live, str(data.get("mode") or ""))
                    return self._json(200, gw.describe(live))
                if parts[3] == "model":
                    gw.set_model(live, str(data.get("model") or ""))
                    return self._json(200, gw.describe(live))
            return self._err(404, "not found")

        do_HEAD = do_GET

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def build_servers(gw: Gateway, auth: Auth, binds: list[str], port: int, stopping: threading.Event):
    """One listening socket per allowed address. Callers pass binds through
    security.check_bind first; this re-checks so no path skips it."""
    from .security import check_bind
    handler = make_handler(gw, auth, stopping)
    servers = []
    for b in binds:
        b = check_bind(b)
        cls = _Server
        if ":" in b:
            cls = type("_Server6", (_Server,), {"address_family": socket.AF_INET6})
        servers.append(cls((b, port), handler))
    return servers


def serve(project, port: int, binds: list[str], host_names: list[str], *, out=print, scheduler=None) -> int:
    from .security import allowed_hosts, load_or_create_token
    token, created = load_or_create_token(project.gateway_token_path)
    auth = Auth(token, allowed_hosts(binds, port, host_names))
    gw = Gateway(project, scheduler=scheduler)
    stopping = threading.Event()
    servers = build_servers(gw, auth, binds, port, stopping)
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True, name=f"gw-{s.server_address[0]}").start()
    out(f"vaultone gateway listening on: {', '.join(f'{b}:{port}' for b in binds)}")
    from .telegram import start as start_telegram
    start_telegram(gw, out)
    for h in sorted(auth.hosts):
        out(f"  open  http://{h}/")
    if created:
        out(f"\nNEW gateway token (enter it once on your phone; stored in {project.gateway_token_path}):\n  {token}\n")
    else:
        out(f"token: {project.gateway_token_path}  (harness serve --show-token to print it)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        stopping.set()
        gw.shutdown()
        for s in servers:
            s.shutdown()
            s.server_close()
    return 0
