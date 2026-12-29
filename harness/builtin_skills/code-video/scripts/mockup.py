"""Draw every shot of a film brief as a 3D mock-up: the first frame, and the whole shot moving.

    python mockup.py brief.json folder [--size 1920x1088]        # folder/mock1.png, mock1.mp4, depth1.mp4, outside1.mp4 ... and what is where, as JSON
    python mockup.py brief.json folder --clothe 2=still2.png     # folder/guide2.mp4: shot 2 with its finished still thrown onto the set
    --still leaves the clips out; --fps 24, and clips are drawn at half the size: they guide a video model, or show a person the plan.
    outside1.mp4 is the set from outside, with the film camera at work and its own picture in a corner.
"""
import argparse
import base64
import json
import subprocess
from pathlib import Path

from render import ffmpeg, open_browser

HERE = Path(__file__).resolve().parent


def clip(page, out: Path, seconds: float, fps: int, size: tuple[int, int], draw: str = "frame", corner: tuple[Path, str] | None = None) -> None:
    n = max(2, round(seconds * fps))
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(fps), "-i", "-",
                          *(["-i", str(corner[0]), "-filter_complex", f"[1:v]scale=-2:{size[1] // 3},pad=iw+6:ih+6:3:3:0xF2B81F[i];[0:v][i]overlay={corner[1]}"] if corner else
                            ["-vf", f"scale={size[0]}:{size[1]}"]),
                          "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
    for i in range(n):
        page.evaluate(f"k => {draw}(k)", i / (n - 1))
        p.stdin.write(page.screenshot(type="jpeg", quality=93))
    p.stdin.close()
    if p.wait():
        raise SystemExit(f"{out.name} could not be written")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("brief")
    ap.add_argument("folder")
    ap.add_argument("--size", default="1920x1088")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--still", action="store_true")
    ap.add_argument("--room", default="", metavar="SHOT=PICTURE", help="room1.png ...: the empty set in the colours of this finished shot, seen by the camera of every other shot")
    ap.add_argument("--clothe", action="append", default=[], metavar="SHOT=PICTURE")
    ap.add_argument("--cut", action="append", default=[], metavar="SHOT=MASK", help="with --clothe: the actors of that picture, white on black")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    brief, (w, h), folder = json.loads(Path(a.brief).read_text(encoding="utf-8")), map(int, a.size.split("x")), Path(a.folder)
    out, wrong = [], []
    with sync_playwright() as p:
        browser = open_browser(p)
        for n, _, picture in (x.partition("=") for x in a.clothe):
            page = browser.new_page(viewport={"width": w // 2, "height": h // 2})
            page.on("pageerror", lambda e: wrong.append(str(e)))
            page.goto((HERE / "mockup.html").as_uri())
            page.wait_for_function("window.ready", timeout=30000)
            shot, data = brief["shots"][int(n) - 1], base64.b64encode(Path(picture).read_bytes()).decode()
            page.evaluate("([b, n]) => shoot(b, n)", [brief, int(n) - 1])
            mask = next((m for k, _, m in (x.partition("=") for x in a.cut) if k == n), "")
            page.evaluate("async ds => {const [i, m] = await Promise.all(ds.map(async d => {if (!d) return; const i = new Image(); i.src = 'data:image/png;base64,' + d; await i.decode(); return i})); clothe(i, false, m)}",
                          [data, base64.b64encode(Path(mask).read_bytes()).decode() if mask else ""])
            clip(page, folder / f"guide{n}.mp4", float(shot.get("seconds") or 5), a.fps, (w // 2, h // 2))
            page.close()
        if a.room:
            m, _, picture = a.room.partition("=")
            page = browser.new_page(viewport={"width": w, "height": h})
            page.on("pageerror", lambda e: wrong.append(str(e)))
            page.goto((HERE / "mockup.html").as_uri())
            page.wait_for_function("window.ready", timeout=30000)
            page.evaluate("([b, m, d]) => wear(b, m, d)", [brief, int(m) - 1, base64.b64encode(Path(picture).read_bytes()).decode()])
            for n in range(len(brief["shots"])):
                if n != int(m) - 1:
                    page.evaluate("([b, n]) => from(b, n)", [brief, n])
                    page.screenshot(path=str(folder / f"room{n + 1}.png"))
                    out.append({"shot": n + 1, "loose": page.evaluate("([b, n]) => who(b, n)", [brief, n])})
                    page.screenshot(path=str(folder / f"who{n + 1}.png"))
            page.close()
        for scale in () if a.clothe or a.room else (1,) if a.still else (1, 2):                  # the still at full size, the moving one at half
            page = browser.new_page(viewport={"width": w // scale, "height": h // scale})
            page.on("pageerror", lambda e: wrong.append(str(e)))
            page.goto((HERE / "mockup.html").as_uri())
            page.wait_for_function("window.ready", timeout=30000)
            for n, shot in enumerate(brief["shots"]):
                said = page.evaluate("([b, n]) => shoot(b, n)", [brief, n])
                if scale == 1:
                    out.append({**said, "motion": page.evaluate("f => check(f)", a.fps), "clips": page.evaluate("() => clips()")})
                    page.evaluate("() => frame(0)")
                    page.screenshot(path=str(folder / f"mock{n + 1}.png"))
                    page.evaluate("() => depth()")
                    page.screenshot(path=str(folder / f"depth{n + 1}.png"))
                    page.evaluate("() => depth(true)")
                    page.screenshot(path=str(folder / f"depth{n + 1}-fine.png"))
                else:
                    clip(page, folder / f"mock{n + 1}.mp4", float(shot.get("seconds") or 5), a.fps, (w // 2, h // 2))
                    clip(page, folder / f"depth{n + 1}.mp4", float(shot.get("seconds") or 5), a.fps, (w // 2, h // 2), "deep")
            page.close()
        if not a.still and not a.clothe and not a.room:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.on("pageerror", lambda e: wrong.append(str(e)))
            page.add_init_script(f"window.FILM = {w / h}")
            page.goto((HERE / "mockup.html").as_uri())
            page.wait_for_function("window.ready", timeout=30000)
            for n, shot in enumerate(brief["shots"]):
                page.evaluate("([b, n]) => { shoot(b, n) }", [brief, n])
                x, y = page.evaluate("() => outside()")
                clip(page, folder / f"outside{n + 1}.mp4", float(shot.get("seconds") or 5), a.fps, (1280, 720), "look",
                     (folder / f"mock{n + 1}.mp4", f"{'W-w-18' if x > 0 else 18}:{'H-h-18' if y < 0 else 18}"))
            page.close()
    if wrong:
        raise SystemExit("; ".join(wrong)[:500])
    print(json.dumps(out))


if __name__ == "__main__":
    main()
