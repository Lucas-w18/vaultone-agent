"""Set the cuts of a film-frame or film-dolls film by its voice: python frame.py myfilm/film-frame.data.js "0-2.3,2.6-3.9"
The second part: start-end of every line in the recording, as generate_voice gives them. Prints what narrate.py wants."""
import re
import sys
from pathlib import Path

EARLY, QUICK, END = .12, .42, 2.4      # the voice starts just after the cut; a quick beat; the last card


def fit(text: str, spans: list[tuple[float, float]]) -> tuple[str, list[float]]:
    """The data file with new times, and the second at which each line starts."""
    out, starts, at, over = [], [], 0.0, 0.0
    for row in text.split("\n"):
        if (m := re.search(r"voice: \[[^\]]*\], before: ([\d.]+), after: ([\d.]+)", row)) and len(starts) < len(spans):       # film-dolls: the page itself sets its cuts from this
            a, b = spans[len(starts)]
            row = re.sub(r"voice: \[[^\]]*\]", f"voice: [{a:g}, {b:g}]", row)
            starts.append(round(at + float(m[1]), 2))
            at += float(m[1]) + b - a + float(m[2])
        elif m:
            raise ValueError(f"{len(spans)} lines in the recording, more in the film")
        if m := re.search(r"\{ at: [\d.]+,", row):
            row = row.replace(m[0], f"{{ at: {at:.2f},", 1)
            line = re.search(r'line: "((?:[^"\\\\]|\\\\.)*)"', row)
            if "stop:" in row:
                row = re.sub(r"seconds: [\d.]+", f"seconds: {at + END:.2f}", row)
            else:
                if line and line[1]:
                    if len(starts) == len(spans):
                        raise ValueError("more lines in the film than in the recording")
                    a, b = spans[len(starts)]
                    starts.append(round(at + EARLY, 2))
                    over = at + EARLY + b - a
                    row = re.sub(r" till: [\d.]+,", "", row).replace("line:", f"till: {over:.2f}, line:", 1)
                rest = re.search(r"rest: ([\d.]+)", row)
                at = at + QUICK if "quick: true" in row else max(at + QUICK, over + (float(rest[1]) if rest else .8))
        out.append(row)
    if len(starts) < len(spans):
        raise ValueError(f"{len(spans)} lines in the recording, {len(starts)} in the film")
    return "\n".join(out), starts


if __name__ == "__main__":
    file = Path(sys.argv[1])
    new, starts = fit(file.read_text(encoding="utf-8"), [tuple(float(x) for x in s.split("-")) for s in sys.argv[2].split(",")])
    file.write_text(new, encoding="utf-8", newline="\n")
    print(f'--lines "{sys.argv[2]}" --at "{",".join(map(str, starts))}"')
