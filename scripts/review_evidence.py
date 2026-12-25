"""Extract review candidates from a copied Markdown report and its f001.jpg samples.

Run python -m scripts.review_evidence REPORT.md FRAMES_DIR and capture stdout
separately from reviews and verified labels. Spans are one-based and inclusive.
The caller supplies the matching sampling directory. This checks frame numbers,
not the visual truth of a report. Inspect flagged lines before using any data.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

_SPAN = r"[0-9]{1,7}(?:\s*(?:->|[-–—→]|to)\s*[0-9]{1,7})?"
_JOIN = r"\s*(?:,\s*(?:and\s+)?|\band\s+)"
_SPANS = rf"{_SPAN}(?:{_JOIN}{_SPAN})*"
_MARKER = re.compile(rf"\bframes?\s+\**({_SPANS})(?![\w/]|[.]\d)", re.I)
_LEAD = re.compile(
    rf"^\**(?:frames?\s+)?({_SPANS})\**(?:\s*\([\d.\s–—s-]+\))?\s*(?::|[–—-]\s+(?![\d\s]))\**\s*", re.I
)
_LEVEL = re.compile(r"^\**(critical|major|moderate|minor|severe|high|medium|low|mild)\**:\**\s+", re.I)
_DETAIL = re.compile(r"what\b|issue|fault|tell|defect|description|observation|assessment|problem", re.I)
_RECAP = re.compile(r"biggest (?:giveaways?|problems)|summary|priorit(?:y|ies)", re.I)
_POSITIVE = re.compile(r"what (?:passes|.*convincing)", re.I)
_PRAISE = re.compile(
    r"convincing (?:background|movement)|genuine[- ]looking|provide visible movement|"
    r"\b(?:looks?|appears?|is|are) (?:normal|fine|natural|clean|convincing)\b", re.I
)
_DENIAL = re.compile(
    r"^(?:no\b|none\b|nothing\b)|\b(?:show\w*|find|found|see|with) no\b|"
    r"\b(?:does|do|did|is|are)(?: not|n't)\b|\bno (?:visible |obvious )?(?:fault|issue|defect|artifact)s?\b", re.I
)
_SYMPTOM = re.compile(
    r"morph|distort|shift|melt|float|warp|fuse|disappear|glitch|reset|jump|error|mistake|problem|change|flicker|"
    r"unnatural|inconsisten|artificial|photo[- ]like|animated|stationary|"
    r"(?:limited|slight|minimal) (?:\w+ )?movement|static|frozen|freeze|offender", re.I
)
_STILL = re.compile(r"\b(?:frozen|freeze|static|stationary|motionless)\b", re.I)

type Observation = tuple[str, str | None, list[list[int]]]


def _plain(s: str) -> str:
    """Drop emphasis only when it wraps the entire quotation."""
    s = s.strip()
    if s.startswith("**") and s.endswith("**") and s.count("**") == 2:
        return s[2:-2].strip()
    return s


def _spans(expr: str) -> list[list[int]]:
    parts = re.split(_JOIN, expr, flags=re.I)
    numbers = [list(map(int, re.findall("[0-9]+", p))) for p in parts]
    return [[v[0], v[-1]] for v in numbers]


def _table(cells: list[str], header: list[str]) -> Observation | None:
    # Only the labeled frame column can locate a table observation. Descriptions
    # often compare the current shot to a different, earlier frame.
    if "score" in header:
        return None
    if len(header) != len(cells):
        raise ValueError("ragged table")
    fields = dict(zip(header, cells))
    details = [v for k, v in fields.items() if _DETAIL.match(k)]
    if len(details) != 1 or len(fields) != len(header) or len(fields.keys() & {"frame", "frames"}) != 1:
        raise ValueError("unclear description column")
    expr = _plain(fields.get("frames", fields.get("frame", "")))
    match = re.fullmatch(rf"(?:frames?\s+)?({_SPANS})", expr, re.I)
    if not match:
        raise ValueError("unclear frame column")
    return _plain(details[0]), _plain(fields.get("severity", "")).lower() or None, _spans(match[1])


def _prose(body: str, numbers: set[int]) -> list[list[int]] | None:
    whole = re.search(r"\ball (\d{1,7}) frames\b", body, re.I)
    if whole and _SYMPTOM.search(body) and not _MARKER.search(body):
        if int(whole[1]) != max(numbers, default=0):
            raise ValueError("inconsistent frame count")
        return [[1, int(whole[1])]]
    markers = list(_MARKER.finditer(body))
    if not markers:
        possible = _SYMPTOM.search(body) and not _DENIAL.search(body.strip("* "))
        if re.search(r"\bframes?\b.*\d", body, re.I) or possible:
            raise ValueError("no clear frame range")
        return None
    if len(markers) > 1 or re.search(r"\b(?:around|about|approximately|roughly)\s+\**frames?\b", body, re.I):
        raise ValueError("multiple or approximate references")
    marker = markers[0]
    tail = body[marker.end():].lstrip("* ")
    if re.match(r"(?:[-–—→/]|to\b|or\b|and\b|,\s*\**\d|s(?:ec(?:onds?)?)?\b)", tail, re.I):
        raise ValueError("incomplete range")
    # A freeze checklist may only deny a freeze or rank otherwise clean shots.
    clause = body[body.rfind(".", 0, marker.start()) + 1:].strip("* ")
    if _DENIAL.search(clause) or not _SYMPTOM.search(clause):
        raise ValueError("check whether this reports a fault")
    return _spans(marker[1])


def _observation(line: str, numbers: set[int]) -> Observation | None:
    body = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
    level = _LEVEL.match(body)
    if level:
        body = body[level.end():]
    lead = _LEAD.match(body)
    if lead:
        spans = _spans(lead[1])
        body = body[lead.end():]
    else:
        spans = _prose(body, numbers)
        if not spans:
            return None
    if not level and (level := _LEVEL.match(body)):
        body = body[level.end():]
    if not level and _PRAISE.search(body):
        raise ValueError("possible praise")
    return _plain(body), level[1].lower() if level else None, spans


def _candidate(item: Observation, numbers: set[int], n: int) -> dict:
    what, severity, spans = item
    # An assessment can praise one aspect of a shot before describing the defect.
    if not what or (_PRAISE.search(what) and not severity and not re.search(r"\. |, (?:although|but|yet) ", what)):
        raise ValueError("check description")
    if not severity and _DENIAL.search(what.strip("* ")) and not _MARKER.search(what):
        raise ValueError("possible denial")
    for start, end in spans:
        if not 1 <= start <= end or end - start >= len(numbers) or not numbers.issuperset(range(start, end + 1)):
            raise ValueError("reversed or missing frames")
    return {"line": n, "what": what, "severity": severity, "spans": spans}


def _row(line: str, header: list[str]) -> Observation | None:
    cells = [s.strip() for s in line[1:].removesuffix("|").split("|")]
    if not header:
        header.extend(_plain(c).lower() for c in cells)
        if not {"frame", "frames"}.intersection(header) and any(re.search(r"\d", c) for c in cells):
            raise ValueError("missing frame header")
        return None
    if all(re.fullmatch(":?-+:?", c) for c in cells):
        return None
    return _table(cells, header)


def _lines(text: str):
    skip = positive = False
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith("#"):
            skip = bool(_RECAP.search(line))
            positive = bool(_POSITIVE.search(line))
        elif line.startswith("**"):
            positive = False
        if not (skip or positive or "verdict" in line.lower() or _RECAP.match(line.lstrip("-* "))):
            yield n, raw, line


def _restates_hold(line: str, item: Observation, previous: list[dict]) -> bool:
    """Hold unheaded prose repeating a freeze already listed on the same samples."""
    what, level, spans = item
    if level or line != what or line.startswith("**") or not _STILL.search(what):
        return False
    return any(c["spans"] == spans and _STILL.search(c["what"]) for c in previous)


def extract(text: str, numbers: set[int]) -> dict:
    """Pair exact passages with saved samples, keeping uncertain lines separate."""
    candidates, flags, header = [], [], []
    for n, raw, line in _lines(text):
        if not line.startswith("|"):
            header = []
        if not line or line.startswith("#"):
            continue
        try:
            item = _row(line, header) if line.startswith("|") else _observation(line, numbers)
            if item:
                if _restates_hold(line, item, candidates):
                    raise ValueError("possible repeat of listed freeze")
                candidates.append(_candidate(item, numbers, n))
        except ValueError as e:
            flags.append({"line": n, "reason": str(e), "source": raw})
    return {"candidates": candidates, "flags": flags}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("frames", type=Path)
    args = parser.parse_args()
    source = args.report.read_bytes()
    numbers = {int(p.stem[1:]) for p in args.frames.glob("f*.jpg")
               if re.fullmatch(r"f[0-9]{3,7}", p.stem) and p.is_file()}
    if not numbers:
        parser.error("no numbered samples")
    result = extract(source.decode("utf-8-sig"), numbers)
    print(json.dumps({"report_sha256": hashlib.sha256(source).hexdigest(), **result}))


if __name__ == "__main__":
    main()
