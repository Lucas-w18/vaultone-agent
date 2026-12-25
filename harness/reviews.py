"""Every ad review kept as data: the training set for a local ad judge (TASKS 8-9).

One JSONL file per ad in <home>/reviews/<ad>.jsonl, where <ad> is the first 16 hex of the video's sha256, so
a copy or a re-encode-free move of the same file lands in the same record. Each row is one review: who made it
(kind: astra, eye, local, ab), the 1-10 score, the tells parsed into frame ranges and severities, and the raw
text. The frames a review's numbers refer to are kept next to it in <home>/reviews/<ad>/frames-<fps>/."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

KINDS = ("astra", "eye", "local", "ab")
SEVERITIES = ("minor", "moderate", "major", "critical")
_SCORE = re.compile(r"(\d+(?:\.\d+)?)\s*/\s*10\b")
_RANGE = re.compile(r"^\D*(\d+)(?:\s*(?:-|–|—|→|->|to)\s*(\d+))?\D*$")


def ad_id(video: str) -> str:
    h = hashlib.sha256()
    with open(video, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def parse_score(text: str) -> float | None:
    """The last 'N/10' in the text: reviews end with their verdict."""
    found = _SCORE.findall(text or "")
    return float(found[-1]) if found else None


def parse_tells(text: str) -> list[dict]:
    """Markdown table rows with a frame range, what looks fake and maybe a severity, in any column order."""
    tells = []
    for line in (text or "").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        frames = next((m for m in (_RANGE.match(c) for c in cells) if m), None)
        sev = next((c.lower() for c in cells if c.lower() in SEVERITIES), None)
        if not frames or cells[0].lower() == "frames":
            continue
        a = int(frames.group(1))
        b = int(frames.group(2) or a)
        what = max((c for c in cells if not _RANGE.match(c) and c.lower() not in SEVERITIES), key=len, default="")
        tells.append({"frames": [a, b], "severity": sev, "what": what})
    return tells


def record(home: str, video: str, kind: str, text: str, *, score: float | None = None,
           frames_dir: str | None = None, fps: float | None = None, source: str = "", **extra) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    aid = ad_id(video)
    root = os.path.join(home, "reviews")
    os.makedirs(root, exist_ok=True)
    frames = ""
    if frames_dir and fps:
        frames = os.path.join(root, aid, f"frames-{fps:g}")
        if not os.path.isdir(frames):
            shutil.copytree(frames_dir, frames)
        frames = os.path.relpath(frames, root)
    meta = os.path.splitext(video)[0] + ".json"
    title = ""
    if os.path.isfile(meta):
        try:
            with open(meta, encoding="utf-8") as f:
                title = str(json.load(f).get("title", ""))
        except (OSError, ValueError, AttributeError):
            pass
    row = {"ad": aid, "video": os.path.abspath(video), "title": title, "kind": kind,
           "score": parse_score(text) if score is None else score, "tells": parse_tells(text), "fps": fps,
           "frames": frames, "source": source, "text": text.strip(),
           "at": datetime.now().isoformat(timespec="seconds"), **extra}
    with open(os.path.join(root, aid + ".jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def load(home: str) -> list[dict]:
    root = os.path.join(home, "reviews")
    rows = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if name.endswith(".jsonl"):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                rows += [json.loads(x) for x in f if x.strip()]
    return rows


def cloud_off(home: str) -> bool:
    """Pause cloud reviews for 24 hours from the first local-only wake."""
    try:
        started = Path(home, "cloud-off", "started").stat().st_mtime
    except FileNotFoundError:
        return False
    return time.time() < started + 86400


def best_score(home: str, video: str) -> float | None:
    """Prefer human verdicts over model reviews. Local trials and A/B notes never authorize use."""
    path = os.path.join(home, "reviews", ad_id(video) + ".jsonl")
    if not os.path.isfile(path):
        return None
    latest = {}
    with open(path, encoding="utf-8") as f:
        for row in (json.loads(line) for line in f if line.strip()):
            kind, score = row.get("kind"), row.get("score")
            if kind in ("eye", "astra") and score is not None:
                latest[kind] = score
    score = latest.get("eye", latest.get("astra"))
    # An invalid new verdict must not reveal an older passing score.
    if isinstance(score, (float, int)) and not isinstance(score, bool) and 1 <= score <= 10:
        return float(score)
    return None

