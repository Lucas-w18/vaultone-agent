"""Offline pairing contracts. Decode the printed symbol independently of the encoder."""
import hashlib
import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPResponse
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from harness import cli, setup
from harness.gateway import pair, qr, security, server
from tests.test_gateway import project  # noqa: F401

URL = "http://100.64.0.7:9201/"


def decode(rows):
    n = len(rows)
    data, ecc = {29: (55, 15), 33: (80, 20), 37: (108, 26)}[n]
    for x, y in ((0, 0), (n-7, 0), (0, n-7)):
        assert [row[x:x+7] for row in rows[y:y+7]] == [
            list(map(int, line)) for line in ("1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111")]
    assert [row[n-9:n-4] for row in rows[n-9:n-4]] == [
        list(map(int, line)) for line in ("11111", "10001", "10101", "10001", "11111")]
    for i in range(8, n-8):
        assert rows[6][i] == rows[i][6] == int(i % 2 == 0)
    # Read the second format copy against the eight standard L format words.
    field = [rows[y][8] for y in range(n-1, n-8, -1)] + rows[8][-8:]
    assert field == [rows[8][x] for x in range(9) if x != 6] + [rows[y][8] for y in reversed(range(8)) if y != 6]
    mask = [0x77C4, 0x72F3, 0x7DAA, 0x789D, 0x662F, 0x6318, 0x6C41, 0x6976].index(
        int("".join(map(str, field)), 2))
    assert rows[n-8][8]
    bits = []
    columns = [x for x in reversed(range(n)) if x != 6]
    for i, right in enumerate(columns[::2]):
        for j in range(n):
            y = j if i % 2 else n-1-j
            for x in [right, right-1]:
                if y == 6 or (x < 9 and (y < 9 or y >= n-8)) or (x >= n-8 and y < 9):
                    continue
                if n-9 <= x <= n-5 and n-9 <= y <= n-5:
                    continue
                p = x*y
                flip = [(x+y) % 2 == 0, not y % 2, not x % 3, not (x+y) % 3,
                        not (y//2 + x//3) % 2, not p % 6, p % 6 in (0, 1, 2),
                        (p % 3 + x + y) % 2 == 0][mask]
                bits.append(str(rows[y][x] ^ flip))
    stream = "".join(bits)
    assert stream[-7:] == "0000000"
    words = int(stream[:-7], 2).to_bytes(data+ecc)
    # Every syndrome must vanish. Multiply by successive powers of two by shifting.
    for power in range(ecc):
        value = 0
        for word in words:
            for _ in range(power):
                value = (value << 1) ^ (285 if value >= 128 else 0)
            value ^= word
        assert value == 0
    assert stream[:4] == "0100"
    length = int(stream[4:12], 2)
    return int(stream[12:12+8*length], 2).to_bytes(length).decode(), mask


@pytest.mark.parametrize("length,width", [(53, 29), (54, 33), (78, 33), (79, 37), (106, 37)])
def test_qr_capacity(length, width):
    text = URL.ljust(length, "x")
    rows = qr.matrix(text)
    assert len(rows) == width and decode(rows)[0] == text


def test_mask_varies_with_payload():
    assert len({decode(qr.matrix(URL + str(i)*32))[1] for i in range(8)}) > 1


def test_pair_uses_running_port_and_terminal_decodes(tmp_path, capsys):
    with pair.listening(tmp_path, ["127.0.0.1", "100.64.0.7"], 9201):
        assert cli.main(["--home", str(tmp_path), "pair"]) == 0
    *lines, link = capsys.readouterr().out.splitlines()
    assert link.startswith(URL + "#pair=")
    pixels = []
    for line in lines:
        if line.startswith("\033"):
            colors = re.fullmatch(r"\033\[30;107m(.*)\033\[0m", line)[1]
            pixels.extend([[" ▄▀█".index(c) >> shift & 1 for c in colors] for shift in (1, 0)])
    assert all(not any(row) for row in pixels[:4] + pixels[-5:])
    assert all(not any(row[:4] + row[-4:]) for row in pixels)
    assert decode([row[4:-4] for row in pixels[4:-5]])[0] == link
    assert pair.redeem(tmp_path, link.split("=")[1])


def test_running_loopback_overrides_installed_tailscale(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(security, "tailscale_info", lambda: ("100.64.0.7", None))
    with pair.listening(tmp_path, ["::1"], 9999):
        assert cli.cmd_pair(SimpleNamespace(home=str(tmp_path))) == 1
    message = capsys.readouterr().out
    assert "Tailscale" in message and "#pair=" not in message
    assert pair.show(tmp_path, lambda s: None) == URL.replace("9201", "8765")


def test_ipv6_link():
    assert pair.address(["fd7a:115c:a1e0::7"], 9000) == "http://[fd7a:115c:a1e0::7]:9000/"


def test_serve_announces_actual_binds_before_inviting(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from harness.gateway import telegram
    project = SimpleNamespace(home=tmp_path, gateway_token_path=str(tmp_path / "gateway_token"))
    gw = Mock()
    monkeypatch.setattr(server, "load_everything", lambda: None)
    monkeypatch.setattr(server, "Gateway", lambda *a, **kw: gw)
    monkeypatch.setattr(server, "_Server", lambda addr, handler: Mock(server_address=addr))
    monkeypatch.setattr(telegram, "start", lambda *a: None)
    monkeypatch.setattr(security, "load_or_create_token", lambda path: ("example" * 6, False))
    seen = []

    def output(_):
        seen.append(pair._running(tmp_path))
        raise KeyboardInterrupt

    server.serve(project, 9201, ["127.0.0.1", "100.64.0.7"], [], out=output)
    assert seen == [URL] and gw.pair_url == URL
    assert pair._running(tmp_path) is None


def issue(home):
    return pair.invite(home, URL)[0].split("=")[1]


def test_first_start_does_not_log_login_secret(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from harness.gateway import telegram
    project = SimpleNamespace(home=tmp_path, gateway_token_path=str(tmp_path / "gateway_token"))
    monkeypatch.setattr(server, "load_everything", lambda: None)
    monkeypatch.setattr(server, "Gateway", Mock())
    monkeypatch.setattr(server, "_Server", lambda addr, handler: Mock(server_address=addr))
    monkeypatch.setattr(telegram, "start", lambda *a: None)
    monkeypatch.setattr(security, "load_or_create_token", lambda path: ("placeholder" * 4, True))
    lines = []

    def stop():
        raise KeyboardInterrupt
    server.serve(project, 9201, ["127.0.0.1"], [], out=lines.append, ready=stop)
    assert "placeholder" not in str(lines) and "--show-token" in str(lines)


def test_private_hash_only(project, monkeypatch):
    sizes = []
    random = pair.secrets.token_urlsafe
    monkeypatch.setattr(pair.secrets, "token_urlsafe", lambda n: sizes.append(n) or random(n))
    code = issue(project.home)
    assert sizes[0] >= 16
    path = Path(project.home, "gateway_token.pair", "code")
    assert path.read_text().split()[1:] == [hashlib.sha256(code.encode()).hexdigest()]
    assert all(code.encode() not in f.read_bytes() for f in path.parent.iterdir())
    assert project.gate(everywhere=True).decide("read_file", {"path": str(path)}).decision == "never"


def test_replacement(tmp_path):
    old, new = issue(tmp_path), issue(tmp_path)
    assert not pair.redeem(tmp_path, old)
    assert pair.redeem(tmp_path, new)


def test_simultaneous_scans(tmp_path):
    code = issue(tmp_path)
    start = threading.Barrier(2)

    def scan(_):
        start.wait()
        return pair.redeem(tmp_path, code)

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(scan, range(2))) == 1


@pytest.fixture
def post(tmp_path):
    host = URL.split("/")[2]
    auth = security.Auth("example" * 6, {host})
    gw = SimpleNamespace(project=SimpleNamespace(home=tmp_path), pair_url=URL)
    handle = server.make_handler(gw, auth, threading.Event())

    def request(path="/login", *, cookie=True, csrf=True, **fields):
        body = urlencode(fields) if path == "/login" else "{}"
        headers = {"Host": request.host, "Origin": request.origin, "Content-Length": len(body),
                   "Content-Type": "application/json" if path != "/login" else "application/x-www-form-urlencoded"}
        if cookie and path != "/login":
            headers["Cookie"] = auth.set_cookie()
        if csrf and path != "/login":
            headers["X-CSRF-Token"] = auth.csrf_token
        raw = f"POST {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
        output = io.BytesIO()
        sock = SimpleNamespace(makefile=lambda *a: io.BytesIO((raw + "\r\n" + body).encode()), sendall=output.write)
        handle(sock, ("test", 1234), None)
        response = HTTPResponse(SimpleNamespace(makefile=lambda *a: io.BytesIO(output.getvalue())))
        response.begin()
        return response

    request.host, request.origin, request.gw = host, URL.rstrip("/"), gw
    return request


def test_system_qr_signs_in_once_like_token(post):
    r = post("/api/pair")
    assert r.status == 200 and r.getheader("Cache-Control") == "no-store"
    link, _ = decode(json.load(r)["rows"])
    assert link.startswith(URL + "#pair=")
    code = link.split("=")[1]
    login = post(pair=code)
    assert login.status == 303 and login.getheader("Location") == "/"
    cookie = login.getheader("Set-Cookie")
    assert cookie and cookie == post(token="example" * 6).getheader("Set-Cookie")
    assert post(pair=code).getheader("Location") == "/?bad=1"


@pytest.mark.parametrize("field,status", [("cookie", 401), ("csrf", 403)])
def test_mint_requires_login_and_csrf(post, field, status):
    assert post("/api/pair", **{field: False}).status == status


def test_system_loopback_guidance(post):
    post.gw.pair_url = None
    r = post("/api/pair")
    assert r.status == 400 and "Tailscale" in json.load(r)["error"]


@pytest.mark.parametrize("field,status", [("host", 421), ("origin", 403)])
def test_login_checks_before_use(post, tmp_path, field, status):
    code = issue(tmp_path)
    setattr(post, field, "bad.invalid")
    assert post(pair=code).status == status
    assert pair.redeem(tmp_path, code)


def test_five_minutes_and_shared_throttle(post, tmp_path, monkeypatch):
    clock = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr(pair, "time", clock)
    now = 1000
    good = issue(tmp_path)
    now += 299.99
    assert post(pair=good).getheader("Set-Cookie")
    expired = issue(tmp_path)
    now += 300
    for r in (post(token="wrong"), post(pair=expired), post(pair="wrong"), post(pair="wrong"), post(pair="wrong")):
        assert r.status == 303 and r.getheader("Location") == "/?bad=1" and not r.getheader("Set-Cookie")
    assert post(token="example" * 6).status == post(pair=issue(tmp_path)).status == 429


def test_setup_uses_selected_home(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "tailscale_info", lambda: ("100.64.0.7", None))
    messages = []
    setup.phone(str(tmp_path), lambda *_: "2", messages.append)
    assert any("vaultone serve" in m for m in messages)
    assert "▀" in messages[-2] and "#pair=" in messages[-1]
    assert pair.redeem(tmp_path, messages[-1].split("=")[1])


@pytest.mark.parametrize("already_open", [True, False])
def test_scan_from_system_under_page_csp(post, already_open):
    playwright = pytest.importorskip("playwright.sync_api")
    requests = []

    def serve(route):
        req = route.request
        path = req.url.removeprefix(URL)
        requests.append(req)
        if path == "login":
            return route.fulfill(body="Received")
        if path == "":
            name = "login.html" if phone else "app.html"
            return route.fulfill(content_type="text/html", body=server._static(name),
                                 headers={"Content-Security-Policy": server.CSP})
        if path == "api/system":
            return route.fulfill(json=dict(loaded_models=[], disk={}, jobs=[], runs=[]))
        if path == "api/pair" and req.method == "POST" and req.headers.get("x-csrf-token"):
            return route.fulfill(json=json.load(post("/api/pair")))
        if path in ("login.js", "app.js", "app.css"):
            return route.fulfill(content_type=server.STATIC["/" + path][1], body=server._static(path))
        return route.abort()

    with playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("local Chromium unavailable")
        browser = pw.chromium.launch(args=["--disable-gpu"])
        page = browser.new_page(offline=True, viewport={"width": 390, "height": 844})
        page.set_default_timeout(4000)
        page.route("**/*", serve)
        phone = False
        page.goto(URL)
        page.locator('[data-tab="system"]').click()
        page.get_by_text("Connect another device", exact=True).click()
        pixels = page.locator(".pair-code").evaluate("""canvas => {
          const ctx = canvas.getContext('2d'), n = canvas.width / 6;
          return Array.from({length:n}, (_,y) => Array.from({length:n}, (_,x) =>
            Number(ctx.getImageData(6*x+3,6*y+3,1,1).data[0] === 0)));
        }""")
        assert all(not any(row) for row in pixels[:4] + pixels[-4:])
        link, _ = decode([r[4:-4] for r in pixels[4:-4]])
        phone = True
        record = """const submit = HTMLFormElement.prototype.submit;
          HTMLFormElement.prototype.submit = function() {
            sessionStorage.setItem("before", location.href); submit.call(this);
          };"""
        if already_open:
            page.evaluate("() => {" + record + "}")
        else:
            page.goto("about:blank")
            page.add_init_script(record)
        with page.expect_request(URL + "login") as event:
            page.goto(link, wait_until="commit")
        page.wait_for_url(URL + "login")
        assert page.evaluate("sessionStorage.getItem('before')") == URL
        assert event.value.method == "POST" and event.value.post_data == link.split("#")[1]
        assert event.value.headers.get("origin") == URL.rstrip("/")
        assert all("#pair=" not in r.headers.get("referer", "") for r in requests)
        browser.close()
