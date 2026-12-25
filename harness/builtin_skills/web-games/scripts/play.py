"""Play a browser game without watching it: press its controls, look at it, and say what broke.

    python play.py index.html sheet.jpg [--keys "Space@0.5 ArrowLeft@1:0.4 Space@2"] [--seconds 12] [--phone]

--keys: key@when, or key@when:how-long, in seconds. tap@when:x,y taps the screen (0 to 1 across and down).
Without --keys it mashes the arrow keys, Space and taps. Writes 8 moments of play on one picture and prints: script
errors, missing files, a blank or frozen picture, frames per second, and window.game.state (put what matters in it:
{score, lives, over}). Exit code 1 when a player would notice something wrong. The page loads only files next to it.
"""
from __future__ import annotations

import argparse
import http.server
import io
import json
import random
import sys
import threading
import time
from functools import partial
from pathlib import Path

SAMPLES = 8


def plan(text: str | None, seconds: float) -> list[tuple[float, str, str]]:
    if not text:
        rng = random.Random(1)
        return sorted((rng.uniform(0.3, seconds - 0.3), rng.choice(("ArrowLeft", "ArrowRight", "ArrowUp", "Space", "tap")), "0.15")
                      for _ in range(round(seconds * 3)))
    out = []
    for part in text.split():
        name, _, rest = part.partition("@")
        when, _, extra = rest.partition(":")
        out.append((float(when or 0), name, extra or ("0.5,0.5" if name == "tap" else "0.1")))
    return sorted(out)


def picture(page) -> bytes:
    from playwright.sync_api import Error
    for left in (3, 2, 1, 0):                    # a busy graphics card refuses a picture now and then
        try:
            return page.screenshot(type="jpeg", quality=88)
        except Error as e:
            if not left or "capture screenshot" not in str(e):
                raise
            page.wait_for_timeout(300)
    return b""


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("page", type=Path)
    a.add_argument("sheet", type=Path)
    a.add_argument("--keys")
    a.add_argument("--seconds", type=float, default=12)
    a.add_argument("--phone", action="store_true", help="390 x 844 with touch, instead of 1280 x 720")
    args = a.parse_args()
    from PIL import Image, ImageChops, ImageStat
    from playwright.sync_api import sync_playwright

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(args.page.resolve().parent)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = f"http://127.0.0.1:{server.server_port}/"
    bad: list[str] = []
    w, h = (390, 844) if args.phone else (1280, 720)
    with sync_playwright() as p:
        browser = None
        for channel in (None, "msedge", "chrome"):
            try:
                browser = p.chromium.launch(channel=channel, args=["--enable-gpu", "--autoplay-policy=no-user-gesture-required"])
                break
            except Exception as e:                  # noqa: BLE001 - Playwright raises its own Error for a missing browser
                last = str(e).splitlines()[0]
        if browser is None:
            sys.exit(f"no browser to play in: {last}")
        page = browser.new_context(viewport={"width": w, "height": h}, has_touch=args.phone, is_mobile=args.phone).new_page()
        page.on("pageerror", lambda e: bad.append(f"script error: {e}"))
        page.on("console", lambda m: bad.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("response", lambda r: bad.append(f"missing file: {r.url[len(home):]}") if r.status >= 400 and "favicon" not in r.url else None)
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith((home, "data:", "blob:"))
                   else (bad.append(f"loads from the internet: {r.request.url[:80]}"), r.abort()))
        page.goto(home + args.page.name, wait_until="load")
        page.evaluate("() => { window.__n = 0; const f = () => { window.__n++; requestAnimationFrame(f); }; f(); }")
        moves, shots, held = plan(args.keys, args.seconds), [], []
        start = time.monotonic()
        while (now := time.monotonic() - start) < args.seconds:
            while held and held[0][0] <= now:
                page.keyboard.up(held.pop(0)[1])
            while moves and moves[0][0] <= now:
                _, name, extra = moves.pop(0)
                if name == "tap":
                    x, y = (float(v) for v in extra.split(",")) if "," in extra else (0.5, 0.6)
                    (page.touchscreen.tap if args.phone else page.mouse.click)(x * w, y * h)
                else:
                    page.keyboard.down(name)
                    held = sorted([*held, (now + float(extra), name)])
            if len(shots) < SAMPLES and now >= args.seconds * (len(shots) + 0.5) / SAMPLES:
                shots.append(Image.open(io.BytesIO(picture(page))).convert("RGB"))
            time.sleep(0.01)
        fps = page.evaluate("window.__n") / args.seconds
        state = page.evaluate("() => { try { return JSON.stringify(window.game && window.game.state) } catch { return null } }")
        browser.close()
    server.shutdown()
    if all(max(ImageStat.Stat(s).stddev) < 6 for s in shots):
        bad.append("the picture is blank")
    if all(max(ImageStat.Stat(ImageChops.difference(x, y)).mean) < 0.3 for x, y in zip(shots, shots[1:], strict=False)):
        bad.append("nothing changes while playing")
    if state in (None, "null"):
        bad.append("window.game.state is missing, so a test can't tell whether the game can be won or lost")
    tw = 220 if args.phone else 420
    th = round(tw * h / w)
    sheet = Image.new("RGB", (4 * (tw + 6), 2 * (th + 6)), "white")
    for i, s in enumerate(shots[:SAMPLES]):
        sheet.paste(s.resize((tw, th), Image.LANCZOS), (i % 4 * (tw + 6), i // 4 * (th + 6)))
    sheet.save(args.sheet, quality=90)
    print(f"{args.seconds:g} s of play, {fps:.0f} frames a second here, state {json.loads(state) if state else None}")
    for x in list(dict.fromkeys(bad))[:12]:
        print("-", x)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
