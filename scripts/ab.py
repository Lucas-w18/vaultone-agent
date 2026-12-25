"""A/B: make Studio jobs again into a scratch workspace, with harness flags set, one GPU turn each.

    python scripts/ab.py OUT_DIR JOB_ID_SUFFIX... [--set ads.FLAG=VALUE ...]

Jobs come from ~/.vaultone/studio-jobs.json (match on the end of the id; 2120 = pet hair gloves, e22d = dog
raincoat POV). Waits for the GPU lock, so it queues behind a render that is already running. Writes ads into
OUT_DIR/ws/media and prints each video path. Compare against the same jobs with the flag the other way."""
import ast
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from harness import ads, media  # noqa: E402
from harness.gpu import model_turn  # noqa: E402


def main() -> int:
    argv, sets = sys.argv[1:], []
    while "--set" in argv:
        i = argv.index("--set")
        sets.append(argv[i + 1])
        del argv[i:i + 2]
    if len(argv) < 2:
        print(__doc__)
        return 2
    out, ids = os.path.abspath(argv[0]), argv[1:]
    for s in sets:
        name, value = s.split("=", 1)
        mod, attr = name.split(".", 1)
        setattr({"ads": ads}[mod], attr, ast.literal_eval(value))   # True, False, 1.5, "x"
    jobs = json.loads(Path(os.path.expanduser("~/.vaultone/studio-jobs.json")).read_text(encoding="utf-8"))
    cfg = media.config(os.path.expanduser("~/.vaultone"))
    for jid in ids:
        job = next(j for j in jobs if j["id"].endswith(jid))
        photos = [Path(p).read_bytes() for p in job["photos"]]
        with model_turn(timeout=12 * 3600):
            r = ads.make_ad(cfg, ads.setup(cfg), out + "/ws", photos[0], job["lines"], scenes=job["scenes"] or None,
                            more_photos=photos[1:], title=job["title"], price=job["price"],
                            cta=job["cta"] or "Follow for more", voice=job["voice"], music=job["music"],
                            source=job["source"], look=job.get("look") or "ugc")
        print(jid, os.path.join(out, "ws", r["video"]), r.get("lipsync"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
