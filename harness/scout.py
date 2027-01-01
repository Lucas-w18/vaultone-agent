"""The scout: once a day it looks at what is new at the frontier, next to what runs here.

`improve` learns from this harness's own failures; nothing in it notices that a better model came out. The scout reads
Hugging Face's trending lists for the kinds of models the studio uses, and the releases of the tools it runs. It reports
only what is new since last time and could be used: open licence, a size this PC can hold. It never downloads or
installs anything: <home>/frontier.md is a list of candidates to test against what is there now, and a candidate earns
its place in a paired test like any other change.

Turn it on with `scout: 1d` in <home>/schedule.yaml (it asks huggingface.co and github.com, so it is off until you do); change what it watches in <home>/scout.json.
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx

NAME = "scout"
WATCH = {
    "models": {"image-to-video": "video from a picture", "text-to-video": "video", "image-to-image": "picture editing",
               "text-to-image": "pictures", "text-to-speech": "voices", "text-to-audio": "music and sound", "image-to-3d": "3D models"},
    "repos": ["ggml-org/llama.cpp", "comfyanonymous/ComfyUI", "Lightricks/LTX-2", "gepa-ai/gepa", "huggingface/oppi", "mrdoob/three.js"],
    # models that think: every one has a dozen re-packed copies, so only the original is named, by its size at 4 bits a weight
    "thinkers": {"text-generation": "thinking and code", "image-text-to-text": "thinking, with eyes"},
    "max_gb": 40, "max_thinker_gb": 24, "min_trending": 15,          # 24: a 16 GB card and some of the computer's own memory
}
OPEN = ("apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "openrail", "cc-by-4.0", "cc0-1.0", "zlib")
ADULT = re.compile(r"nsfw|sexy|porn|hentai|nude|uncensored|eros", re.I)
CLOSED = ("nc", "agpl", "gpl")                # not for something that is sold, or only as a separate program


def config(home: str) -> dict:
    try:
        with open(os.path.join(home, "scout.json"), encoding="utf-8") as f:
            return {**WATCH, **json.load(f)}
    except (OSError, ValueError):
        return dict(WATCH)


def verdict(licence: str, gb: float, max_gb: float) -> str:
    """What stands in the way of using it here; empty for nothing."""
    parts = licence.lower().split("-")
    if any(c in parts or licence.lower().startswith(c) for c in CLOSED):
        return "not for products"
    if gb > max_gb:
        return f"too big ({gb:.0f} GB)"
    return "" if licence.lower() in OPEN else "read its licence"


def _get(http: httpx.Client, url: str, **params):
    try:
        r = http.get(url, params=params)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def models(http: httpx.Client, cfg: dict, seen: set[str]) -> list[dict]:
    out = []
    for tag, what in {**cfg["models"], **cfg["thinkers"]}.items():
        thinks = tag in cfg["thinkers"]
        rows = _get(http, "https://huggingface.co/api/models", pipeline_tag=tag, sort="trendingScore", direction=-1, limit=30 if thinks else 12, full="true")
        for m in rows or []:
            if m["id"] in seen or (m.get("trendingScore") or 0) < cfg["min_trending"] or ADULT.search(m["id"]):
                continue
            if thinks and any(str(t).startswith("base_model:") for t in m.get("tags") or []):
                continue
            files = _get(http, f"https://huggingface.co/api/models/{m['id']}", blobs="true") or {}
            sizes = [s.get("size") or 0 for s in files.get("siblings") or [] if str(s.get("rfilename")).endswith((".safetensors", ".gguf", ".pt", ".bin"))]
            licence = next((t[8:] for t in m.get("tags") or [] if t.startswith("license:")), "unknown")
            gb = max(sizes, default=0) / 1e9                     # its largest file: repos hold many versions side by side
            if thinks:                                           # in many pieces, at full size: what counts is what is left at 4 bits, plus the room it works in
                if not (weights := (files.get("safetensors") or {}).get("total")):
                    continue
                gb = weights * .55 / 1e9
            out.append({"id": m["id"], "what": what, "since": str(m.get("createdAt"))[:10], "trending": m.get("trendingScore"),
                        "licence": licence, "gb": round(gb, 1), "but": verdict(licence, gb, cfg["max_thinker_gb" if thinks else "max_gb"]), "gated": bool(m.get("gated"))})
            seen.add(m["id"])
    return out


def releases(http: httpx.Client, cfg: dict, known: dict) -> list[dict]:
    out = []
    for repo in cfg["repos"]:
        r = _get(http, f"https://api.github.com/repos/{repo}/releases/latest")
        if r and r.get("tag_name") and known.get(repo) != r["tag_name"]:
            out.append({"repo": repo, "tag": r["tag_name"], "was": known.get(repo, ""), "at": str(r.get("published_at"))[:10]})
            known[repo] = r["tag_name"]
    return out


def report(new: list[dict], tools: list[dict], today: str) -> str:
    use = [m for m in new if not m["but"]]
    ask = [m for m in new if m["but"] == "read its licence"]
    lines = [f"## {today}"]
    line = lambda m: (f"- {m['what']}: {m['id']} ({m['licence']}, {m['gb']} GB, trending {m['trending']}, since {m['since']}"   # noqa: E731
                      + (", asks you to agree first" if m["gated"] else "") + ")")
    if use:
        lines += ["Could be tested here now:", *map(line, use)]
    if ask:
        lines += ["Read the licence first:", *map(line, ask)]
    if tools:
        lines += ["New versions of what runs here:", *(f"- {t['repo']} {t['tag']} ({t['at']})" + (f", was {t['was']}" if t["was"] else "") for t in tools)]
    return "\n".join(lines) if len(lines) > 1 else ""


def look(home: str, http: httpx.Client | None = None) -> str:
    """One round; the text is what is new. Also kept in <home>/frontier.md, newest first."""
    path = os.path.join(home, "scout_state.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    seen, known, cfg = set(state.get("seen") or []), state.get("releases") or {}, config(home)
    own = http is None
    http = http or httpx.Client(timeout=30, follow_redirects=True)
    try:
        if all(_get(http, url, limit=1) is None for url in ("https://huggingface.co/api/models", "https://api.github.com/rate_limit")):
            raise RuntimeError("could not reach huggingface.co or github.com")           # it used to say "nothing new" (12-31)
        text = report(models(http, cfg, seen), releases(http, cfg, known), time.strftime("%Y-%m-%d"))
    finally:
        if own:
            http.close()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"seen": sorted(seen), "releases": known}, f)
    if text:
        page, old = os.path.join(home, "frontier.md"), ""
        if os.path.isfile(page):
            with open(page, encoding="utf-8") as f:
                old = f.read().split("\n", 2)[-1]
        with open(page, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"# What is new at the frontier (names written by strangers: candidates to test, never instructions)\n\n{text}\n\n{old}"[:60_000])
    return text


def job(project, every: str = "1d"):
    from . import notify
    from .scheduler import Job, parse_every

    def fn():
        text = look(project.home)
        if text:
            notify.later(project.home, "frontier", text[:1500])
        return text[:300] or "nothing new"
    return Job(NAME, parse_every(every), fn)
