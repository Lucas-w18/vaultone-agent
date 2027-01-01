"""A real (headless Chromium) browser for agents: pages that need JavaScript,
clicking, typing, forms.

    browse(url)                 open a page and read it; no url = read the current page again
    browser_act(action, ...)    click <ref> | type <ref> <text> [submit] | press <key> | back

Every read returns the page text plus a numbered list of the things you can
click or type into; `ref` is that number.

Safety, same as web_fetch:
- only the public web: Chromium has one way out, the Door below, which looks a
  name up, checks the address and connects to exactly that address. Pages,
  pictures, redirects and WebSockets all pass it, so a page cannot reach your
  PC, router or tailnet. (Checking each request inside Playwright missed
  redirects: a public page that answered 302 opened one at home, 12-27);
- a fresh profile per session: no cookies, logins or history of yours;
- no downloads; page text is marked UNTRUSTED.

Needs `pip install playwright` and `playwright install chromium`; without them
the tools are simply not offered (see available()).

Playwright's sync API is bound to the thread that started it, and gateway turns
run on different threads, so each Browser owns one worker thread and every
action is queued to it. The browser closes itself after IDLE seconds unused.
"""
from __future__ import annotations

import contextlib
import select
import socket
import socketserver
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import web

IDLE = 600
ACTION_TIMEOUT = 90
NAV_TIMEOUT_MS = 30_000
CLICK_TIMEOUT_MS = 10_000
MAX_TEXT = 12_000
MAX_ELEMENTS = 150
ACTIONS = ("click", "type", "press", "back")

_SNAPSHOT_JS = """(max) => {
  document.querySelectorAll('[data-vo-ref]').forEach(e => e.removeAttribute('data-vo-ref'));
  const sel = 'a[href],button,input,select,textarea,[role=button],[role=link],[role=tab],[contenteditable=true]';
  const out = []; let n = 0;
  for (const e of document.querySelectorAll(sel)) {
    const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    if (!r.width || !r.height || st.visibility === 'hidden' || st.display === 'none' || e.type === 'hidden') continue;
    n++; e.setAttribute('data-vo-ref', String(n));
    const tag = e.tagName.toLowerCase();
    const kind = tag === 'input' ? 'input[' + (e.type || 'text') + ']' : tag;
    const val = (tag === 'input' && e.type === 'password') ? '' : (e.value || '');
    const label = (e.innerText || e.getAttribute('aria-label') || e.placeholder || val || e.title || e.name || '')
      .trim().replace(/\\s+/g, ' ').slice(0, 80);
    let line = '[' + n + '] ' + kind + ' ' + label;
    if (tag === 'a') {
      line += ' -> ' + (e.getAttribute('href') || '').slice(0, 100);
      const im = e.querySelector('img'), src = im && (im.currentSrc || im.src);
      if (src && src.startsWith('http')) line += ' [img ' + src.slice(0, 180) + ']';   // product photos for make_ad
    }
    out.push(line);
    if (n >= max) break;
  }
  return {title: document.title, url: location.href, text: document.body ? document.body.innerText : '', els: out};
}"""


def available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except ImportError:
        return False


class _Door(socketserver.BaseRequestHandler):
    """One connection of the browser: SOCKS5, connect only, names looked up and checked here."""

    def _read(self, n: int) -> bytes:
        got = b""
        while len(got) < n:
            more = self.request.recv(n - len(got))
            if not more:
                raise ConnectionError("the browser hung up")
            got += more
        return got

    def handle(self):
        with contextlib.suppress(OSError):
            self.request.settimeout(30)
            self._read(self._read(2)[1])
            self.request.sendall(b"\x05\x00")
            _, command, _, kind = self._read(4)
            host = (self._read(self._read(1)[0]).decode("ascii", "replace") if kind == 3
                    else socket.inet_ntop(socket.AF_INET6 if kind == 4 else socket.AF_INET, self._read(16 if kind == 4 else 4)))
            port = struct.unpack("!H", self._read(2))[0]
            try:
                if command != 1:
                    raise web.WebRefused("only connections out")
                out = socket.create_connection((self.server.check(f"http://{f'[{host}]' if ':' in host else host}:{port}/"), port), timeout=15)
            except (web.WebRefused, OSError, ValueError):
                self.request.sendall(b"\x05\x02\x00\x01" + bytes(6))
                return
            with out:
                self.request.sendall(b"\x05\x00\x00\x01" + bytes(6))
                ends = {self.request: out, out: self.request}
                for s in ends:
                    s.settimeout(60)
                while True:
                    for s in select.select(list(ends), [], [], IDLE)[0] or [None]:
                        data = s.recv(65536) if s else b""
                        if not data:
                            return
                        ends[s].sendall(data)


class _Doors(socketserver.ThreadingTCPServer):
    daemon_threads = True


