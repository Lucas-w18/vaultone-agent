"""`vaultone skills`: what is installed, and `skills add owner/repo` for skills other people share.

A downloaded skill goes to ~/.agents/skills, the folder other agents read too. It is never trusted: its scripts always
need your approval, and it can't pre-approve anything (skills.py). Nothing in it is run while it is added.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import zipfile

from .skills import load_skill_dir

MOST = 200 << 20                         # bytes of one download, and of one skill unpacked
SPEC = re.compile(r"(?:https?://github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/tree/([^/]+))?((?:/[\w.\- ]+)*)/?$")


def folder() -> str:
    return os.path.join(os.path.expanduser("~"), ".agents", "skills")


def _fetch(owner: str, repo: str, ref: str) -> bytes:
    import httpx
    data = bytearray()
    with httpx.stream("GET", f"https://codeload.github.com/{owner}/{repo}/zip/{ref}", timeout=60, follow_redirects=True) as r:
        if r.status_code == 404:
            raise ValueError(f"no public repository {owner}/{repo}" + (f" with a branch {ref}" if ref != "HEAD" else ""))
        r.raise_for_status()
        for part in r.iter_bytes():
            data += part
            if len(data) > MOST:
                raise ValueError(f"{owner}/{repo} is larger than {MOST >> 20} MB")
    return bytes(data)


def _found(z: zipfile.ZipFile, below: str) -> dict[str, str]:
    """{skill name: its folder in the archive}; the archive has one top folder."""
    out = {}
    for n in z.namelist():
        parts = n.split("/")
        inside = "/".join(parts[1:-1])
        if parts[-1] == "SKILL.md" and ".." not in parts and (not below or inside == below or inside.startswith(below + "/")):
            out.setdefault(parts[-2] if inside else re.sub(r"-[^-]*$", "", parts[0]), "/".join(parts[:-1]) + "/")
    return out


def _put(z: zipfile.ZipFile, prefix: str, name: str) -> tuple[str, int]:
    """One skill out of the archive, checked, then moved to its place. Returns its name and how many scripts it has."""
    members = [m for m in z.infolist() if m.filename.startswith(prefix) and not m.is_dir()]
    if sum(m.file_size for m in members) > MOST:
        raise ValueError(f"{name} is larger than {MOST >> 20} MB")
    os.makedirs(folder(), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(folder())) as tmp:
        d = os.path.join(tmp, name)
        for m in members:
            to = os.path.realpath(os.path.join(d, m.filename[len(prefix):]))
            if os.path.commonpath([to, os.path.realpath(d)]) != os.path.realpath(d):
                raise ValueError(f"{name} holds a file that points outside its folder")
            os.makedirs(os.path.dirname(to), exist_ok=True)
            with z.open(m) as src, open(to, "wb") as f:
                shutil.copyfileobj(src, f)
        skill = load_skill_dir(os.path.join(d, "SKILL.md"), False)
        scripts = sum(r.endswith((".py", ".sh", ".js", ".ts", ".ps1", ".bat", ".cmd", ".rb")) for r in skill.resources())
        to = os.path.join(folder(), skill.name)
        if os.path.exists(to):
            raise ValueError(f"{skill.name} is already there: {to}. Remove that folder first to get it again")
        shutil.move(d, to)
    return skill.name, scripts


def add(spec: str, only: list[str] | None = None, everything: bool = False, say=print, fetch=_fetch) -> int:
    m = SPEC.match(spec.strip())
    if not m:
        say("give it as owner/repo, owner/repo/folder or a github.com link")
        return 2
    owner, repo, ref, below = m[1], m[2], m[3] or "HEAD", m[4].strip("/")
    try:
        z = zipfile.ZipFile(io.BytesIO(fetch(owner, repo, ref)))
    except Exception as e:                                  # a repository that is not there, no network, no archive
        say(f"could not get {owner}/{repo}: {str(e)[:200]}")
        return 1
    have = _found(z, below)
    if not have:
        say(f"no SKILL.md in {owner}/{repo}{'/' + below if below else ''}")
        return 1
    if missing := [n for n in only or [] if n not in have]:
        say(f"not in {owner}/{repo}: {', '.join(missing)}. It has: {', '.join(sorted(have))}")
        return 1
    if len(have) > 1 and not only and not everything:
        say(f"{owner}/{repo} has {len(have)} skills:\n  " + "\n  ".join(sorted(have)) + f"\nAdd one:  vaultone skills add {spec} --skill {sorted(have)[0]}\nAdd all:  vaultone skills add {spec} --all")
        return 0
    bad = 0
    for name in only or sorted(have):
        try:
            got, scripts = _put(z, have[name], name)
            say(f"added {got}" + (f" ({scripts} script(s): each asks you before it runs)" if scripts else ""))
        except (ValueError, OSError) as e:
            bad += 1
            say(f"skipped {name}: {e}")
    return 1 if bad else 0


def show(skills, say=print) -> int:
    from .evals.trial import proof
    for s in sorted(skills.skills.values(), key=lambda s: (not s.trusted, s.name)):
        say(f"{s.name:28} {'yours or built in' if s.trusted else 'downloaded'}  {' '.join(s.description.split())[:90]}")
        if tried := proof(s.path):
            say(f"{'':28} {'tried: ' if s.trusted else 'its author says: '}{tried}")
    for w in skills.warnings:
        say("! " + w)
    say("\nGet more: vaultone skills add owner/repo   (any repository with SKILL.md folders, e.g. anthropics/skills)")
    return 0
