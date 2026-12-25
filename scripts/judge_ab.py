"""Compare two local prompts on labeled 3 fps review windows, without gating ads.

Run python -m scripts.judge_ab CASES.json NEW.jsonl. Input is a list of
{"ad": "16 hex digits", "start": 1, "end": 3, "check": "legs", "fault": true}.
Frame numbers are inclusive, as astra_review.py reports them. Verify negatives
by eye for the specific check. Keep related cuts together and reserve unseen products for validation.
"""

import argparse
import json
import random
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from harness import gpu, qa, reviews
from harness.instructions import vaultone_home

CHECKS = {
    "location": (
        "a change of location",
        "Compare fixed details such as door color, siding, window shape and upholstery. Ignore changes in camera angle alone.",
    ),
    "reset": (
        "an abrupt backward jump to an earlier position",
        "Compare subject size and distance from camera. An instant reset from near to far counts even across an edit. Normal steps do not.",
    ),
    "coat": (
        "a change in the design of the dog coat",
        "Compare panel outlines, material and the path of bright trim. Ignore folds and lighting.",
    ),
    "legs": (
        "implausible dog hind legs",
        "Track each back paw to its hip. Check for merged or stretched legs and a sudden mismatch of fur color or thickness between front and rear.",
    ),
    "support": (
        "a floating object",
        "Find the surface or hand supporting each object. A product suspended beside a paw without a grip is a failure.",
    ),
    "fur": (
        "a failed pet hair removal demonstration",
        "Compare the same patch of fabric before and after the glove passes. Check for remaining clumps despite a claim of complete removal.",
    ),
}


def prompt(check, arm):
    desc, hint = CHECKS[check]
    return (
        f"Ordered ad frames at 3 fps. Judge ONLY whether there is {desc}. "
        + (hint + " " if arm == "guided" else "")
        + 'Return only JSON {"ok":true,"problem":"clear"} if absent or '
        '{"ok":false,"problem":"brief visible evidence"} if present. Use "uncertain" as problem if unclear.'
    )


def outcome(answer, fault):
    evidence = answer.get("problem", "").strip().lower()
    if not evidence or "uncertain" in evidence or answer.get("ok") is not (evidence == "clear"):
        return "abstain"
    if fault:
        return "miss" if answer["ok"] else "hit"
    return "clear" if answer["ok"] else "false_hold"


def windows(home, cases):
    labels = defaultdict(set)
    for row in reviews.load(home):
        if row["kind"] == "astra" and row["fps"] == 3:
            labels[row["ad"]].update(tuple(t["frames"]) for t in row["tells"])
    seen = set()
    for case in cases:
        ad, start, end = case["ad"], case["start"], case["end"]
        key = ad, start, end, case["check"]
        if (
            not re.fullmatch("[a-f0-9]{16}", ad)
            or ad not in labels
            or key in seen
            or type(start) is not int
            or type(end) is not int
            or not 1 <= start <= end
            or case["check"] not in CHECKS
            or type(case["fault"]) is not bool
        ):
            raise ValueError(f"Invalid or duplicate window {key}")
        if case["fault"] and (start, end) not in labels[ad]:
            raise ValueError(f"No corresponding Astra finding for {key}")
        seen.add(key)
        folder = Path(home) / "reviews" / ad / "frames-3"
        files = []
        for i in range(start, end + 1):
            path = folder / f"f{i:03d}.jpg"
            if not path.is_file():
                raise FileNotFoundError(path)
            files.append(path)
        yield case, files


def compare(home, cases, output):
    jobs = [(case, files, arm) for case, files in windows(home, cases) for arm in ("base", "guided")]
    if not jobs:
        raise ValueError("No labeled windows")
    random.Random(17).shuffle(jobs)
    counts = defaultdict(Counter)
    with output.open("x", encoding="utf8") as stream, gpu.model_turn(home):
        try:
            for case, files, arm in jobs:
                check = case["check"]
                images = [p.read_bytes() for p in files]
                started = time.monotonic()
                answer = qa.ask(images, prompt(check, arm))
                result = outcome(answer, case["fault"])
                counts[arm, check][result] += 1
                row = dict(
                    case,
                    arm=arm,
                    model=qa.VLM,
                    result=result,
                    answer=answer,
                    seconds=round(time.monotonic() - started, 3),
                )
                print(json.dumps(row), file=stream, flush=True)
        finally:
            qa.unload()
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = json.loads(args.cases.read_text(encoding="utf-8-sig"))
    for pair, counts in sorted(compare(vaultone_home(), data, args.output).items()):
        print(*pair, dict(counts))