class Browser:
    def __init__(self, idle: float = IDLE, headless: bool = True, check=None):
        self.idle, self.headless = idle, headless
        self._check = check or web.address           # the address to connect to, or WebRefused; tests pass a looser one for a local page
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")
        self._pw = self._browser = self._page = None
        self._door = None
        self._last = time.monotonic()
        self._timer: threading.Timer | None = None

    # ── public: called from any thread ───────────────────────────────────────
    def browse(self, url: str | None = None) -> str:
        return self._submit(self._browse, url)

    def act(self, action: str, ref: int | None = None, text: str | None = None,
            key: str | None = None, submit: bool = False) -> str:
        return self._submit(self._act, action, ref, text, key, submit)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._pool.submit(self._close).result(timeout=30)

    # ── worker thread ────────────────────────────────────────────────────────
    def _submit(self, fn, *args) -> str:
        self._last = time.monotonic()
        try:
            action = self._pool.submit(fn, *args)
            try:
                out = action.result(timeout=ACTION_TIMEOUT)
            except TimeoutError:
                action.cancel()  # A click still waiting behind a stuck page must not run after a retry.
                raise
        except web.WebRefused as e:
            out = f"error: {e}"
        except Exception as e:
            out = f"error: browser: {type(e).__name__}: {str(e).splitlines()[0][:300] if str(e) else ''}"
            if self._page is None or "crashed" in str(e) or "has been closed" in str(e):
                self._pool.submit(self._close)               # it didn't start, or died: kept, it failed every later call too
        self._last = time.monotonic()
        self._arm_idle()
        return out

    def _arm_idle(self):
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(self.idle + 1, self._idle_check)
        self._timer.daemon = True
        self._timer.start()

    def _idle_check(self):
        if time.monotonic() - self._last >= self.idle:
            self._pool.submit(self._close)

    def _ensure(self):
        if self._page is not None:
            return self._page
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._door = _Doors(("127.0.0.1", 0), _Door)
        self._door.check = self._check
        threading.Thread(target=self._door.serve_forever, daemon=True, name="browser-door").start()
        self._browser = self._pw.chromium.launch(      # "<-loopback>": Chromium goes around a proxy for this PC; WebRTC goes around it with UDP
            headless=self.headless, proxy={"server": f"socks5://127.0.0.1:{self._door.server_address[1]}", "bypass": "<-loopback>"},
            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
        ctx = self._browser.new_context(accept_downloads=False, service_workers="block",
                                        viewport={"width": 1280, "height": 900})
        self._page = ctx.new_page()
        return self._page

    def _browse(self, url):
        page = self._ensure()
        if url:
            self._check(url)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
            except Exception as e:
                # Chromium shows its error page for a dead link a moment later, and that stopped the good page asked for next (2027-01-01).
                if "net::ERR_" in str(e) and "ERR_ABORTED" not in str(e):
                    with contextlib.suppress(Exception):
                        page.wait_for_url("chrome-error://**", wait_until="commit", timeout=3000)
                raise
            self._settle(page)
        elif page.url in ("", "about:blank"):
            return "error: no page open yet: call browse with a url first"
        return self._snapshot(page)

    def _act(self, action, ref, text, key, submit):
        page = self._ensure()
        if page.url in ("", "about:blank") and action != "back":
            return "error: no page open yet: call browse with a url first"
        sel = f'[data-vo-ref="{int(ref)}"]' if ref is not None else None
        if action == "click":
            if sel is None:
                return "error: click needs ref (a number from the element list)"
            page.click(sel, timeout=CLICK_TIMEOUT_MS)
        elif action == "type":
            if sel is None or text is None:
                return "error: type needs ref and text"
            page.fill(sel, text, timeout=CLICK_TIMEOUT_MS)
            if submit:
                page.press(sel, "Enter")
        elif action == "press":
            if not key:
                return "error: press needs key (e.g. Enter, Escape, PageDown)"
            page.keyboard.press(key)
        elif action == "back":
            page.go_back(wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        else:
            return f"error: action must be one of {', '.join(ACTIONS)}"
        self._settle(page)
        return self._snapshot(page)

    @staticmethod
    def _settle(page):
        with contextlib.suppress(Exception):
            page.wait_for_load_state("networkidle", timeout=4000)

    def _snapshot(self, page) -> str:
        d = page.evaluate(_SNAPSHOT_JS, MAX_ELEMENTS)
        text = " ".join((d.get("text") or "").split(" "))
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + f"\n[... page text cut at {MAX_TEXT} characters]"
        els = d.get("els") or []
        return (web.UNTRUSTED.format(url=d.get("url", "")) + f"Title: {d.get('title', '')}\nURL: {d.get('url', '')}\n\n"
                + text + "\n\nInteractive elements (use the number as ref in browser_act):\n"
                + ("\n".join(els) if els else "(none)"))

    def _close(self):
        for obj, how in ((self._browser, "close"), (self._pw, "stop")):
            try:
                if obj is not None:
                    getattr(obj, how)()
            except Exception:
                pass
        if self._door is not None:
            self._door.shutdown()
            self._door.server_close()
        self._pw = self._browser = self._page = self._door = None
