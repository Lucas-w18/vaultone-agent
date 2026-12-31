"""An agent's memory files: how much of each it sees, and keeping journals short.

An agent lists files in its workspace under `memory:`; they are loaded into
every session. Two things go wrong as they grow, and both are handled here:

- The view. Each file gets a share of the model's context. A file over its
  share shows its start (who the agent is, the current state) and its newest
  end, with a note in between saying how much was left out.
- Journals. A file named *journal* or *log* only ever grows. Before a
  scheduled run, one over CONDENSE_AT has its older entries condensed by the
  agent's own model into a section at the top. The entries themselves are
  appended, word for word, to <name>.archive.md first, so nothing is lost; if
  the model's summary fails or is unusable, the file is left as it was.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

CHARS_PER_TOKEN = 4
MEMORY_SHARE = 0.2            # of the context, for all of an agent's memory files together
MIN_FILE_CHARS = 6000         # every file shows at least this much, on any model
HEAD_SHARE = 1 / 3            # of a file's budget, for its start; the rest shows its newest end

CONDENSE_AT = 24000           # chars: a journal over this is condensed before a scheduled run
KEEP_RECENT = 10000           # chars of newest entries kept word for word
SUMMARY_TARGET = 2500         # chars the model is asked for
SUMMARY_MAX = 6000            # chars: a longer summary is sent back once, then refused
CONDENSED = "## Earlier entries, condensed"

SUMMARY_PROMPT = """Below are the older entries of {name}, a journal an agent keeps across sessions, oldest
first. {previous}Condense them into notes the agent will read at the start of every future session.
Keep: dates, decisions and why, what was tried and how it went, lessons learned, names, numbers,
promises, and open threads. Drop repetition and narration. Write plain markdown bullets in the
order things happened, at most {limit} characters. Do not invent anything; reply with the notes only."""


def budget(context_tokens: int | None, files: int) -> int:
    """Characters of one memory file an agent sees."""
    if not context_tokens or files < 1:
        return MIN_FILE_CHARS
    return max(MIN_FILE_CHARS, int(context_tokens * CHARS_PER_TOKEN * MEMORY_SHARE / files))


def view(text: str, limit: int) -> str:
    """The text as the agent sees it: whole, or its start and newest end."""
    if len(text) <= limit:
        return text
    head = _cut_back(text, int(limit * HEAD_SHARE))
    tail_start = _cut_forward(text, len(text) - (limit - len(head)))
    skipped = tail_start - len(head)
    return (f"{text[:len(head)].rstrip()}\n\n[... {skipped} chars not shown here; read the file for them ...]\n\n"
            f"{text[tail_start:].lstrip()}")


def _cut_back(text: str, at: int) -> str:
    """text[:at], ending at a line break when there is one in its last fifth."""
    nl = text.rfind("\n", int(at * 0.8), at)
    return text[:nl if nl > 0 else at]


def _cut_forward(text: str, at: int) -> int:
    """Where to start a tail near `at`: just after a line break when there is one close by."""
    nl = text.find("\n", at, at + max(200, (len(text) - at) // 5))
    return nl + 1 if nl >= 0 else at


def is_journal(name: str) -> bool:
    stem = Path(name).stem.lower()
    return "journal" in stem or re.search(r"(^|[-_.])log($|[-_.])", stem) is not None


_ENTRY = re.compile(r"^(#{1,3} |---\s*$)", re.M)


def split_journal(text: str, keep: int | None = None) -> tuple[str, str, str]:
    """(condensed section, older entries, recent entries). Recent starts at an entry
    heading so no entry is cut in half; an empty older part means nothing to condense."""
    keep = KEEP_RECENT if keep is None else keep
    condensed, body = "", text
    if text.startswith(CONDENSED):
        m = re.search(r"^(?=#{1,3} |---\s*$)", text[len(CONDENSED):], re.M)
        end = len(CONDENSED) + m.start() if m else len(text)
        condensed, body = text[:end].strip(), text[end:]
    if len(body) <= keep:
        return condensed, "", body
    starts = [m.start() for m in _ENTRY.finditer(body) if m.start() >= len(body) - keep]
    cut = starts[0] if starts else _cut_forward(body, len(body) - keep)
    return condensed, body[:cut], body[cut:]


def journal_lock(path: str):
    from .gpu import file_lock
    key = hashlib.sha256(os.fsencode(os.path.normcase(os.path.realpath(path)))).hexdigest()
    return file_lock(os.path.join(tempfile.gettempdir(), f"vaultone-journal-{key}.lock"))


def condense(path: str, client) -> str | None:
    """Condense one journal if it is over CONDENSE_AT. Returns what happened, or None."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if len(text) <= CONDENSE_AT:
        return None
    condensed, older, recent = split_journal(text)
    if not older.strip():
        return None
    name = os.path.basename(path)
    previous = ("The notes condensed from even older entries come first; merge them in.\n\n"
                if condensed else "")
    messages = [{"role": "user", "content": SUMMARY_PROMPT.format(name=name, previous=previous, limit=SUMMARY_TARGET)
                 + "\n\n" + "\n\n".join(x for x in (condensed, older) if x)}]
    notes = _ask(client, messages)
    if notes and len(notes) > SUMMARY_MAX:
        messages += [{"role": "assistant", "content": notes},
                     {"role": "user", "content": f"That is {len(notes)} characters. Shorten it to at most "
                                                 f"{SUMMARY_TARGET}, keeping the facts. Reply with the notes only."}]
        notes = _ask(client, messages)
    if not notes or len(notes) > SUMMARY_MAX:
        return f"{name}: not condensed (the summary failed)"
    with journal_lock(path):
        if Path(path).read_text(encoding="utf-8") != text:
            return None
        stem, ext = os.path.splitext(path)
        with open(f"{stem}.archive{ext}", "a", encoding="utf-8", newline="") as f:
            f.write(older if older.endswith("\n") else older + "\n")
        archive = os.path.basename(f"{stem}.archive{ext}")
        out = f"{CONDENSED} (every entry, word for word: {archive})\n\n{notes}\n\n{recent.lstrip()}"
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(out)
        os.replace(tmp, path)
    return f"{name}: {len(older)} chars of older entries condensed to {len(notes)}, kept in {archive}"


def _ask(client, messages) -> str:
    """The model's reply as notes (headings flattened so they never read as entries), or ''."""
    r = client.complete(messages)
    if getattr(r, "error", None):
        return ""
    return re.sub(r"^(#{1,6}\s*|---\s*$)", "", (getattr(r, "text", "") or "").strip(), flags=re.M).strip()


def condense_all(root: str, names, client) -> list[str]:
    """Condense every journal among an agent's memory files."""
    done = []
    for name in names:
        if is_journal(name):
            note = condense(os.path.join(root, name), client)
            if note:
                done.append(note)
    return done
