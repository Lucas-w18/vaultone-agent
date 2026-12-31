#!/usr/bin/env python3
"""Start from something finished: our own short films on motion.js, and 132 pages in the looks people know from big channels.

  scene.py list [words]                 what there is, best match first
  scene.py take <name> <folder> [tall]  a copy to rewrite: <folder>/scene.html; draw it with render.py

The films (film-...) are always there: short pages to rewrite. The scenes are doorlessai/explainer-video (MIT, copyright Crazy Mei), a folder beside the other tools: set EXPLAINER_DIR if it is elsewhere.
Get it once with: git clone --depth 1 https://github.com/doorlessai/explainer-video <folder> && npm --prefix <folder> install --ignore-scripts
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

AI = os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai"))
KIT = Path(os.environ.get("EXPLAINER_DIR") or os.path.join(AI, "explainer-video"))
HERE = Path(__file__).resolve().parent
FILMS = {                                          # name: title, what it shows, what to use it for
    "film-turn": ("Explainer on paper", "one drawing that keeps growing: a dial, match cut to a globe, push in, pull out to a whole year; serif type, two inks",
                  "explainer, science, how it works, why, history, a surprising fact, geometry, diagram"),
    "film-air": ("One curve, close and whole", "real numbers as a landscape: the frame widens from one year to all, the ground changes colour with the value; huge condensed type",
                 "data, chart, numbers, statistics, growth, money, climate, trend over time, poster type"),
    "film-ask": ("Interface film", "a list becomes a card, a finger taps the button, the button becomes the next scene; real words of the product, bold sans",
                 "app, product, promo, launch, software, website, feature, interface, brand"),
    "film-map": ("Map story", "Greenland is pulled to the equator and shrinks, fills Africa 14 times, then the whole map bends to true sizes; poster band and huge type",
                 "map, geography, countries, comparison, area, world, travel, history, surprising fact"),
    "film-moon": ("Paper collage", "old photographs and an engraved hand cut out with scissors, 12 poses a second: Moon, distance, fingernails, eclipse; serif type on coloured paper",
                  "collage, paper, stop motion, editorial, history, science, nature, essay, story"),
    "film-frame": ("One fixed frame", "a counter rolls through years or minutes while only the picture changes; the spoken sentence lights up word by word",
                   "a history, before and after, how something was made step by step"),
    "film-dolls": ("Cut-out history", "drawn dolls with thick outlines act out a true story in fourteen scenes: a camp, a chase, a crowd of hundreds; the camera goes through an eye",
                   "history, true story, a character who tells it, cartoon, animation, legend, biography"),
    "film-poster": ("Poster film with a shredder", "giant condensed words on one colour, photos turned into ink cut-outs, walls of pages that go black; a machine shreds one picture, the next slides together from strips",
                    "news, true crime, money, scandal, documents, politics, motion poster, bold type, red and black"),
    "film-water": ("Studio shot, ray traced", "a globe with a real sea floor drains into one drop, the camera dives to smaller and smaller drops, the water floods back; glass, sunlight, salt",
                   "explainer, 3d, earth, ocean, water, scale, comparing sizes, science, surprising fact, realistic, voice-over"),
    "film-blank": ("Empty page", "motion.js, the two typefaces and one of each call", "anything else, from nothing"),
}
JSM = re.compile(r"/node_modules/three/(examples/jsm/[\w./-]+\.js)")


def scenes() -> list[dict]:
    out = [{"name": n, "title": t, "shows": shows, "for": use, "kind": "film", "seconds": None, "page": HERE / f"{n}.html"} for n, (t, shows, use) in FILMS.items()]
    for f in sorted(KIT.glob("styles/*/style.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        page = f.parent / "demo" / "index.html"
        if page.is_file():
            out.append({"name": f.parent.name, "title": d.get("titleEn", ""), "shows": d.get("taglineEn", ""), "for": ", ".join(d.get("bestForEn") or []),
                        "kind": d.get("stationTitleEn", ""), "seconds": d.get("duration"), "page": page})
    return out


def find(words: str) -> list[dict]:
    want = [w for w in re.findall(r"[a-z0-9]+", words.lower()) if len(w) > 2]
    if not want:
        return scenes()
    ranked = []
    for s in scenes():
        named, text = f"{s['name']} {s['title']}".lower(), f"{s['shows']} {s['for']} {s['kind']}".lower()
        score = sum(3 * (w in named) + (w in text) for w in want)
        if score:
            ranked.append((-score, s["name"], s))
    return [s for *_, s in sorted(ranked, key=lambda r: r[:2])]


def _three(text: str, folder: Path, done: set[str]) -> str:
    """The parts of three.js a page or a part of it asks for, copied beside it."""
    for part in JSM.findall(text):
        _jsm(KIT / "node_modules/three" / part, folder / "three" / part, folder, done)
    return JSM.sub(r"./three/\1", text).replace("/node_modules/three/build/", "./three/build/")


def _jsm(src: Path, dest: Path, folder: Path, done: set[str]) -> None:
    if str(dest) in done or not src.is_file():
        return
    done.add(str(dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8")
    dest.write_text(text, encoding="utf-8")
    for near in re.findall(r"from\s+['\"](\.{1,2}/[^'\"]+)['\"]", text):
        _jsm((src.parent / near).resolve(), Path(os.path.normpath(dest.parent / near)), folder, done)


def take(name: str, folder: Path, tall: bool = False) -> Path:
    s = next((s for s in scenes() if s["name"] == name), None)
    if s is None:
        near = ", ".join(x["name"] for x in find(name.replace("-", " "))[:5])
        raise SystemExit(f"no scene called {name}" + (f"; did you mean {near}?" if near else ""))
    out = folder / "scene.html"
    if out.exists():
        raise SystemExit(f"{out} is there already; take the scene into an empty folder")
    folder.mkdir(parents=True, exist_ok=True)
    if name in FILMS:
        for f in ("motion.js", "archivo.woff2", "newsreader.woff2", "fonts.LICENSE", *(p.name for p in HERE.glob(f"{name}.*") if p.suffix != ".html")):
            shutil.copy(HERE / f, folder / f)
        shutil.copy(s["page"], out)
        return out
    done: set[str] = set()
    (folder / "three/build").mkdir(parents=True, exist_ok=True)
    for f in (KIT / "node_modules/three/build").glob("three.*.js"):          # newer versions keep a core file beside the module
        if ".min." not in f.name:
            shutil.copy(f, folder / "three/build" / f.name)
    (folder / "core/runtime").mkdir(parents=True, exist_ok=True)
    for f in KIT.glob("core/runtime/*.js"):
        text = f.read_text(encoding="utf-8")
        if f.name == "stage.js":                         # no player bar, and the shape asked for here
            text = re.sub(r"new URLSearchParams\([^;]*\);", f'new URLSearchParams("capture=1&aspect={"9:16" if tall else "16:9"}");', text, count=1)
        text = JSM.sub(r"../../three/\1", _keep(text, folder, done)).replace("/node_modules/three/build/", "../../three/build/").replace('"/core/runtime/', '"./').replace("'/core/runtime/", "'./")
        (folder / "core/runtime" / f.name).write_text(text, encoding="utf-8")
    page = _three(s["page"].read_text(encoding="utf-8"), folder, done).replace("/core/runtime/", "./core/runtime/")
    bridge = ("<script type=\"module\">window.DURATION = window.DUR || (window.EXPLAINER_META || {}).duration; window.seek = (t) => window.seekTo(t);</script>\n")
    page = page.replace("</body>", bridge + "</body>", 1) if "</body>" in page else page + bridge
    out.write_text(page, encoding="utf-8")
    shutil.copy(KIT / "LICENSE", folder / "LICENSE-explainer-video.txt")
    return out


def _keep(text: str, folder: Path, done: set[str]) -> str:
    _three(text, folder, done)
    return text


def main(argv: list[str]) -> int:
    if len(argv) < 1 or argv[0] not in ("list", "take"):
        print(__doc__)
        return 2
    if not (KIT / "node_modules/three/build/three.module.js").is_file() and (argv[0] == "list" or argv[1:2] and argv[1] not in FILMS):
        print(f"(the 132 bigger scenes aren't on this PC yet: {KIT}. The films below work without them.)")
    if argv[0] == "list":
        found = find(" ".join(argv[1:]))
        for s in found[:140 if len(argv) == 1 else 12]:
            print(f"{s['name']}: {s['title']}. {s['shows']}" + (f" For: {s['for']}." if s["for"] else "") if len(argv) > 1 else f"{s['name']}: {s['title']}")
        return 0 if found else 1
    if len(argv) < 3:
        print("scene.py take <name> <folder> [tall]")
        return 2
    out = take(argv[1], Path(argv[2]), "tall" in argv[3:])
    print(f"{out}: rewrite it for your own story, then: python render.py {out.name} sheet.jpg --sheet 16" + ("" if argv[1] in FILMS else " --size 1080x1920" if "tall" in argv[3:] else " --size 1920x1080"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
