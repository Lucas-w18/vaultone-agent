"""Phone gateway over HTTP. ROUTES lists the authenticated API.

Read bounded POST bodies before rejecting a request so Windows clients get
the response instead of a connection reset. Check Host and POST Origin even
for public pages and login. Every API route requires a cookie, plus a CSRF
header and a JSON object for POST. Logout also requires CSRF but no body.
"""
from __future__ import annotations

import contextlib
import errno
import gzip
import hashlib
import importlib
import json
import os
import pkgutil
import re
import socket
import threading
import traceback
import urllib.parse
from collections.abc import Callable
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import report
from ..models import ConfigError, ModelError
from . import cloud_chat, pair
from .core import Gateway, GatewayError
from .security import Auth

STATIC_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "static")
KIT_DIR = os.path.join(os.path.dirname(os.path.dirname(STATIC_DIR)), "builtin_skills", "code-video", "scripts")
MAX_BODY = 64 * 1024


def _app_version() -> str:
    """Changes whenever the page's files change: an open phone app reloads itself."""
    h = hashlib.sha256()
    for n in sorted(os.listdir(STATIC_DIR)):
        if n.endswith((".js", ".css", ".html")):
            h.update(_static(n))
    h.update(_static("filmset.js"))
    return h.hexdigest()[:12]


