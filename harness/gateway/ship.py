"""From a chat's changes to a commit and a pull request, and what came back: failed checks and comments. Git and GitHub's own `gh`, signed in by the person."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .. import helper

QUIET = dict(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1")
LOG = 6000


def _git(cwd, *args):
    return helper._git(cwd, *args, **QUIET).decode("utf-8", "replace").strip()


def _gh(cwd, *args):
    done = subprocess.run([shutil.which("gh"), *args], cwd=cwd, capture_output=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, env={**os.environ, **QUIET}, timeout=60)
    if done.returncode:
        raise ValueError(done.stderr.strip() or "GitHub's gh said no.")
    return done.stdout.strip()


def _branch(cwd):
    return _git(cwd, "branch", "--show-current")


def _trunk(cwd):
    try:
        return _git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    except ValueError:
        return ""


def _slug(text):
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:6]) or "change"


def check(message, files, allowed):
    if not isinstance(message, str) or not message.strip():
        raise ValueError("Say in one line what changed.")
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files) or not set(files) <= set(allowed):
        raise ValueError("Tick at least one changed file.")


def commit(cwd, message, files, allowed):
    """`files` only, whatever else is changed or staged in the folder: the person's own work in progress stays as it is."""
    check(message, files, allowed)
    if any((Path(cwd) / f).is_dir() for f in files):
        raise ValueError("A selected file is now a folder. Check the changes again.")
    paths = [":(literal)" + f for f in files]
    # Stage against a copy under Git's index lock. A failed hook must leave even partial staging intact.
    index = Path(_git(cwd, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    if not index.exists():
        _git(cwd, "read-tree", "--empty")          # a project where nothing was ever added has no index to copy
    lock = index.with_name(index.name + ".lock")
    out = lock.open("xb")
    try:
        with out, index.open("rb") as src:
            shutil.copyfileobj(src, out)
        # Git trusts an entry older than its index. A newer copy hid an edit of the same length made in the second of the last commit.
        shutil.copystat(index, lock)
        env = dict(GIT_INDEX_FILE=str(lock), **QUIET)
        helper._git(cwd, "add", "-A", "--", *paths, **env)
        # Replacing a directory with a file (or the reverse) implicitly deletes the conflicting paths.
        removed = helper._git(cwd, "diff", "--cached", "--no-renames", "--diff-filter=D", "--name-only", "-z", **env)
        for name in set(removed.decode().split("\0")) - set(files) - {""}:
            if any(name.startswith(f + "/") or f.startswith(name + "/") for f in files):
                raise ValueError(f"That would also delete {name}. Check the changes again.")
        helper._git(cwd, "commit", "-q", "-m", message.strip(), "--", *paths, **env)
        lock.replace(index)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise
    return {"ok": True, "commit": _git(cwd, "rev-parse", "--short", "HEAD"), "branch": _branch(cwd)}


def pull_request(cwd, message, files, allowed, *, base=None):
    if "origin" not in _git(cwd, "remote").split():
        raise ValueError("This project has no address to push to yet (git remote add origin ...).")
    if files:
        check(message, files, allowed)
    if base:
        # The copy shows everything since it branched, including commits which a push would send wholesale.
        history = helper._git(cwd, "log", "--format=", "--name-only", "--no-renames", "-z", f"{base}..HEAD")
        committed = set(history.decode().split("\0")) - {""}
        if not committed.issubset(files or []):
            raise ValueError("The copy has commits with unticked files. A push would include them.")
        if committed and not _git(cwd, "status", "--porcelain", "--", *[":(literal)" + f for f in files]):
            files = []
    original = branch = _branch(cwd)
    trunk = _trunk(cwd)
    if not branch or branch == trunk or branch in ("main", "master"):
        # Before the commit: a pull request never leaves one on the main line.
        before = _git(cwd, "rev-parse", "HEAD")
        first = f"vaultone/{_slug(message or '')}"
        names = _git(cwd, "branch", "--list", "--format=%(refname:short)").splitlines()
        branch = next(b for n in range(1, 1000) if (b := first if n == 1 else f"{first}-{n}") not in names)
    try:
        if branch != original:
            _git(cwd, "switch", "-q", "-c", branch)
        if files:
            commit(cwd, message, files, allowed)
        _git(cwd, "push", "-q", "-u", "origin", branch)
    except (OSError, ValueError, subprocess.SubprocessError):
        if branch != original and _branch(cwd) == branch and _git(cwd, "rev-parse", "HEAD") == before:
            try:
                _git(cwd, "switch", "-q", *([original] if original else ["--detach", before]))
            finally:
                # A post-checkout hook can fail after Git already switched back.
                if _branch(cwd) == original:
                    _git(cwd, "branch", "-d", branch)
        raise
    url = re.sub(r"^(?:git@github\.com:|ssh://git@github\.com/|https://(?:[^@/]+@)?github\.com/)(.+?)(?:\.git)?$", r"https://github.com/\1",
                 _git(cwd, "remote", "get-url", "origin"))
    if not url.startswith("https://github.com/"):
        return {"ok": True, "branch": branch, "url": ""}
    if not shutil.which("gh"):
        return {"ok": True, "branch": branch, "url": f"{url}/pull/new/{branch}"}
    title, _, body = (message or _git(cwd, "log", "-1", "--format=%s")).strip().partition("\n")
    try:
        made = _gh(cwd, "pr", "create", "--title", title, "--body", body.strip(), "--head", branch).splitlines()[-1]
    except ValueError as exc:
        if "already exists" not in str(exc):
            raise
        made = json.loads(_gh(cwd, "pr", "view", branch, "--json", "url"))["url"]
    return {"ok": True, "branch": branch, "url": made}


def _log(cwd, link):
    run = re.search(r"/actions/runs/(\d+)", link or "")
    try:
        return _gh(cwd, "run", "view", run[1], "--log-failed")[-LOG:] if run else ""
    except (ValueError, subprocess.SubprocessError):
        return ""


def feedback(cwd):
    """The pull request of this branch: its checks, and a message with what failed and what people wrote, for the person to read and send."""
    if not shutil.which("gh"):
        raise ValueError("This needs GitHub's gh (cli.github.com), signed in.")
    pr = json.loads(_gh(cwd, "pr", "view", "--json", "url,number,state,statusCheckRollup,reviews,comments"))
    checks = [dict(name=c.get("name") or c.get("context", ""), link=c.get("detailsUrl") or c.get("targetUrl", ""),
                   state=(c.get("conclusion") or c.get("state") or c.get("status") or "").lower()) for c in pr["statusCheckRollup"]]
    failed = [c for c in checks if c["state"] in ("failure", "error", "timed_out", "startup_failure")]
    said = [f'{c["author"]["login"]}: {c["body"]}' for c in pr["reviews"] + pr["comments"] if c["body"].strip()]
    said += [f'{c["user"]["login"]} on {c["path"]}:{c.get("line") or c.get("original_line") or ""}: {c["body"]}'
             for c in json.loads(_gh(cwd, "api", f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/comments?per_page=100"))]
    parts = [f'The check "{c["name"]}" failed.\n{_log(cwd, c["link"])}'.strip() for c in failed]
    if said:
        parts.append("Comments on the pull request:\n" + "\n".join("- " + s for s in said))
    return dict(url=pr["url"], state=pr["state"].lower(), checks=[dict(name=c["name"], state=c["state"]) for c in checks],
                text="\n\n".join(parts) and "Fix what came back on the pull request.\n\n" + "\n\n".join(parts))


def names(summary):
    return [s[2:] for s in summary if not s.startswith("left out ")]


def about(cwd):
    return dict(branch=_branch(cwd), origin="origin" in _git(cwd, "remote").split()) if (Path(cwd) / ".git").exists() else dict(branch="", origin=False)


def tasks(cwd):
    if not shutil.which("gh"):
        raise ValueError("This needs GitHub's gh (cli.github.com), signed in.")
    rows = []
    for kind, more in (("issue", []), ("pr", ["--json", "number,title,body,url,author,headRefName"])):
        found = json.loads(_gh(cwd, kind, "list", "--limit", "50", *(more or ["--json", "number,title,body,url,author"])))
        rows += [dict(kind=kind, number=t["number"], title=t["title"], url=t["url"], by=t["author"]["login"], body=t["body"][:LOG],
                      branch=t.get("headRefName", "")) for t in found]
    return {"tasks": rows}
