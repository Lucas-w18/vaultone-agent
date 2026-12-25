"""Fail if the public engine repo contains personal content.

    python scripts/check_public.py [--repo DIR] [--patterns FILE]

Scans every file git would publish (tracked + untracked-not-ignored) for:
  - user home paths (C:\\Users\\<name>, /home/<name>, /Users/<name>, /c/Users/<name>)
  - email addresses (except example/invalid domains and Anthropic's noreply)
  - API keys and private keys (OpenAI/Anthropic/GitHub/HF/AWS/Google/Slack shapes)
  - Tailscale auth/API keys and real tailnet names (<machine>.<tailnet>.ts.net)
  - this machine's own identifiers, read live and never written down: its
    Tailscale IPs, tailnet name and the names/IPs of the other devices on it,
    the computer name, LAN addresses, Wi-Fi name and git email
  - your private strings: one per line in ~/.vaultone/check_patterns.txt
    (strings you have chosen to publish, such as "owner/repo" for the public repo's own
    address, go one per line in ~/.vaultone/check_allow.txt and are skipped)
    (or $VAULTONE_CHECK_PATTERNS). That file stays in your private home, so the
    public repo never contains the strings it is looking for.
  - files that should never be public (.env, keys, tokens, databases, sessions)
  - photo metadata (EXIF/GPS, PNG text) in images
Binary files other than images are scanned as text too, UTF-16 included. Compressed
contents (a zip's files) are not unpacked.
With --history it also scans every commit about to be published (added lines,
author and committer). Exit 1 with a list of findings (masked), 0 when clean.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import subprocess
import sys

PLACEHOLDER = r"(?!(?:public|default|all users|<|\{|%|\$|\.\.\.|you|username|name|user|me|runner|example)\b)"
GENERIC = [
    ("windows home path", re.compile(r"(?i)\b[a-z]:(?:\\\\|\\|/)+users(?:\\\\|\\|/)+" + PLACEHOLDER + r"[^\\/\s\"'`<>|:*?]+")),
    ("posix home path", re.compile(r"(?<![\w.])/(?:home|Users)/" + PLACEHOLDER + r"[A-Za-z0-9_.-]+")),
    ("git-bash home path", re.compile(r"(?i)(?<![\w.])/[a-z]/users/" + PLACEHOLDER + r"[^/\s\"'`]+")),
    ("email address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")),
    ("OpenAI/Anthropic key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Tailscale key", re.compile(r"\btskey-[a-z]+-[A-Za-z0-9-]{10,}")),
    ("tailnet name", re.compile(r"(?i)\b(?!(?:machine|host|device|my-?machine|your-?machine|example|pi|phone)\.)"
                                r"[a-z0-9-]+\.(?!(?:tailnet|tail-?xxxx|example|your-?tailnet|<)[\w-]*\.)"
                                r"[a-z0-9-]+\.ts\.net\b")),
]
BAD_NAMES = re.compile(r"(?i)(^|/)(\.env(\..*)?|.*\.pem|.*\.key|id_(rsa|ed25519|ecdsa)(\.pub)?|gateway_token|"
                       r"check_patterns\.txt|credentials.*\.json|.*\.kdbx|tailscaled\.state|.*\.ovpn|"
                       r".*\.(db|sqlite3?)|filebrowser\.db|soul\.md|sessions/.*)$")
BAD_NAME_OK = re.compile(r"(?i)\.env\.example$|(^|/)templates/|(^|/)tests/fixtures/")
IMAGE = re.compile(r"(?i)\.(png|jpe?g|webp|tiff?|heic)$")
EMAIL_OK = re.compile(r"(?i)@(?:[\w-]+\.)*(?:example\.(?:com|org|net)|invalid|test|localhost)$"
                      r"|^noreply@anthropic\.com$|^git@github\.com$|@users\.noreply\.github\.com$")
MAX_BYTES = 2_000_000


def default_patterns_path() -> str:
    return os.environ.get("VAULTONE_CHECK_PATTERNS") or \
        os.path.join(os.path.expanduser("~"), ".vaultone", "check_patterns.txt")


def load_private(path: str | None) -> list[tuple[str, re.Pattern]]:
    if not path or not os.path.isfile(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            rx = s[3:] if s.startswith("re:") else re.escape(s)
            out.append(("private pattern", re.compile(rx, re.IGNORECASE)))
    return out


def _run(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=120)
        return (r.stdout or b"").decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def machine_values() -> list[tuple[str, str]]:
    """This computer's identifiers, read now and never stored: [(kind, value)]."""
    import json
    import socket
    out = []
    try:
        ts = json.loads(_run(["tailscale", "status", "--json"]) or "{}")
    except ValueError:
        ts = {}
    suffix = (ts.get("MagicDNSSuffix") or "").strip(".")
    if suffix:
        out.append(("your tailnet name", suffix))
    for kind, node in [("this machine on Tailscale", ts.get("Self") or {})] + \
            [("another device on your tailnet", p) for p in (ts.get("Peer") or {}).values()]:
        out += [(kind, ip) for ip in node.get("TailscaleIPs") or []]
        out += [(kind, n) for n in (node.get("HostName"), (node.get("DNSName") or "").split(".")[0]) if n]
    host = socket.gethostname()
    out.append(("computer name", host))
    with contextlib.suppress(OSError):
        out += [("LAN address", a[4][0]) for a in socket.getaddrinfo(host, None, socket.AF_INET)
                if not a[4][0].startswith("127.")]
    m = re.search(r"^\s*SSID\s*:\s*(.+)$", _run(["netsh", "wlan", "show", "interfaces"]), re.M) if os.name == "nt" \
        else None
    ssid = m.group(1).strip() if m else _run(["iwgetid", "-r"]).strip()
    if ssid:
        out.append(("Wi-Fi name", ssid))
    email = _run(["git", "config", "--global", "user.email"]).strip()
    if email and not EMAIL_OK.search(email):
        out.append(("your git email", email))
    seen, keep = set(), []
    for kind, v in out:
        v = v.strip()
        if len(v) >= 4 and v.lower() not in seen and v.lower() not in ("localhost", "iphone", "android", "pixel"):
            seen.add(v.lower())
            keep.append((kind, v))
    return keep