SEND_BODY = 12 * 1024 * 1024      # a message with up to MAX_IMAGES photos
MAX_IMAGES = 4
B64_RE = re.compile(r"[A-Za-z0-9+/]+={0,2}")
SSE_KEEPALIVE = 15.0
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' blob:; img-src 'self' data: blob:; media-src 'self' blob:; manifest-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
TERMINAL_CSP = CSP.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'")      # xterm.js writes its own styles
# A game the agent wrote (Godot web build) is untrusted code. `sandbox allow-scripts` gives it an opaque origin:
# it can't read the app, its cookie or its CSRF token, so it can't approve its own Asks. Its files are fetched
# through a per-game capability URL (Auth.play_key) instead of the login cookie.
GAME_CSP = ("sandbox allow-scripts allow-pointer-lock; default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' blob:; worker-src 'self' blob:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
STATIC = {"/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/home.js": ("home.js", "text/javascript; charset=utf-8"),
          "/md.js": ("md.js", "text/javascript; charset=utf-8"),
          "/cloud.js": ("cloud.js", "text/javascript; charset=utf-8"),
          "/login.js": ("login.js", "text/javascript; charset=utf-8"),
          "/voice.js": ("voice.js", "text/javascript; charset=utf-8"),
          "/gesture.js": ("gesture.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/model-viewer.js": ("model-viewer.js", "text/javascript; charset=utf-8"),   # Apache-2.0, Google
          "/plan.js": ("plan.js", "text/javascript; charset=utf-8"),
          "/filmset.js": ("filmset.js", "text/javascript; charset=utf-8"),               # the 3D set, the same file mockup.py draws with
          "/three.module.js": ("three.module.js", "text/javascript; charset=utf-8"),     # MIT, three.js authors
          "/three.core.js": ("three.core.js", "text/javascript; charset=utf-8"),
          "/terminal.js": ("terminal.js", "text/javascript; charset=utf-8"),
          "/terminal.css": ("terminal.css", "text/css; charset=utf-8"),
          "/xterm.js": ("xterm.js", "text/javascript; charset=utf-8"),                 # MIT, xterm.js authors
          "/xterm-fit.js": ("xterm-fit.js", "text/javascript; charset=utf-8"),
          "/xterm.css": ("xterm.css", "text/css; charset=utf-8"),
          "/shots.jpg": ("shots.jpg", "image/jpeg"),
          "/icon-180.png": ("icon-180.png", "image/png"),
          "/icon-512.png": ("icon-512.png", "image/png")}


KIT = ("filmset.js", "three.module.js", "three.core.js")


def _static(name: str) -> bytes:
    with open(os.path.join(KIT_DIR if name in KIT else STATIC_DIR, name), "rb") as f:
        return f.read()


APP_VERSION = _app_version()


class _Handler(BaseHTTPRequestHandler):
    server_version = "vaultone-gateway"
    sys_version = ""

    def __init__(self, *args, gw: Gateway, auth: Auth, stopping: threading.Event):
        self.gw = gw
        self.auth = auth
        self.stopping = stopping
        super().__init__(*args)

    def log_message(self, fmt, *args):
        # Request URLs can contain game capabilities.
        pass

    def _dispatch(self) -> None:
        self.answered = False
        try:
            post = self.command == "POST"
            raw = self._read_post() if post else b""
            if not self.auth.host_ok(self.headers.get("Host")):
                raise GatewayError("unknown host", 421)
            if post and not self.auth.origin_ok(self.headers.get("Origin")):
                raise GatewayError("cross-origin request refused", 403)

            url = urllib.parse.urlsplit(self.path)
            self.query = url.query
            if post and url.path == "/login":
                self._login(raw)
                return
            logged_in = self.auth.cookie_ok(self.headers.get("Cookie"))
            if not post and self._public_get(url.path, logged_in):
                return
            if not logged_in:
                raise GatewayError("not logged in", 401)
            if post and not self.auth.csrf_ok(self.headers.get("X-CSRF-Token")):
                raise GatewayError("missing or bad CSRF token", 403)
            if post and url.path == "/logout":
                self._json(200, {"ok": True}, {"Set-Cookie": self.auth.clear_cookie()})
                return

            self.data = self._json_body(raw) if post else {}
            self._api("POST" if post else "GET", url.path)
        except GatewayError as e:
            self._err(e.status, str(e))
        except ConnectionError:                 # the phone went away before its answer
            self.close_connection = True
        except Exception as e:                  # the phone showed nothing at all: the connection just closed (12-30)
            self.close_connection = True
            if self.answered:
                return
            if isinstance(e, TimeoutError):
                self._err(503, "the graphics card is busy with something else; try again in a moment")
            elif isinstance(e, (ModelError, ConfigError)):
                self._err(502, str(e)[:500])
            elif getattr(e, "errno", None) == errno.ENOSPC:      # errors.log can't take it either
                self._err(507, "The PC's disk is full, so nothing can be saved. Make room, then try again.")
            else:
                traceback.print_exc()
                report.keep_error(self.gw.project.home, f"{self.command} {urllib.parse.urlsplit(self.path).path}")
                self._err(500, "That went wrong on the PC. errors.log in VaultOne's folder says why.")

    do_GET = do_HEAD = do_POST = _dispatch

    def _api(self, method: str, path: str) -> None:
        handle, args = _resolve(method, path)
        result = handle(self, *args)
        if result is not None:  # File and event handlers write directly to the socket.
            self._json(200, result)

    def _read_post(self) -> bytes:
        limit = MAX_BODY
        if not self.auth.cookie_ok(self.headers.get("Cookie")):
            pass                                        # the body is read before the login is checked: a stranger gets no room for a video
        elif self.path == "/api/studio/train":
            limit = 4 * SEND_BODY  # up to 30 training photos
        elif self.path in ("/api/studio/reel", "/api/studio/clip"):
            limit = 9 * SEND_BODY  # one video of up to 80 MB
        elif self.path.endswith(("/send", "/file", "/hear")) or self.path.startswith("/api/studio/"):
            limit = SEND_BODY
        try:
            return self._body(limit)
        except (GatewayError, ValueError):
            self.close_connection = True
            raise GatewayError("request body too large", 413) from None

    def _json_body(self, raw: bytes) -> dict:
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            raise GatewayError("JSON body required", 415)
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            raise GatewayError("bad JSON") from None
        if not isinstance(data, dict):
            raise GatewayError("JSON object required")
        if re.search(rb"\\u[dD][89a-fA-F]", raw):               # half an emoji, cut by a length limit: no file could take it
            data = json.loads(json.dumps(data, ensure_ascii=False).encode("utf-16", "surrogatepass").decode("utf-16", "replace"))
        return data

    def _public_get(self, path: str, logged_in: bool) -> bool:
        if path in STATIC:
            name, ctype = STATIC[path]
            body = _static(name)
            tag = f'W/"{hashlib.sha256(body).hexdigest()[:16]}"'
            keep = {"ETag": tag, "Cache-Control": "no-cache"}      # asked each time, sent only when changed: every open of the app loaded all of it
            if self.headers.get("If-None-Match") == tag:
                self._headers(304, ctype, None, keep)
            else:
                self._send(200, body, ctype, keep)
        elif path == "/":
            self._page(logged_in)
        elif path == "/terminal" and logged_in:
            page = _static("terminal.html").replace(b"{{CSRF}}", self.auth.csrf_token.encode())
            self._send(200, page, "text/html; charset=utf-8", csp=TERMINAL_CSP)
        elif path.startswith("/play/"):
            parts = _get_parts(path)
            if len(parts) < 4 or not self.auth.play_ok(parts[1], parts[2]):
                raise GatewayError("not found", 404)
            self._file(*self.gw.game_file(parts[1], "/".join(parts[3:])), csp=GAME_CSP,
                       extra={"Access-Control-Allow-Origin": "*"})
        else:
            return False
        return True

    def _page(self, logged_in: bool) -> None:
        if not logged_in:
            msg = b"Check your token or scan a new code." if "bad=1" in self.query else b""
            page = _static("login.html").replace(b"{{MSG}}", msg)
            self._send(200, page, "text/html; charset=utf-8")
            return
        page = (_static("app.html").replace(b"{{CSRF}}", self.auth.csrf_token.encode())
                .replace(b"{{VERSION}}", APP_VERSION.encode()))
        # Renew the cookie on each app load.
        self._send(200, page, "text/html; charset=utf-8", {"Set-Cookie": self.auth.set_cookie()})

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

    def _login(self, raw: bytes):
        client = self.client_address[0]
        if not self.auth.login_allowed(client):
            return self._err(429, "too many attempts; wait a minute")
        form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"))
        ok = (pair.redeem(self.gw.project.home, form["pair"][0]) if "pair" in form
              else self.auth.token_ok((form.get("token") or [""])[0]))
        if ok:
            return self._redirect("/", {"Set-Cookie": self.auth.set_cookie()})
        self.auth.login_failed(client)
        return self._redirect("/?bad=1")

    def _pair(self) -> dict:
        if not self.gw.pair_url:
            raise GatewayError(pair.LOCAL_ONLY)
        _, rows = pair.invite(self.gw.project.home, self.gw.pair_url)
        return {"rows": rows}

    def _state(self) -> dict:
        return {"models": self.gw.models(), "modes": ["chat", "agent"], "sessions": self.gw.sessions(),
                "approval_timeout": self.gw.approval_timeout}

    def _studio(self) -> dict:
        state = self.gw.studio_jobs()
        # Copy game records so capabilities stay out of the stored jobs.
        state["jobs"] = [
            {**job, "play": f"/play/{job['id']}/{self.auth.play_key(job['id'])}/index.html"}
            if job.get("kind") == "game" else job for job in state["jobs"]
        ]
        return state

    def _agent_file(self, name: str) -> dict:
        rel = (urllib.parse.parse_qs(self.query).get("path") or [""])[0]
        return self.gw.agent_file(name, rel)

    def _session_media(self, sid: str, *parts: str) -> None:
        self._file(*self.gw.media_file(sid, urllib.parse.unquote("/".join(parts))))

    def _create(self) -> dict:
        if not isinstance(self.data.get("model") or "", str) or not isinstance(self.data.get("mode") or "", str):
            raise GatewayError("model and mode are text")
        live = self.gw.create(self.data.get("model"), self.data.get("mode"),
                              **{k: self.data[k] for k in cloud_chat.FIELDS if k in self.data})
        return self.gw.describe(live)

    def _message(self, sid: str) -> dict:
        live = self.gw.get(sid)
        return self.gw.send(live, self._text("text"), images=self._images(MAX_IMAGES), voice=self.data.get("voice") is True)

    def _mode(self, sid: str) -> dict:
        live = self.gw.get(sid)
        self.gw.set_mode(live, self._text("mode"))
        return self.gw.describe(live)

    def _bypass(self, sid: str) -> dict:
        live = self.gw.get(sid)
        self.gw.set_bypass(live, self.data.get("on") is True)
        return {"bypass": self.gw.describe(live)["bypass"]}

    def _model(self, sid: str) -> dict:
        live = self.gw.get(sid)
        self.gw.set_model(live, self._text("model"))
        return self.gw.describe(live)

    def _text(self, field: str) -> str:
        return str(self.data.get(field) or "")

    def _images(self, limit: int) -> list[str]:
        images = self.data.get("images") or []
        if not isinstance(images, list) or len(images) > limit or not all(
                isinstance(i, str) and B64_RE.fullmatch(i) for i in images):
            raise GatewayError(f"images: up to {limit} base64 JPEG/PNG strings")
        return images

    def _terminal(self) -> dict:
        after = (urllib.parse.parse_qs(self.query).get("after") or ["0"])[0]
        return self.gw.terminal_output(int(after) if after.isdigit() else 0)

    def _terminal_open(self) -> dict:
        cols, rows = self.data.get("cols"), self.data.get("rows")
        if type(cols) is not int or type(rows) is not int:
            raise GatewayError("cols and rows must be numbers")
        return self.gw.terminal_open(cols, rows)

    def _studio_action(self, action: Callable[[dict], dict], limit: int = 3) -> dict:
        self._images(limit)
        return action(self.data)

    # ── responses ────────────────────────────────────────────────────────
    def _headers(self, status: int, ctype: str, length: int | None, extra: dict | None = None, csp: str = CSP):
        self.answered = True
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        extra = {"Cache-Control": "no-store", **(extra or {})}
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", csp)
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None, csp: str = CSP):
        if len(body) > 1400 and ctype.startswith(("text/", "application/json")) and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body, extra = gzip.compress(body, 5), {**(extra or {}), "Content-Encoding": "gzip"}      # the page is 181 KB, 52 packed: it came anew each time over the phone's connection
        self._headers(status, ctype, len(body), extra, csp)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj, extra: dict | None = None):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                   {"X-App-Version": APP_VERSION, **(extra or {})})

    def _err(self, status: int, msg: str):
        self._json(status, {"error": msg})

    def _redirect(self, to: str, extra: dict | None = None):
        self._headers(303, "text/plain", 0, dict(extra or {}, Location=to))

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
            self._headers(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
            return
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
            while not self.stopping.is_set():
                evs = live.wait_events(after, SSE_KEEPALIVE)
                if not evs:
                    self.wfile.write(b": keepalive\n\n")
                for e in evs:
                    self.wfile.write(f"id: {e['id']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n".encode())
                    after = e["id"] + 1
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


# Handlers receive the request and captured segments in path order.
# They return a JSON object or stream a response themselves.
_Endpoint = Callable[..., dict | None]
ROUTES: dict[tuple[str, str], _Endpoint] = {
    ("GET", "/api/state"): _Handler._state,
    ("GET", "/api/terminal"): _Handler._terminal,
    ("POST", "/api/terminal"): _Handler._terminal_open,
    ("POST", "/api/terminal/input"): lambda r: r.gw.terminal_input(r._text("text")),
    ("POST", "/api/terminal/stop"): lambda r: r.gw.terminal_stop(),
    ("GET", "/api/contacts"): lambda r: r.gw.contacts(),
    ("POST", "/api/teach"): lambda r: r.gw.teach(r.data.get("on") is True),
    ("GET", "/api/system"): lambda r: r.gw.system_status(),
    ("POST", "/api/pair"): _Handler._pair,
    ("POST", "/api/connect/huggingface"): lambda r: r.gw.connect_huggingface(r.data),
    ("GET", "/api/rules"): lambda r: r.gw.rules(),
    ("POST", "/api/rules"): lambda r: r.gw.rules(r.data),
    ("POST", "/api/gpu/pause"): lambda r: r.gw.pause_gpu(r.data.get("on") is True),
    ("GET", "/api/media"): lambda r: r.gw.all_media(),
    ("GET", "/api/digest"): lambda r: r.gw.digest(),
    ("GET", "/api/agents"): lambda r: r.gw.agent_list(),
    ("GET", "/api/agents/<name>"): lambda r, name: r.gw.agent_detail(name),
    ("GET", "/api/agents/<name>/live"): lambda r, name: r.gw.agent_live(name),
    ("GET", "/api/agents/<name>/file"): _Handler._agent_file,
    ("GET", "/api/agents/<name>/media/<file>"): lambda r, name, file: r._file(*r.gw.agent_media(name, file)),
    ("POST", "/api/agents"): lambda r: r.gw.save_agent(r.data),
    ("POST", "/api/agents/draft"): lambda r: r.gw.draft_agent(r._text("text")),
    ("POST", "/api/agents/<name>/delete"): lambda r, name: r.gw.delete_agent(name),
    ("POST", "/api/agents/<name>/run"): lambda r, name: r.gw.run_now(urllib.parse.unquote(name), exact=r.data.get("exact") is True),
    ("POST", "/api/agents/<name>/file"): lambda r, name: r.gw.save_agent_file(name, r._text("path"), r._text("text")),
    ("GET", "/api/rooms/<name>"): lambda r, name: r.gw.room(name),
    ("POST", "/api/rooms/<name>"): lambda r, name: r.gw.room(name, r._text("text")),
    ("POST", "/api/agents/<name>/message"): lambda r, name: r.gw.message_agent(name, r.data),
    ("GET", "/api/messages"): lambda r: r.gw.messages(),
    ("POST", "/api/messages/<id>"): lambda r, mid: r.gw.answer_message(mid, r.data),
    ("GET", "/api/board"): lambda r: r.gw.board(),
    ("POST", "/api/board"): lambda r: r.gw.board_add(r.data),
    ("POST", "/api/board/<id>"): lambda r, tid: r.gw.board_reopen(tid, r.data),
    ("POST", "/api/hear"): lambda r: r.gw.hear(r._text("audio")),
    ("POST", "/api/gesture"): lambda r: r.gw.gesture_call(r.data),
    ("GET", "/api/gesture/voice/<key>"): lambda r, key: r._file(*r.gw.gesture_voice(key)),
    ("GET", "/api/words"): lambda r: r.gw.words(urllib.parse.parse_qs(r.query).get("q", [""])[0]),
    ("GET", "/book/<file>"): lambda r, name: r._file(*r.gw.word_picture(name)),
    ("GET", "/api/studio"): _Handler._studio,
    ("POST", "/api/studio/draft"): lambda r: r._studio_action(r.gw.studio_draft),
    ("POST", "/api/studio/make"): lambda r: r._studio_action(r.gw.studio_make),
    ("POST", "/api/studio/make3d"): lambda r: r._studio_action(r.gw.studio_make3d),
    ("POST", "/api/studio/train"): lambda r: r._studio_action(r.gw.studio_train, 30),
    ("POST", "/api/studio/again"): lambda r: r._studio_action(r.gw.studio_again),
    ("POST", "/api/studio/film"): lambda r: r._studio_action(r.gw.studio_film),
    ("POST", "/api/studio/reel"): lambda r: r._studio_action(r.gw.studio_reel),
    ("POST", "/api/studio/clip"): lambda r: r._studio_action(r.gw.studio_clip),
    ("POST", "/api/studio/plan"): lambda r: r._studio_action(r.gw.studio_plan),
    ("POST", "/api/studio/brief"): lambda r: r._studio_action(r.gw.studio_brief),
    ("POST", "/api/studio/quick"): lambda r: r._studio_action(r.gw.studio_quick),
    ("POST", "/api/studio/posted"): lambda r: r._studio_action(r.gw.studio_posted),
    ("GET", "/api/sessions/<id>"): lambda r, sid: r.gw.describe(r.gw.get(sid)),
    ("GET", "/api/sessions/<id>/events"): lambda r, sid: r._sse(r.gw.get(sid), r.query),
    ("GET", "/api/sessions/<id>/media/<dir>/<file...>"): _Handler._session_media,
    ("POST", "/api/sessions"): _Handler._create,
    ("GET", "/api/apps"): lambda r: cloud_chat.apps(r.gw),
    ("POST", "/api/apps"): lambda r: cloud_chat.apps(r.gw, r.data or {"id": None}),
    ("GET", "/api/projects"): lambda r: cloud_chat.projects(r.gw),
    ("GET", "/api/tasks"): lambda r: cloud_chat.tasks(r.gw, urllib.parse.parse_qs(r.query).get("path", [""])[0]),
    ("GET", "/api/folders"): lambda r: cloud_chat.folders(r.gw, urllib.parse.parse_qs(r.query).get("path", [""])[0]),
    ("GET", "/api/sessions/<id>/changes"): lambda r, sid: cloud_chat.action(r.gw, sid, "changes"),
    ("GET", "/api/sessions/<id>/feedback"): lambda r, sid: cloud_chat.action(r.gw, sid, "feedback"),
    **{("POST", f"/api/sessions/<id>/{name}"): (lambda r, sid, key=name: cloud_chat.action(r.gw, sid, key, r.data))
       for name in ("keep", "drop", "stop", "see", "hide", "permission", "brain", "pair", "commit", "pr", "repeat")},
    ("POST", "/api/sessions/<id>/send"): _Handler._message,
    ("POST", "/api/sessions/<id>/mode"): _Handler._mode,
    ("POST", "/api/sessions/<id>/bypass"): _Handler._bypass,
    ("POST", "/api/sessions/<id>/model"): _Handler._model,
    ("POST", "/api/sessions/<id>/rewind"): lambda r, sid: r.gw.rewind(r.gw.get(sid), r.data),
    ("POST", "/api/sessions/<id>/delete"): lambda r, sid: r.gw.delete_session(sid),
    ("POST", "/api/approvals/<id>"): lambda r, aid: r.gw.resolve(aid, r.data.get("approve") is True, str(r.data.get("words") or ""), r.data.get("always") is True),
}

_EXACT = {key: handle for key, handle in ROUTES.items() if "<" not in key[1]}
_DYNAMIC = [(method, path.strip("/").split("/"), handle)
            for (method, path), handle in ROUTES.items() if "<" in path]


def _get_parts(path: str) -> list[str]:
    # Split before decoding so an encoded slash stays inside its segment.
    return [urllib.parse.unquote(p) for p in path.strip("/").split("/")]


def _match(pattern: list[str], parts: list[str]) -> list[str] | None:
    """<name> takes one segment. A final <name...> takes one or more."""
    if len(parts) < len(pattern) or (len(parts) > len(pattern) and not pattern[-1].endswith("...>")):
        return None
    args = []
    for token, value in zip(pattern, parts):
        if token.startswith("<"):
            args.append(value)
        elif token != value:
            return None
    return args + parts[len(pattern):]


def _resolve(method: str, path: str) -> tuple[_Endpoint, list[str]]:
    # POST historically accepts trailing slashes and passes IDs through verbatim.
    if method == "POST":
        path = "/" + path.strip("/")
    if (method, path) in _EXACT:
        return _EXACT[method, path], []
    parts = _get_parts(path) if method == "GET" else path.strip("/").split("/")
    for verb, pattern, handle in _DYNAMIC:
        if verb == method:
            args = _match(pattern, parts)
            if args is not None:
                return handle, args
    raise GatewayError("not found", 404)


def make_handler(gw: Gateway, auth: Auth, stopping: threading.Event) -> partial[_Handler]:
    """Bind one gateway's dependencies without sharing state between servers."""
    return partial(_Handler, gw=gw, auth=auth, stopping=stopping)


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
    gw.pair_url = pair.address(binds, port)
    return servers


def load_everything() -> None:
    """Import every harness module now. Many are imported on first use, and in a process that runs for days
    that would mix files changed on disk since the start with the older ones already in memory."""
    import harness
    for m in pkgutil.walk_packages(harness.__path__, "harness."):
        if not m.name.endswith("__main__"):
            with contextlib.suppress(ImportError):       # an optional dependency (torch) that is not installed
                importlib.import_module(m.name)


def serve(project, port: int, binds: list[str], host_names: list[str], *, out=print, scheduler=None, ready=None) -> int:
    from .security import allowed_hosts, load_or_create_token
    load_everything()
    token, _ = load_or_create_token(project.gateway_token_path)
    auth = Auth(token, allowed_hosts(binds, port, host_names))
    gw = Gateway(project, scheduler=scheduler)
    stopping = threading.Event()
    servers = build_servers(gw, auth, binds, port, stopping)
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True, name=f"gw-{s.server_address[0]}").start()
    threading.Thread(target=gw.sessions, daemon=True, name="warm").start()      # reads every chat once: with 400 of them the first look at the app took a second
    try:
        with pair.listening(project.home, binds, port):
            out(f"vaultone gateway listening on: {', '.join(f'{b}:{port}' for b in binds)}")
            from .telegram import start as start_telegram
            start_telegram(gw, out)
            for h in sorted(auth.hosts):
                out(f"  open  http://{h}/")
            out("Run vaultone pair in another window to connect a phone." if gw.pair_url else pair.LOCAL_ONLY)
            out(f"token: {project.gateway_token_path}  (vaultone serve --show-token to print it)")
            if ready:
                ready()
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
