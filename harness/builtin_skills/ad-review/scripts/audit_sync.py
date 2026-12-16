"""Find presenter inserts that need a visual check, including ones absent from lipsync.

    python scripts/audit_sync.py media/<name>-ad.mp4 [more ads or .json files]

Reads only the make_ad sidecars. Exit 1 flags a review, 2 means missing or invalid
metadata. A failed attempt group can end in a cutaway or a quiet presenter. Check
the actual edit before calling it a lip-sync failure.
"""
import argparse
import json
import re
import sys
from pathlib import Path


def audit(meta: dict, variant: int) -> list[str]:
    # Each hook has its own final summary, but qa contains attempts for ALL hooks.
    attempts = {}
    for check in meta.get("qa", []):
        if check["of"] == "sync" and check.get("variant", 1) == variant:
            attempts.setdefault(check["shot"], []).append(check["ok"])
    final = {entry["shot"]: entry for entry in meta.get("lipsync", [])}
    if not attempts and not final:
        return ["No sync data. Check whether anyone speaks on camera."]
    notes = []
    for shot in sorted(attempts.keys() | final.keys()):
        kept = final.get(shot)
        tries = attempts.get(shot, [])
        if kept and kept.get("quiet"):
            notes.append(f"Shot {shot} uses a quiet presenter. Check the voice-over against the face.")
        elif kept and not kept["ok"]:
            notes.append(f"Shot {shot} failed the final sync check.")
        elif tries and not any(tries):
            detail = "final summary says OK" if kept else "absent from final summary"
            notes.append(f"Shot {shot} passed 0/{len(tries)} sync checks, {detail}. Inspect the cut.")
    return notes


def review(path: Path) -> list[str]:
    if path.suffix.lower() not in (".mp4", ".json"):
        raise ValueError("expected a make_ad video or JSON file")
    meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    if not isinstance(meta, dict) or meta.get("tool") != "make_ad":
        raise ValueError("expected make_ad metadata")
    hook = re.search(r"-ad-hook(\d+)$", path.stem)
    if meta.get("variant_of") and not hook:
        raise ValueError("use the original -ad-hookN filename to select the correct sync data")
    return audit(meta, int(hook[1]) if hook else 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ads", nargs="+", type=Path)
    status = 0
    for path in parser.parse_args().ads:
        try:
            notes = review(path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print(f"{path.name} | Cannot audit sync ({exc})", file=sys.stderr)
            status = 2
            continue
        if notes:
            status = max(status, 1)
        for note in notes or ["No sync warnings in recorded checks."]:
            print(f"{path.name} | {note}")
    return status


if __name__ == "__main__":
    sys.exit(main())
