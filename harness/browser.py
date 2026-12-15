"""A real (headless Chromium) browser for agents: pages that need JavaScript,
clicking, typing, forms.

    browse(url)                 open a page and read it; no url = read the current page again
    browser_act(action, ...)    click <ref> | type <ref> <text> [submit] | press <key> | back

Every read returns the page text plus a numbered list of the things you can
click or type into; `ref` is that number.

Safety, same as web_fetch:
- only the public web: every request the page makes, WebSockets included (not
  just the first URL), goes through web.check_url, so a page cannot reach your
  PC, router or tailnet. Chromium looks names up itself, so a site that changes
  its DNS answer between the check and the load (DNS rebinding) is the gap
  left; web_fetch closes it, the browser cannot;
- a fresh profile per session: no cookies, logins or history of yours;
- no downloads; page text is marked UNTRUSTED.

Needs `pip install playwright` and `playwright install chromium`; without them
the tools are simply not offered (see available()).

Playwright's sync API is bound to the thread that started it, and gateway turns
run on different threads, so each Browser owns one worker thread and every
action is queued to it. The browser closes itself after IDLE seconds unused.
"""
from __future__ import annotations

import threading
import time
import urllib.parse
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


class Browser:
    def __init__(self, idle: float = IDLE, headless: bool = True, check=None):
        self.idle, self.headless = idle, headless
        self._check = check or web.check_url         # tests pass a looser one for a local page
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")
        self._pw = self._browser = self._page = None
        self._hosts: dict[str, bool] = {}
        self._last = time.monotonic()
        self._timer: threading.Timer | None = None

    # ── public: called from any thread ───────────────────────────────────────
    def browse(self, url: str | None = None) -> str:
        return self._submit(self._browse, url)

    def act(self, action: str, ref: int | None = None, text: str | None = None,
            key: str | None = None, submit: bool = False) -> str:
        return self._submit(self._act, action, ref, text, key, submit)

    def close(self) -> None:
        try:
            self._pool.submit(self._close).result(timeout=30)
        except Exception:
            pass

    # ── worker thread ────────────────────────────────────────────────────────
    def _submit(self, fn, *args) -> str:
        self._last = time.monotonic()
        try:
            out = self._pool.submit(fn, *args).result(timeout=ACTION_TIMEOUT)
        except web.WebRefused as e:
            out = f"error: {e}"
        except Exception as e:
            out = f"error: browser: {type(e).__name__}: {str(e).splitlines()[0][:300] if str(e) else ''}"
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
        self._browser = self._pw.chromium.launch(headless=self.headless)
        ctx = self._browser.new_context(accept_downloads=False, service_workers="block",
                                        viewport={"width": 1280, "height": 900})
        ctx.route("**/*", self._route)
        ctx.route_web_socket("**/*", self._route_ws)  # route() does not see WebSockets
        self._page = ctx.new_page()
        return self._page

    def _allowed(self, url: str) -> bool:
        u = urllib.parse.urlsplit(url)
        if u.scheme in ("data", "blob", "about"):
            return True
        if u.scheme not in ("http", "https") or not u.hostname:
            return False
        host = u.hostname.lower()
        if host not in self._hosts:
            try:
                self._check(url)
                self._hosts[host] = True
            except web.WebRefused:
                self._hosts[host] = False
        return self._hosts[host]

    def _route(self, route):
        if self._allowed(route.request.url):
            route.continue_()
        else:
            route.abort("blockedbyclient")

    def _route_ws(self, ws):
        u = urllib.parse.urlsplit(ws.url)
        if u.scheme in ("ws", "wss") and self._allowed(u._replace(scheme="https" if u.scheme == "wss" else "http")
                                                         .geturl()):
            ws.connect_to_server()
        else:
            ws.close(code=1008, reason="blocked: only the public web")

    def _browse(self, url):
        page = self._ensure()
        if url:
            self._check(url)
            page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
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
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            pass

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
        self._pw = self._browser = self._page = None
