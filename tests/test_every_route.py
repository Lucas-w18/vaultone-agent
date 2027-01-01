"""Every address of the app gets wrong, missing and odd values. It may refuse them in a sentence; it may never break."""
import json
import random
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from harness import teach
from harness.gateway import core, server
from harness.models.types import Response

from .test_gateway import make_gw, project  # noqa: F401

# What reaches out of the test: accounts, the microphone and the mouse of this computer, and a real shell.
LEAVE = re.compile(r"/api/(connect/|posts|teach|terminal|hear|gesture/voice)|/events$")
ODD = [None, True, 0, -1, 1e400, "", "x", "../..", "a\0b", "C:\\", "\ud800".encode("utf-16", "surrogatepass").decode("utf-16", "replace"), "x" * 5000, [], [None], [[]], {}, {"a": None}]
SOURCES = Path(core.__file__).parent
FIELDS = sorted({m for f in SOURCES.glob("*.py") for m in re.findall(r"""(?:data|form|opts|body|d|f)(?:\.get\(|\[)["'](\w+)["']""", f.read_text(encoding="utf-8"))})


@pytest.fixture
def app(project, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.delenv("VAULTONE_CARD", raising=False)           # "pause the card" must not reach the real one
    monkeypatch.setattr(teach, "start", lambda *a, **k: pytest.fail("a test started to record the desktop"), raising=False)
    monkeypatch.setattr(core.Gateway, "restart", lambda *a, **k: None, raising=False)
    gw, _ = make_gw(project, [Response(text="ok")] * 50, timeout=0.2)
    gw.pair_url = ""                                             # `serve` sets it
    auth = server.Auth("t" * 40, {"127.0.0.1"})
    stopping = threading.Event()
    httpd = server._Server(("127.0.0.1", 0), server.make_handler(gw, auth, stopping))
    port = httpd.server_address[1]
    auth.set_hosts({f"127.0.0.1:{port}"})
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    head = {"Cookie": auth.set_cookie().split(";")[0], "X-CSRF-Token": auth.csrf_token, "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}

    def ask(method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=head, data=json.dumps(body).encode() if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.read(400).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read(400).decode("utf-8", "replace")
    yield gw, ask
    stopping.set()
    httpd.shutdown()
    httpd.server_close()


def _filled(path, sid):
    for name in re.findall(r"<[^>]+>", path):
        path = path.replace(name, {"<name>": "captain", "<id>": sid}.get(name, "x"), 1)
    return path


# Values that are right for some field, so that a wrong one beside them is reached.
GOOD = ["x", "hello", 1, 2, True, "09:30", "agent", "film", "image", "done", ["x"], "scene 1", {"shots": [{}]}, "captain", "state.md", ""]


def _broke(capsys, broke):
    log = re.findall(r"File \"[^\"]*?(harness[^\"]+)\", line (\d+), in (\w+)\n.*\n(?:[ ~^]+\n)?(?=\S)(.*)", capsys.readouterr().err)
    return "\n".join([f"{len(broke)} broken"] + broke[:20] + sorted({f"{a}:{b} {c}: {d[:140]}" for a, b, c, d in log})[:60])


@pytest.mark.parametrize(("method", "route"), [r for r in sorted(server.ROUTES) if not LEAVE.search(r[1])])
def test_nothing_sent_to_the_app_breaks_it(app, method, route, capsys):
    gw, ask = app
    broke, seen, dice, slow = [], {}, random.Random(7), (0, "")
    if True:
        for who in ("sid", "captain", "nobody", "%00", "..%2f.."):
            bodies = [{}, *(dict.fromkeys(FIELDS, v) for v in ODD)] if method == "POST" else [None]
            if method == "POST" and who in ("sid", "captain"):
                for _ in range(40):
                    body = {f: dice.choice(GOOD) for f in FIELDS}
                    bodies.append({**body, **{f: dice.choice(ODD) for f in dice.sample(FIELDS, 3)}})
            for body in bodies:
                gw._live.clear()                         # nobody has sixty chats open: the full access switch sets up each one, 4 ms a chat
                sid = gw.create(None, None).session.id if who == "sid" and "<id>" in route else who
                path = _filled(route, sid) + ("" if method == "POST" else "?path=%00&q=%00&after=x")
                t = time.monotonic()
                status, said = ask(method, path, body)
                slow = max(slow, (round(time.monotonic() - t, 2), path[:50]))
                seen[status] = seen.get(status, 0) + 1
                if status >= 500 and "graphics card is busy" not in said:
                    broke.append(f"{method} {path[:60]} -> {status} {said[:90]}")
    assert (403 not in seen or route.endswith("/file")) and not broke, _broke(capsys, broke)
    assert slow[0] < 3, slow
