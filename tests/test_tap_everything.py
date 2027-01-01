"""Somebody who taps everything: buttons, fields, back, reload. The page may say no; it may not break, get stuck or run off the side."""
import os
import random
import re
from pathlib import Path

import pytest

from tests.test_cloud import apps, repo  # noqa: F401
from tests.test_gateway import project, server  # noqa: F401
from tests.test_home_ui import crew, phone  # noqa: F401

# These reach out of the test: this computer's mouse, its shell, its microphone, accounts.
OUTSIDE = re.compile(r"/api/(teach|terminal|connect|hear|posts|apps)|/terminal|/logout")
LOOK = """() => {
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden]'); };
  const all = [...document.querySelectorAll('button,a[href],input,textarea,select,summary,[role=button],.person,.row-btn')].filter(e => seen(e) && !e.disabled);
  window.__all = all;
  return all.map((e, i) => { const r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2, top = document.elementFromPoint(x, y);
    return {i, tag: e.tagName, type: e.type || '', href: e.getAttribute('href') || '', text: (e.innerText || e.placeholder || e.getAttribute('aria-label') || e.id || '').trim().slice(0, 40), reach: !!top && (e === top || e.contains(top) || top.contains(e))}; });
}"""
WORDS = ["hello", "", "../..", "<b>x</b>", "a" * 300, "09:30", "-1", "😀 über", "@income hi"]


def walk(phone, crew, monkeypatch, seed, width, begin=None):  # noqa: F811
    monkeypatch.delenv("VAULTONE_CARD", raising=False)
    monkeypatch.setattr("harness.gateway.gesture.Voice._make", lambda *a: 1 / 0)           # not this computer's real voice program
    dice2 = random.Random(seed)
    dice, page, trail, trouble = random.Random(seed * 10 + width), phone, [], []
    page.set_viewport_size({"width": width, "height": 844})
    page.set_default_timeout(3000)
    page.route(OUTSIDE, lambda r: r.fulfill(status=400, content_type="application/json", body='{"error":"not in a test"}'))
    if begin is None and seed % 2:                         # a phone in a train: some requests get lost, some come late
        page.route("**/api/**", lambda r: r.abort() if dice2.random() < .15 else r.fallback())
    page.on("response", lambda r: trouble.append(f"{r.status} {r.request.method} {r.url[-60:]}") if r.status >= 500 else None)
    page.on("dialog", lambda d: d.accept("x") if dice.random() < .7 else d.dismiss())
    page.goto(crew.origin)
    page.wait_for_timeout(400)
    if begin:
        begin()
    for _ in range(110):
        every = page.evaluate(LOOK)
        can = [e for e in every if e["reach"] and not (e["href"].startswith(("http", "/terminal"))) and "log out" not in e["text"].lower()]
        if not can:
            page.wait_for_timeout(500)
            can = [e for e in page.evaluate(LOOK) if e["reach"]]
            if not can:
                trouble.append("nothing left to tap")
                break
        e, roll = dice.choice(can), dice.random()
        trail.append(f"{e['tag'].lower()} {e['text']!r}")
        try:
            if roll < .03:
                trail[-1] = "reload"
                page.reload()
            elif roll < .07:
                trail[-1] = "back"
                page.evaluate("history.back()")
            elif e["type"] == "file":
                continue
            elif e["tag"] in ("TEXTAREA",) or e["type"] in ("text", "search", "time", "number", "password", "url"):
                page.evaluate("([i, v]) => { const e = window.__all[i]; e.focus(); e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }", [e["i"], dice.choice(WORDS)])
            elif e["tag"] == "SELECT":
                page.evaluate("([i, n]) => { const e = window.__all[i]; e.selectedIndex = n % e.options.length; e.dispatchEvent(new Event('change', {bubbles: true})); }", [e["i"], dice.randrange(9)])
            else:
                page.evaluate("(i) => window.__all[i].click()", e["i"])
        except Exception as x:  # noqa: BLE001  the page went away under the tap: a reload
            trail.append(type(x).__name__)
            page.wait_for_load_state()
        page.wait_for_timeout(dice.choice([20, 60, 180]))
        if not page.url.startswith(crew.origin):           # back from the first page leaves the app, as it should
            page.goto(crew.origin)
            page.wait_for_timeout(400)
        wide = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        if wide > 1:
            trouble.append(f"{wide}px off the side")
        page.wrong[:] = [w for w in page.wrong if not any(x in w for x in ("Failed to load resource", "ERR_FAILED"))]
        if page.wrong or trouble:
            break
    wrong, page.wrong[:] = list(page.wrong), []
    if (wrong or trouble) and os.environ.get("SHOTS"):
        page.screenshot(path=str(Path(os.environ["SHOTS"]) / f"tap-{seed}-{width}.png"))
    assert not wrong and not trouble, f"{wrong + trouble}\n after: " + " > ".join(trail[-9:])


# a few each time; TAPS=20 before a release
ROUNDS = [(s, w) for s in range(int(os.environ["TAPS"])) for w in (390, 1280)] if "TAPS" in os.environ else [(0, 390), (1, 390), (2, 1280)]


@pytest.mark.parametrize(("seed", "width"), ROUNDS)
def test_tapping_everything(phone, crew, monkeypatch, seed, width):  # noqa: F811
    walk(phone, crew, monkeypatch, seed, width)


@pytest.mark.parametrize(("seed", "width"), ROUNDS)
def test_tapping_everything_in_chats_with_claude_and_codex(apps, phone, crew, repo, monkeypatch, seed, width):  # noqa: F811
    """With stand-in apps, and the one test project as the only folder there is."""
    folder = str(repo)

    def folders(route):
        route.fulfill(json={"path": folder, "up": None, "folders": [], "files": [{"name": "a", "path": str(repo / "a")}], "projects": [{"path": folder, "name": repo.name}]})
    phone.route(re.compile(r"/api/(folders|projects)"), folders)

    def begin():
        ids = []
        for name in ("claude", "codex"):
            live = crew.gw.create(name, "agent", folder=folder)
            crew.gw.send(live, "change it", wait=True)
            ids.append(live.session.id)
        (repo / "a").write_text("after <b>\n")
        phone.evaluate("(id) => openSession(id)", ids[seed % 2])
        phone.wait_for_timeout(300)
    walk(phone, crew, monkeypatch, seed, width, begin)