def machine_patterns() -> list[tuple[str, re.Pattern]]:
    return [(kind, re.compile(r"(?<![\w.-])" + re.escape(v) + r"(?![\w-]|\.\d)", re.I)) for kind, v in machine_values()]


def image_metadata(raw: bytes) -> str:
    """What identifying metadata an image carries ('' for none)."""
    if raw[:3] == b"\xff\xd8\xff" and b"Exif\0\0" in raw[:65536]:
        return "EXIF (camera, date, maybe GPS) in a JPEG"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        i, found = 8, []
        while i + 8 <= len(raw):
            n, kind = int.from_bytes(raw[i:i + 4], "big"), raw[i + 4:i + 8]
            if kind in (b"eXIf", b"tEXt", b"iTXt", b"zTXt"):
                found.append(kind.decode())
            if kind == b"IEND":
                break
            i += 12 + n
        return ("PNG metadata chunks: " + ", ".join(sorted(set(found)))) if found else ""
    if raw[:4] == b"RIFF" and b"EXIF" in raw[:65536]:
        return "EXIF in a WebP"
    return ""


def publishable_files(repo: str) -> list[str]:
    r = subprocess.run(["git", "-C", repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                       capture_output=True, check=True)
    return sorted({p for p in r.stdout.decode("utf-8", "replace").split("\0") if p})


def mask(s: str) -> str:
    return s if len(s) <= 6 else s[:4] + "…" + f"[{len(s)} chars]"


def load_allowed(path: str | None = None) -> list[str]:
    path = path or os.environ.get("VAULTONE_CHECK_ALLOW") or os.path.join(os.path.expanduser("~"), ".vaultone",
                                                                          "check_allow.txt")
    try:
        return [ln.strip() for ln in open(path, encoding="utf-8") if ln.strip() and not ln.startswith("#")]
    except OSError:
        return []


ALLOWED: list[str] | None = None


def scan_text(text: str, patterns, allowed: list[str] | None = None) -> list[tuple[int, str, str]]:
    global ALLOWED
    if allowed is None:
        ALLOWED = load_allowed() if ALLOWED is None else ALLOWED
        allowed = ALLOWED
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for a in allowed:                     # published on purpose (e.g. the repo's own owner/name)
            line = re.sub(re.escape(a), "", line, flags=re.IGNORECASE)
        for kind, rx in patterns:
            for m in rx.finditer(line):
                if kind == "email address" and EMAIL_OK.search(m.group(0)):
                    continue
                hits.append((n, kind, m.group(0)))
    return hits


def patterns_for(patterns_path: str | None = None, machine: bool = True) -> list:
    return (GENERIC + load_private(patterns_path if patterns_path is not None else default_patterns_path())
            + (machine_patterns() if machine else []))


def scan(repo: str, patterns_path: str | None = None, machine: bool = True) -> list[dict]:
    patterns = patterns_for(patterns_path, machine)
    findings = []
    for rel in publishable_files(repo):
        p = os.path.join(repo, rel)
        if BAD_NAMES.search(rel) and not BAD_NAME_OK.search(rel):
            findings.append({"file": rel, "line": 0, "kind": "file that should never be public", "match": rel})
        if not os.path.isfile(p) or os.path.getsize(p) > MAX_BYTES:
            continue
        with open(p, "rb") as f:
            raw = f.read()
        if IMAGE.search(rel) and (meta := image_metadata(raw)):
            findings.append({"file": rel, "line": 0, "kind": "photo metadata", "match": meta})
        if IMAGE.search(rel):
            continue
        hits = list(scan_text(raw.decode("utf-8", "replace"), patterns))
        if b"\0" in raw:                         # UTF-16 (PowerShell's default) hides ASCII between NULs
            hits += [h for h in scan_text(raw.replace(b"\0", b"").decode("utf-8", "replace"), patterns) if h not in hits]
        findings += [{"file": rel, "line": n, "kind": kind, "match": mask(match)} for n, kind, match in hits]
    return findings


def scan_history(repo: str, rev_range: str, patterns_path: str | None = None, machine: bool = True) -> list[dict]:
    """Every commit in rev_range (e.g. origin/master..HEAD, or HEAD for all): its
    author/committer and the lines it adds. Deleted secrets stay in history."""
    patterns = patterns_for(patterns_path, machine)
    log = _run(["git", "-C", repo, "log", "-p", "--no-color", "--no-ext-diff", "--format=@@COMMIT %h %an <%ae> | %cn <%ce>",
                *rev_range.split()])
    findings, commit, path = [], "?", "?"
    for line in log.splitlines():
        if line.startswith("@@COMMIT "):
            commit = line.split()[1]
            # GitHub's private address carries the account name, which the repo URL shows anyway
            who = re.sub(r"[\w.+-]+@users\.noreply\.github\.com", "<github noreply>", line.split(" ", 2)[2])
            for _, kind, match in scan_text(who, patterns):
                findings.append({"file": f"commit {commit} (author/committer)", "line": 0, "kind": kind,
                                 "match": mask(match)})
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and not line.startswith("+++"):
            for _, kind, match in scan_text(line[1:], patterns):
                findings.append({"file": f"commit {commit}: {path}", "line": 0, "kind": kind, "match": mask(match)})
    return findings


def history_files(repo: str, rev_range: str) -> list[dict]:
    """Risky file names added by the commits (their contents are scanned line by line)."""
    names = _run(["git", "-C", repo, "log", "--diff-filter=A", "--name-only", "--format=", *rev_range.split()])
    return [{"file": n, "line": 0, "kind": "file that should never be public", "match": n}
            for n in sorted(set(names.split("\n"))) if n and BAD_NAMES.search(n) and not BAD_NAME_OK.search(n)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    ap.add_argument("--patterns", default=None, help="private patterns file")
    ap.add_argument("--history", metavar="RANGE", help="also scan these commits, e.g. origin/master..HEAD or HEAD")
    ap.add_argument("--no-machine", action="store_true", help="skip this computer's live identifiers")
    ap.add_argument("--history-only", action="store_true", help="only the commits (a pre-push hook: the checkout "
                                                                     "may be another branch)")
    a = ap.parse_args(argv)
    found = [] if a.history_only else scan(a.repo, a.patterns, machine=not a.no_machine)
    if a.history:
        found += scan_history(a.repo, a.history, a.patterns, machine=not a.no_machine)
        found += list(history_files(a.repo, a.history))
    for f in found:
        print(f"{f['file']}:{f['line']}: {f['kind']}: {f['match']}")
    print(f"{len(found)} finding(s)" + ("" if found else " — clean"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
