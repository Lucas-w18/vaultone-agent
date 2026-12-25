"""Turn an animated web page into a video, frame by frame, so it is smooth however long a frame takes to draw.

    python render.py film.html sheet.jpg --sheet 16           # 16 moments on one picture, with their times: look first
    python render.py film.html cut.jpg --sheet 12 --from 4 --to 5     # one move or cut, close up
    python render.py film.html out.mp4 [--size 1080x1920] [--fps 30] [--seconds 12] [--audio music.wav] [--no-blur]

The page draws the moment `t` (in seconds) when window.seek(t) is called; window.DURATION is its length. CSS and
Web Animations are moved to the same moment. Nothing in the page may depend on the real clock or on Math.random
without a seed. The page loads only files next to it: no network. window.SIZE sets the size, window.SHUTTER (0 to 1) the
motion blur, window.SOUNDS the sounds and their times; motion.js sets all of them.

Prints what a viewer would see and a professional would not sign: script errors, text that is cut off, too small, too faint, gone
too soon or under the app's buttons, things that all start together, movement without easing, an empty first frame, long stills.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

SEEK = """async ([t, frame]) => {                     // the parts of one blurred frame share its grain and its numbers
  if (window.seek) await window.seek(t, frame);
  for (const a of document.getAnimations()) { a.pause(); a.currentTime = t * 1000; }
}"""
CUT = """() => [...document.querySelectorAll('body *')].filter(e => {
  if (e.closest('[data-pan]')) return false;      // a camera moves over this part: it leaves the frame on purpose
  const words = [...e.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim());
  if (!words.length) return false;
  const s = getComputedStyle(e), range = document.createRange();
  let seen = 1; for (let x = e; x; x = x.parentElement) seen *= +getComputedStyle(x).opacity;
  if (seen < 0.9 || s.visibility === 'hidden') return false;
  range.setStartBefore(words[0]); range.setEndAfter(words.at(-1));      // the text itself: its box may be wider
  const mask = e.closest('.m-mask .m-word'), rects = [...(mask || range).getClientRects()].filter(r => r.width);      // behind its mask a word may go anywhere
  if (rects.some(r => r.left < -1 || r.top < -1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1)) return true;
  return s.overflow !== 'visible' && (e.scrollWidth > e.clientWidth + 2 || e.scrollHeight > e.clientHeight + 2);
}).map(e => (x => (x.innerText || x.textContent).replace(/\\s+/g, ' ').trim().slice(0, 40))(e.closest('[data-words]') || e))"""
# How far anything on screen travels between two moments, in pixels: decides how many pictures one blurred frame needs.
TRAVEL = """async ([a, b]) => {
  const at = async t => { await window.seek(t); const m = new Map();
    for (const e of document.querySelectorAll('body *')) { const r = e.getBoundingClientRect(); if (r.width && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth && !e.classList.contains('m-grain')) m.set(e, r); } return m; };
  const p = await at(b), q = await at(a); let far = 0;
  for (const [e, r] of q) { const s = p.get(e); if (!s || e.childElementCount && !e.matches('svg *')) continue;
    for (const [x, y] of [[r.left, r.top], [r.right, r.bottom]]) { const u = Math.min(innerWidth, Math.max(0, x)), v = Math.min(innerHeight, Math.max(0, y));
      far = Math.max(far, Math.hypot(s.left + (u - r.left) * s.width / r.width - u, s.top + (v - r.top) * s.height / (r.height || 1) - v)); } }
  return far; }"""
# Text that can be read now: [words, x, y, width, height, letter size, colour, the box of every piece]. The words of one split line count as one.
TEXTS = """() => { const out = [];
  const units = new Set(); const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) { const n = walk.currentNode, e = n.parentElement; if (n.textContent.trim() && !e.closest('style,script,[data-prop]')) units.add(e.closest('[data-words]') || e); }
  for (const e of units) {
    const bits = e.matches('[data-words]') ? [...e.querySelectorAll('.m-bit')] : [e]; let l = 1e9, t = 1e9, r = -1e9, b = -1e9, seen = 0; const boxes = [];
    if (!e.checkVisibility()) continue;
    for (const x of bits) { const range = document.createRange(); range.selectNodeContents(x); const q = range.getBoundingClientRect(); let o = 1;
      for (let y = x; y; y = y.parentElement) { const c = getComputedStyle(y); o *= +c.opacity; if (c.visibility === 'hidden') o = 0; }
      const m = x.parentElement.matches('.m-mask .m-word') ? x.parentElement.getBoundingClientRect() : null;
      if (m && (q.bottom < m.top + q.height * .6 || q.top > m.bottom - q.height * .6)) o = 0;
      const mx = (q.left + q.right) / 2, my = (q.top + q.bottom) / 2, over = document.elementFromPoint(mx, my)?.closest('section');
      if (over && !over.contains(x)) o = 0;                                    // the next scene is already on top of it
      if (o > .75 && q.width && mx > 0 && my > 0 && mx < innerWidth && my < innerHeight) { seen++; l = Math.min(l, q.left); t = Math.min(t, q.top); r = Math.max(r, q.right); b = Math.max(b, q.bottom); for (const z of range.getClientRects()) boxes.push([z.left, z.top, z.width, z.height]); } }
    if (seen < bits.length * .85) continue;
    const c = getComputedStyle(bits[0]); let k = 1;
    if (e instanceof SVGElement) { const m = e.getScreenCTM(); k = Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)); }
    else for (let y = bits[0]; y; y = y.parentElement) { const f = getComputedStyle(y).transform; if (f !== 'none') { const m = new DOMMatrix(f); k *= Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)); } }
    out.push([(e.matches('[data-words]') ? [...e.querySelectorAll('.m-word')].map(x => x.textContent).join(' ') : e.innerText || e.textContent).replace(/\\s+/g, ' ').trim(), l, t, r - l, b - t, parseFloat(c.fontSize) * k, e instanceof SVGElement ? c.fill : c.color, boxes]); }
  return out; }"""
# Every element's own movement, looked at 20 times a second: what starts together, and what moves like a machine.
WATCH = """async times => { const all = [...document.querySelectorAll('body *')].filter(e => !e.closest('.m-grain,style,script')).slice(0, 2500), runs = [], open = new Map(), last = new Map();
  for (let i = 0; i < times.length; i++) { await window.seek(times[i]);
    for (const e of all) { const on = e.checkVisibility(); let now = null;
      if (on) { const c = getComputedStyle(e), m = c.transform === 'none' ? null : new DOMMatrix(c.transform); now = m ? [m.e, m.f, m.a * 100, m.b * 100, +c.opacity * 100] : [0, 0, 100, 0, +c.opacity * 100]; }
      const was = last.get(e); last.set(e, now); let run = open.get(e);
      const d = now && was ? Math.hypot(now[0] - was[0], now[1] - was[1]) : 0, moved = now && was && (d > .3 || Math.abs(now[2] - was[2]) > .3 || Math.abs(now[3] - was[3]) > .3 || Math.abs(now[4] - was[4]) > 2);
      if (moved) { if (!run) open.set(e, run = { e, from: i, steps: [], shown: was[4] < 5 }); run.steps.push(d); }
      else if (run) { open.delete(e); runs.push({ ...run, to: i, ended: !!now }); } } }
  const out = { linear: [], together: [] }, name = e => (e.closest('[data-words]') || e).textContent.trim().replace(/\\s+/g, ' ').slice(0, 24) || '<' + e.tagName.toLowerCase() + (e.id ? '#' + e.id : e.getAttribute('class') ? '.' + e.getAttribute('class').split(' ')[0] : '') + '>';
  const starts = new Map();
  for (const r of runs) { const mid = r.steps.slice(1, -1), far = r.steps.reduce((a, b) => a + b, 0), wide = innerWidth / 1080;
    if (r.ended && mid.length >= 4 && r.to < times.length - 1 && far > 60 * wide && r.steps.length < 40 && Math.max(...mid) - Math.min(...mid) < .05 * Math.max(...mid)) out.linear.push([times[r.from], name(r.e)]);
    const unit = r.e.closest('[data-words]') || r.e, key = r.from + ':' + r.to; if (far > 20 * wide || r.shown) { if (!starts.has(key)) starts.set(key, new Set()); starts.get(key).add(unit); } }
  for (const [key, s] of starts) if (s.size >= 5) out.together.push([times[+key.split(':')[0]], s.size]);
  return out; }"""
# Short names for sounds in the bank of Earshot (MIT), if it is on this PC: a name, and note:E5 for a tuned pluck.
BANK = {"tick": "pro_hover_tick/glass", "click": "pro_click/mouse", "tap": "tap/soft", "pop": "ui_pop/soft", "knock": "knock/wood", "thud": "cut_hit/sub", "hit": "pro_impact/deep",
        "whoosh": "whoosh_fast/tight", "air": "whoosh_big/swell", "paper": "swipe/paper", "swell": "reverse_swell/breath", "key": "typing_key/thock", "note": "pluck/kalimba", "bell": "mallet/celesta"}


def ffmpeg() -> str:
    if found := shutil.which("ffmpeg"):
        return found
    for base in (os.environ.get("VAULTONE_AI_DIR"), "C:/ai", Path.home() / "ai"):
        for exe in sorted(Path(base).glob("ffmpeg/**/bin/ffmpeg*")) if base else ():
            if exe.stem == "ffmpeg":
                return str(exe)
    sys.exit("ffmpeg is not installed: put it on PATH")


def open_browser(p, cpu: bool = False):
    """Playwright's own Chromium, or the Edge or Chrome that is already on the PC."""
    for channel in (None, "msedge", "chrome"):
        try:
            return p.chromium.launch(args=["--allow-file-access-from-files", "--disable-gpu" if cpu else "--enable-gpu"], channel=channel)
        except Exception as e:                      # noqa: BLE001 - Playwright raises its own Error for a missing browser
            last = e
    sys.exit(f"no browser to draw with: {str(last).splitlines()[0]}")


