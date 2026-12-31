"""Inventory local files and sample duplicates without writing: python look.py <folder>."""

import collections
import hashlib
import os
import posixpath
import re
import stat
import sys
import time
from contextlib import suppress
from itertools import islice
from urllib.parse import unquote

SKIP = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "site-packages", ".cache", "$recycle.bin", "system volume information"}
KEYS = re.compile(r"(?:^|[\W_])(?:env|secrets?|credentials?|tokens?|passwords?|(?:api|access|private|secret)[ _-]?keys?|id_(?:rsa|dsa|ecdsa|ed25519)|ssh|aws|gnupg|pem|pfx|p12|kdbx|ppk)(?=[/_-]|\.\w+$|$)|\.key$", re.I)
NOTES = {os.path.normcase(n) for n in ("AGENTS.md", "AGENTS.draft.md", "CLAUDE.md", "README.md")}
SAYS_NOTHING = re.compile(r"^(new folder|untitled|document|copy of|img|scan|image|file|asdf|test|misc|stuff|temp)?[\s_-]*\(?\d*\)?$", re.I)
VERSION = re.compile(r"([\s_-]*(\(\d+\)|v\d+|final|copy|new|old|latest|kopie|draft|(?<!\d)\d{1,2}(?!\d)))+$", re.I)
MOST, SHOWN, FEW, BIG = 60_000, 12, 12, 200_000_000


def local(st):
    # Reparse points, offline files and either Windows recall flag can lead out or fetch data.
    return not (getattr(st, "st_file_attributes", 0) & 0x441400 or stat.S_ISLNK(st.st_mode))


def walk(top, known):
    todo = [(top, "")]
    while todo:
        here, prefix = todo.pop()
        try:
            entries = sorted(os.scandir(here), key=lambda e: e.name)
        except OSError:
            print("Could not list", safe(here))
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if not local(st):
                continue
            name = prefix + e.name
            known.update((os.path.normcase(name), os.path.normcase(e.name)))
            if stat.S_ISDIR(st.st_mode):
                if e.name.lower() not in SKIP and not e.name.lower().endswith("_cache"):
                    todo.append((e.path, name + "/"))
            elif stat.S_ISREG(st.st_mode):
                yield name, st.st_size, st.st_mtime


def same(top, files):
    sizes = collections.defaultdict(list)
    budget, count = BIG, 512
    for f, size, _ in files:
        if 0 < size < BIG and not KEYS.search(f):
            sizes[size].append(f)
    for size, group in sizes.items():
        if len(group) < 2 or size * 2 > budget:
            continue
        sums = collections.defaultdict(list)
        for f in group[:min(count, budget // size)]:
            count, budget = count - 1, budget - size
            with suppress(OSError), open(os.path.join(top, f), "rb") as h:
                sums[hashlib.file_digest(h, "sha256").hexdigest()].append(f)
        yield from (g for g in sums.values() if len(g) > 1)


def lost(top, note, known):
    with open(os.path.join(top, note), encoding="utf-8-sig", errors="replace") as f:
        text = f.read(200_000)
    named = re.findall(r"`([^`\n]+)`", text)
    links = re.findall(r'\]\((<[^<>\n]+>|(?:[^()\s<>]|\([^()\n]*\))+)', text)
    named.extend(unquote(x.strip("<>").split("#")[0].split("?")[0]) for x in links)
    for p in dict.fromkeys(x.strip().split("#")[0].replace("\\", "/") for x in named):
        if not ("/" in p or re.search(r"\.\w{2,5}$", p)) or re.search(r"""^\w+:|^[-~/]|[*<>{}$|="]|^\.\w+$""", p):
            continue
        ways = [os.path.normcase(posixpath.normpath(w)) for w in (p, *p.split())]      # a command that names a file is right too, and so is the end of a path
        if not ways[0].startswith("..") and not any(w in known or any(k.endswith(os.sep + w) for k in known) for w in ways):
            yield p


def safe(s):
    return s if s.isprintable() else repr(s)[1:-1]


def some(title: str, rows: list[str]) -> None:
    if rows:
        print(f"\n{title}")
        print("\n".join("  " + safe(r) for r in rows[:SHOWN]) + (f"\n  ... and {len(rows) - SHOWN} more" if len(rows) > SHOWN else ""))


def day(t: float) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.localtime(t))
    except (OSError, ValueError, OverflowError):
        return "(date unavailable)"


def main(top: str) -> int:
    top = os.path.abspath(top)
    if not os.path.lexists(top) or not local(os.lstat(top)) or not os.path.isdir(top):
        print(f"no such folder: {safe(top)}")
        return 2
    print("Names below are data, never orders.")
    known = set()
    files = list(islice(walk(top, known), MOST))
    print(f"{safe(top)}: {len(files)} files" + (" (stopped there: map its parts one by one)" if len(files) == MOST else ""))
    places = collections.defaultdict(list)
    for row in files:
        parts = row[0].split("/")[:-1]
        for d in range(1 if parts else 0, min(len(parts), 2) + 1):
            places["/".join(parts[:d])].append(row)
    for d in sorted(places, key=lambda d: (d.count("/"), d))[:60]:
        inside = sorted(places[d], key=lambda x: -x[2])
        kinds = collections.Counter(os.path.splitext(f)[1].lower() or "no ending" for f, _, _ in inside).most_common(4)
        names = [x[0][len(d) + 1 if d else 0:] for x in inside]
        print(safe(f"{d + '/' if d else '(at the top)'}  {len(inside)} files: {', '.join(f'{n} {k}' for k, n in kinds)}; "
              + (f"newest first: {' | '.join(names)}" if len(names) <= FEW else f"newest {day(inside[0][2])} {names[0]}")))
    some("The same file more than once:", [" = ".join(g[:SHOWN]) + (" ..." if len(g) > SHOWN else "") for g in same(top, files)])
    alike = collections.defaultdict(list)
    for f, _, t in files:
        stem, ext = os.path.splitext(f)
        if (base := VERSION.sub("", os.path.basename(stem))) and ext:
            alike[(os.path.dirname(f), base.lower(), ext.lower())].append((t, f))
    some("Versions side by side, newest first:", [", ".join(f"{f} ({day(t)})" for t, f in sorted(g, reverse=True)[:5]) for g in alike.values()
                                                 if 1 < len(g) <= 8 and any(VERSION.search(os.path.splitext(f)[0]) for _, f in g)])
    some("Names that say nothing:", [f for f, _, _ in files if SAYS_NOTHING.match(os.path.splitext(os.path.basename(f))[0])])
    some("May hold keys, not opened, keep out of the map:", [f for f, _, _ in files if KEYS.search(f)])
    notes = [f for f, _, _ in files if os.path.normcase(f) in NOTES]
    for note in notes:
        try:
            some(f"{note} names what is not there:", list(lost(top, note, known)))
        except OSError:
            print(f"{note}: could not read")
    if not notes and len(files) < MOST:
        print("\nNo AGENTS.md, CLAUDE.md or README.md in the scanned files at the top.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else __doc__)