def open_page(p, path: Path, size: tuple[int, int], cpu: bool, problems: list[str]):
    """The page, with everything it complains about noted down. No network."""
    browser = open_browser(p, cpu)
    page = browser.new_page(viewport={"width": size[0], "height": size[1]})
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.on("console", lambda m: problems.append(f"console: {m.text}") if m.type == "error" else None)
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file:", "data:", "blob:")) else r.abort())
    page.goto(path.resolve().as_uri(), wait_until="load")
    page.evaluate("document.fonts.ready")
    return page


def shot(page, t: float, frame: float) -> bytes:
    from playwright.sync_api import Error
    page.evaluate(SEEK, [t, frame])
    for left in (3, 2, 1, 0):                        # a busy graphics card refuses a picture now and then; the film goes on
        try:
            return page.screenshot(type="jpeg", quality=96)
        except Error as e:
            if not left or "capture screenshot" not in str(e):
                raise
            page.wait_for_timeout(500)
    return b""


def draw(page, t: float, size: tuple[int, int], open_for: float, read: bool, problems: list[str]):
    """The frame at t as (jpeg, picture), with everything that moves fast smeared along its real path."""
    from PIL import Image
    far = page.evaluate(TRAVEL, [t, t + open_for]) if open_for else 0
    n = min(24, int(far * 1080 / min(size) / 5) + 1)
    first = shot(page, t, t)
    problems += [f"text cut off: {text!r}" for text in page.evaluate(CUT)]
    texts = page.evaluate(TEXTS) if read else []
    if n < 2:
        im = Image.open(io.BytesIO(first))
        im.load()
    else:
        im = average([first, *(shot(page, t + open_for * i / n, t) for i in range(1, n))])
        buf = io.BytesIO()
        im.save(buf, "jpeg", quality=96, subsampling=0)
        first = buf.getvalue()
    problems += [f"{x} at {t:.1f} s" for x in faint(im, texts, *size)]
    return first, im


def part(job: tuple) -> list[str]:
    """One of several browsers drawing a film together: its share of the frames, as files."""
    from playwright.sync_api import sync_playwright
    path, size, cpu, open_for, frames, folder = job
    problems: list[str] = []
    with sync_playwright() as p:
        page = open_page(p, Path(path), size, cpu, problems)
        for i, t, read in frames:
            jpeg, _ = draw(page, t, size, open_for, read, problems)
            made = Path(folder) / f"{i}.part{frames[0][0]}"
            made.write_bytes(jpeg)
            made.rename(Path(folder) / f"{i}.jpg")
    return problems


def average(shots: list[bytes]):
    """One frame from the moments the shutter was open: light adds up, so it is added up as light and not as numbers."""
    from PIL import Image
    pics = [Image.open(io.BytesIO(s)).convert("RGB") for s in shots]
    try:
        import numpy as np
    except ImportError:
        out = pics[0]
        for i, im in enumerate(pics[1:], 2):
            out = Image.blend(out, im, 1 / i)
        return out
    light = (np.linspace(0, 1, 256) ** 2.2 * 65535 + 0.5).astype(np.uint32)
    back = (np.linspace(0, 1, 4096) ** (1 / 2.2) * 255 + 0.5).astype(np.uint8)
    total = np.zeros(np.asarray(pics[0]).shape, np.uint32)
    for im in pics:
        total += light.take(np.asarray(im))
    return Image.fromarray(back.take(total // (len(pics) * 16)))


def faint(im, texts: list, w: int, h: int) -> list[str]:
    """Text whose colour is too close to what is really behind it: 3 to 1 is the least for big letters."""
    from PIL import Image

    def bright(rgb):
        r, g, b = ((c / 255 / 12.92 if c < 11 else ((c / 255 + 0.055) / 1.055) ** 2.4) for c in rgb[:3])
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    out = []
    for words, *_, size, colour, boxes in texts:
        try:
            ink = [float(c) for c in colour[colour.index("(") + 1:-1].replace("/", ",").replace(" ", ",").split(",") if c]
        except ValueError:
            continue
        if not colour.startswith("rgb") or len(ink) > 3 and ink[3] < 0.5:
            continue
        mine, worst = bright(ink), 99.0
        for x, y, tw, th in boxes[:60]:                 # letter by letter: half a word may lie on something of its own colour
            parts = max(1, round(tw / size))
            for i in range(parts):
                left, top, right, low = int(max(0, x + tw * i / parts - 4)), int(max(0, y)), int(min(w, x + tw * (i + 1) / parts + 4)), int(min(h, y + th))
                if right - left < 4 or low - top < 4:
                    continue
                area = im.crop((left, top, right, low))
                data = area.convert("RGB").resize((min(16, area.width), min(20, area.height)), Image.BOX if area.width > 200 else Image.NEAREST).tobytes()
                ratios = sorted((max(mine, b) + 0.05) / (min(mine, b) + 0.05) for b in (bright(data[j:j + 3]) for j in range(0, len(data), 3)))
                worst = min(worst, ratios[int(len(ratios) * 0.85)])
        if worst < 3:
            out.append(f"hard to read, contrast {worst:.1f} to 1 somewhere in it (needs 3): {words[:40]!r}")
    return out


def reading(page, times: list[float], w: int, h: int, cut_at: float) -> list[str]:
    """What the words are like over the whole film: too small, gone before they are read, under the app's own buttons."""
    seen: dict[str, list] = {}
    for t in times:
        page.evaluate(SEEK, [t, t])
        for words, _, y, _, th, size, *_ in page.evaluate(TEXTS):
            s = seen.setdefault(re.sub(r"\d[\d.,:]*", "0", words), [0.0, 0.0, 0.0, 0.0, t, t])        # largest size, longest stretch, this stretch, seconds under the buttons, first, last
            step = t - s[5] if t - s[5] < 0.15 else 0
            s[0], s[2], s[5] = max(s[0], size), s[2] + step if step else 0, t
            s[1] = max(s[1], s[2])
            s[3] += 0.1 * (h > 1.6 * w and (y + th > h * 0.84 or y < h * 0.055))
    out, short = [], min(w, h)
    for words, (size, held, _, under, first, last) in seen.items():
        n, letters = len(words.split()), sum(c.isalpha() for c in words)
        if letters and size < 0.026 * short:
            out.append(f"too small for a phone at {first:.1f} s, {size * 1080 / short:.0f} px (28 at least): {words[:40]!r}")
        if letters > 2 and n > 1 and held + 0.1 < 0.3 + 0.22 * n and last < cut_at - 0.2 and first > 0:
            out.append(f"gone too soon: {words[:40]!r} is there for {held:.1f} s from {first:.1f} s, needs {0.4 + 0.25 * n:.1f}")
        if letters > 2 and under > 0.6:
            out.append(f"under the app's own buttons at {first:.1f} s: {words[:40]!r}; keep words out of the top 6 and the lowest 16 percent")
    return out


def track(sounds: list, folder: Path, music: Path | None, out: Path, seconds: float) -> list[str]:
    """Every sound with its loudest moment on its frame, under the music, in one file."""
    said, inputs, chains = [], [], []
    exe = Path(os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else Path.home() / "ai")) / "earshot/venv" / ("Scripts/earshot.exe" if os.name == "nt" else "bin/earshot")
    peaks, made = {}, {}
    quiet = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "stdin": subprocess.DEVNULL}
    if exe.is_file() and any(not (folder / s[0]).is_file() for s in sounds):
        for line in subprocess.run([str(exe), "sfx", "list"], **quiet).stdout.splitlines():
            if len(part := line.split()) > 2 and part[2].replace(".", "").isdigit():
                peaks[part[0]] = float(part[2])
    if music:
        inputs, chains = ["-i", str(music)], ["[0]aresample=48000[s0]"]
    for name, at, volume in sounds:
        file, early = folder / name, 0.0
        if not file.is_file():
            kind, _, pitch = name.partition(":")
            key = BANK.get(kind, kind)
            if key not in peaks:
                said.append(f"no sound called {name!r}: a file beside the page, or one of {', '.join(BANK)}" if exe.is_file() else "sounds from the bank are left out: Earshot is not on this PC")
                continue
            if name not in made:
                made[name] = out.parent / f"s{len(made)}.wav"
                subprocess.run([str(exe), "sfx", "render", key, "-o", str(made[name]), *(["--pitch", pitch] if pitch else [])], **quiet)
            file, early = made[name], peaks[key]
            if not file.is_file():
                said.append(f"the sound {name!r} could not be made")
                continue
        i, start = len(inputs) // 2, at - early
        inputs += ["-i", str(file)]
        cut = f"atrim=start={-start:.3f},asetpts=PTS-STARTPTS," if start < 0 else ""
        chains.append(f"[{i}]aresample=48000,aformat=channel_layouts=stereo,{cut}adelay={max(0, start) * 1000:.0f}:all=1,volume={volume}[s{i}]")
    if chains:
        n = len(chains)
        mix = ";".join(chains) + ";" + "".join(f"[s{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0:duration=longest,alimiter=limit=0.89:level=0,apad,atrim=0:{seconds:.3f}[a]"
        p = subprocess.run([ffmpeg(), "-v", "error", "-y", *inputs, "-filter_complex", mix, "-map", "[a]", str(out)], **quiet)
        if p.returncode:
            said.append(f"the sound could not be mixed: {p.stderr.strip()[-200:]}")
    return list(dict.fromkeys(said))


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("page", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--size", help="default: window.SIZE, or 1080x1920")
    a.add_argument("--fps", type=int, default=30)
    a.add_argument("--seconds", type=float, help="default: window.DURATION")
    a.add_argument("--audio", type=Path)
    a.add_argument("--sheet", type=int, metavar="N", help="write N moments on one picture instead of a video")
    a.add_argument("--from", type=float, default=0, dest="start", help="only from this second")
    a.add_argument("--to", type=float, help="only to this second")
    a.add_argument("--no-blur", action="store_true", help="no motion blur: faster, for a first look")
    args = a.parse_args()
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    from playwright.sync_api import sync_playwright
    problems: list[str] = []
    # A page of plain HTML and SVG is drawn on the CPU by several browsers at once; 3D and canvas get one, with the graphics card.
    cpu = not re.search(r"canvas|three|webgl", args.page.read_text(encoding="utf-8", errors="replace"), re.I)
    size = tuple(int(x) for x in (args.size or "1080x1920").split("x"))
    with sync_playwright() as p:
        page = open_page(p, args.page, size, cpu, problems)
        length = args.seconds or page.evaluate("window.DURATION || 0")
        if not length:
            sys.exit("\n".join([*problems, "set window.DURATION in the page, or pass --seconds"]))
        if not args.size and (own := page.evaluate("window.SIZE || null")):
            size = tuple(own)
            page.set_viewport_size({"width": size[0], "height": size[1]})
        w, h = size
        open_for = 0 if args.no_blur else page.evaluate("window.seek ? window.SHUTTER || 0 : 0") / args.fps
        begin, end = args.start, min(args.to or length, length)

        if page.evaluate("!!window.seek"):
            page.evaluate(SEEK, [0, 0])
            seen = page.evaluate(WATCH, [begin + i / 20 for i in range(int((end - begin) * 20))])
            problems += [f"no easing: {who!r} moves at one speed from {t:.1f} s and stops dead" for t, who in seen["linear"][:4]]
            problems += [f"{n} things start and stop together at {t:.1f} s: let one lead, the others 0.05 to 0.1 s apart (every:)" for t, n in seen["together"][:3]]
            if not (args.start or args.to):
                problems += reading(page, [i / 10 for i in range(int(length * 10))], w, h, length)
        opening = draw(page, begin, size, 0, False, problems)[1].convert("L").resize((54, 54), Image.BOX)
        if begin == 0 and max(ImageStat.Stat(opening).stddev) < 2.5:
            problems.append("the first frame is empty: it is what people see before they decide to watch")

        if args.sheet:
            times = [begin + (end - begin) * (i + 0.5) / args.sheet for i in range(args.sheet)]
            shots = [draw(page, t, size, open_for, True, problems)[1] for t in times]
            cols = min(6, args.sheet)
            tw = 300 if w <= h else 480
            th = round(tw * h / w)
            sheet = Image.new("RGB", (cols * (tw + 6), -(-args.sheet // cols) * (th + 26)), "white")
            pen = ImageDraw.Draw(sheet)
            for i, im in enumerate(shots):
                x, y = i % cols * (tw + 6), i // cols * (th + 26)
                sheet.paste(im.resize((tw, th), Image.LANCZOS), (x, y))
                pen.text((x + 4, y + th + 4), f"{times[i]:.2f} s", fill="black", font_size=16)
            sheet.save(args.out, quality=90)
        else:
            sounds = json.loads(page.evaluate("JSON.stringify(window.SOUNDS || [])"))
        page.context.browser.close()

    if not args.sheet:
        frames = [(i, begin + i / args.fps, i % (args.fps // 2) == args.fps // 4) for i in range(round((end - begin) * args.fps))]
        crew = max(1, min(6, (os.cpu_count() or 2) // 2, len(frames) // 24)) if cpu else 1
        with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor(crew) as pool:
            jobs = [pool.submit(part, (str(args.page), size, cpu, open_for, [f for f in frames if f[0] // 8 % crew == k], tmp)) for k in range(crew)]
            audio = args.audio
            if sounds:
                problems += track(sounds, args.page.resolve().parent, args.audio, Path(tmp) / "all.wav", length)
                audio = Path(tmp) / "all.wav" if (Path(tmp) / "all.wav").is_file() else args.audio
            sound = [*(["-ss", str(begin)] if begin else []), "-i", str(audio), "-c:a", "aac", "-b:a", "192k", "-shortest"] if audio else []
            pipe = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(args.fps), "-c:v",
                                     "mjpeg", "-i", "-", *sound, "-c:v", "libx264", "-crf", "19", "-preset", "slow", "-pix_fmt",
                                     "yuv420p", "-movflags", "+faststart", str(args.out)], stdin=subprocess.PIPE)
            still, last, longest, since = 0, None, 0, 0.0
            for i, t, _ in frames:
                made = Path(tmp) / f"{i}.jpg"
                while not made.exists():
                    if all(j.done() for j in jobs) and not made.exists():
                        for j in jobs:
                            j.result()                                   # says why it stopped
                    time.sleep(0.02)
                for left in range(50, -1, -1):                           # a virus scanner may still have its hand on it
                    try:
                        frame = made.read_bytes()
                        made.unlink()
                        break
                    except PermissionError:
                        if not left:
                            raise
                        time.sleep(0.1)
                pipe.stdin.write(frame)
                small = Image.open(io.BytesIO(frame)).convert("L").resize((54, 96), Image.BOX)       # grain disappears in it, a small thing that moves does not
                still = still + 1 if last and ImageChops.difference(small, last).getextrema()[1] < 3 else 0
                if not still:
                    last = small
                if still > longest:
                    longest, since = still, t - still / args.fps
            pipe.stdin.close()
            if pipe.wait():
                return 1
            for j in jobs:
                problems += j.result()
            if longest > 1.8 * args.fps:
                problems.append(f"nothing moves for {longest / args.fps:.1f} s from {since:.1f} s")
    seen = list(dict.fromkeys(problems))
    print(f"{args.out}: {end - begin:g} s" + ("" if seen else ", no problems found"))
    for x in seen[:14]:
        print("-", x)
    return 1 if seen else 0


if __name__ == "__main__":
    sys.exit(main())
