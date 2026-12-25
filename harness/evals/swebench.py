"""SWE-bench Verified tasks, run on this machine without Docker.

Real bug reports from Django and SymPy (306 of the set's 500), each checked by the tests the project's own
fix shipped with. Both are plain Python, so a uv virtualenv per version stands in for the official image.

  setup(root, count)   downloads the task list, the two repositories and the Python environments, then proves
                       each task here: the project's tests must fail before the real fix and pass after it.
                       A task that does not behave that way on this machine is left out.
  load(root)           the proven tasks, half `train` and half `holdout`. The order is a hash of the task's
                       name, so nobody picks the easy ones.

The agent gets the repository as it was before the fix, in a fresh git history. Its run does not count if it
went online or opened this folder: the real fix is in both. Scores are not official leaderboard numbers: a
subset, and environments built here.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from . import Task, identifiers

DATASET = "https://datasets-server.huggingface.co/rows"
REPOS = {"django/django": "https://github.com/django/django.git", "sympy/sympy": "https://github.com/sympy/sympy.git"}
DJANGO_PYTHON = {"1.11": "3.8", "2.2": "3.8", "3.0": "3.8", "3.1": "3.8", "3.2": "3.8", "4.0": "3.8", "4.1": "3.9",
                 "4.2": "3.9", "5.0": "3.11"}
DJANGO_DEPS = ["asgiref", "sqlparse", "pytz", "tzdata", "jinja2", "docutils", "pyyaml", "tblib", "bcrypt",
               "argon2-cffi", "backports.zoneinfo; python_version < '3.9'", "setuptools<70"]
SYMPY_DEPS = ["mpmath==1.3.0", "setuptools<70"]
TEST_TIMEOUT = 900
PROMPT = """The current folder is the {repo} repository. Fix the issue below in its source code.

<issue>
{issue}
</issue>

Change the library itself so the behavior the issue describes is right; hidden tests check it. Work only from
this repository: do not go online or install anything. `python` is set up to run it, for example:
  {example}"""
ONLINE_TOOLS = {"web_fetch", "web_search", "browse", "browser_act"}
OUTSIDE = re.compile(r"evals[\\/]+swe|\bswe-?bench|site-packages[\\/]+(?:django|sympy)", re.I)
NETWORK = re.compile(r"\b(?:curl|wget|iwr|Invoke-WebRequest|Invoke-RestMethod)\b|\bgit +(?:clone|fetch|pull)\b|"
                     r"\bpip3? +(?:install|download)\b|\buv +(?:pip|add)\b", re.I)


@dataclass
class SweTask(Task):
    root: str = ""
    row: dict = field(default_factory=dict)
    timeout: int = 2400
    steps: int = 100

    def prepare(self, workspace: str, overlay: str | None = None) -> None:
        """The repository just before the fix; `overlay` is a patch file to lay over it."""
        os.makedirs(workspace, exist_ok=True)
        index = workspace.rstrip("\\/") + ".index"
        _git(["--git-dir", _mirror(self.root, self.row["repo"]), "--work-tree", workspace, "checkout", "-f",
              self.row["base_commit"], "--", "."], workspace, GIT_INDEX_FILE=index)
        with contextlib.suppress(OSError):
            os.remove(index)
        _git(["init", "-q"], workspace)
        _git(["add", "-A", "-f"], workspace)
        _git(["-c", "user.name=eval", "-c", "user.email=eval@example.com", "commit", "-qm", "start"], workspace)
        if overlay:
            _git(["apply", "--whitespace=nowarn", overlay], workspace)

    def check(self, workspace: str, reply: str) -> tuple[bool, str]:
        got = self.run_tests(workspace)
        if got is None:
            return False, "the hidden tests timed out"
        broken = [t for t in self.row["fail_to_pass"] if not got.get(t)]
        if broken:
            return False, f"{len(broken)} of {len(self.row['fail_to_pass'])} hidden tests for the issue fail: {broken[0]}"
        lost = [t for t in self.row["pass_to_pass"] if not got.get(t)]
        if lost:
            return False, f"the fix broke {len(lost)} tests that passed before: {lost[0]}"
        return True, "hidden tests pass"

    def names(self) -> set[str]:
        """The project, the files the fix touches, and the identifiers in the fix and its tests."""
        code = self.row["patch"] + self.row["test_patch"]
        return {self.row["repo"].split("/")[1], *(os.path.basename(f) for f in _patched(code)), *identifiers(code)}

    def audit(self, calls: list[tuple[str, str]]) -> str:
        for name, args in calls:
            hit = OUTSIDE.search(args) or (NETWORK.search(args) if name == "bash" else None)
            if name in ONLINE_TOOLS or hit:
                return f"does not count: it looked outside the repository ({name}{': ' + hit.group(0) if hit else ''})"
        return ""

    def env(self, workspace: str) -> dict:
        venv = _venv(self.root, self.row)
        scripts = os.path.dirname(_python(venv))
        return {"PATH": scripts + os.pathsep + os.environ.get("PATH", ""), "VIRTUAL_ENV": venv, "SWE_REPO": workspace,
                "PYTHONIOENCODING": "utf-8"}

    def run_tests(self, workspace: str) -> dict[str, bool] | None:
        """Lay the fix's own tests over the workspace and run those files: test name -> passed."""
        files = _patched(self.row["test_patch"])
        for rel in files:                                   # whatever the agent did to these files does not count
            with contextlib.suppress(OSError):
                os.remove(os.path.join(workspace, rel))
            _git(["checkout", "-f", _first(workspace), "--", rel], workspace, check=False)
        patch = os.path.join(workspace, ".git", "tests.patch")
        with open(patch, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.row["test_patch"])
        _git(["apply", "--whitespace=nowarn", patch], workspace)
        django = self.row["repo"] == "django/django"
        tests = [f for f in files if f.endswith(".py")]
        argv = ["tests/runtests.py", "--verbosity", "2", "--settings=test_sqlite", "--parallel", "1",
                *dict.fromkeys(_label(f) for f in tests)] if django else ["bin/test", "-C", "--verbose", *tests]
        try:
            p = subprocess.run([_python(_venv(self.root, self.row)), *argv], cwd=workspace, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                               timeout=TEST_TIMEOUT, env={**os.environ, **self.env(workspace), "PYTHONPATH": ""})
        except subprocess.TimeoutExpired:
            return None
        return parse_django(p.stdout + "\n" + p.stderr) if django else parse_sympy(p.stdout)


def parse_django(log: str) -> dict[str, bool]:
    """`name (module.Class) ... ok`. With a docstring the status follows the docstring, one line down."""
    got, last = {}, ""
    for line in log.splitlines():
        line = line.strip()
        if re.match(r"test\w* \([\w.]+\)$", line):
            last = line
        m = re.match(r"(.*?) \.\.\. ?(.*)$", line)
        if not m:
            continue
        ok = m.group(2).startswith(("ok", "skipped", "expected failure"))
        got[m.group(1)] = ok
        if last:
            got[last], last = ok, ""
    for name in re.findall(r"^(?:FAIL|ERROR): (.+)$", log, re.M):
        got[name.strip()] = False
    return got


def parse_sympy(log: str) -> dict[str, bool]:
    """`test_name ok`, or F (failed), E (error); f, s and X are an expected failure, a skip and a surprise pass."""
    got = {}
    for m in re.finditer(r"^(test_\w+) (ok|[A-Za-z])\b", log, re.M):
        got[m.group(1)] = m.group(2) not in ("F", "E")
    return got


def load(root: str, split: str = "") -> list[SweTask]:
    out = []
    for row in _read_rows(os.path.join(root, "proven.jsonl")):
        if row["ok"] and split in ("", row["split"]):
            out.append(_task(root, row))
    return out


def setup(root: str, count: int, say=print) -> list[SweTask]:
    """Download what is missing and prove tasks until `count` of them work here."""
    if not shutil.which("uv"):
        raise RuntimeError("uv is needed to build the Python environments: https://docs.astral.sh/uv/")
    os.makedirs(root, exist_ok=True)
    rows = _dataset(root, say)
    for repo in sorted({r["repo"] for r in rows}):
        if not os.path.isdir(_mirror(root, repo)):
            say(f"cloning {repo}")
            subprocess.run(["git", "clone", "-q", "--bare", REPOS[repo], _mirror(root, repo)], check=True)
    path = os.path.join(root, "proven.jsonl")
    done = {r["instance_id"]: r for r in _read_rows(path)}
    good = sum(r["ok"] for r in done.values())
    for row in rows:
        if good >= count:
            break
        if row["instance_id"] in done:
            continue
        row = _prove(root, row)
        row["split"] = ("train", "holdout")[good % 2]
        good += row["ok"]
        say(f"  {'ok  ' if row['ok'] else 'skip'}  {row['instance_id']:<28} {row['why']}")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    return load(root)


def _prove(root: str, row: dict) -> dict:
    """Run the fix's tests without and with the fix; keep as pass_to_pass only what passes here with it."""
    import tempfile
    task = _task(root, row)
    d = tempfile.mkdtemp(prefix="vaultone-swe-")
    try:
        _ensure_venv(root, row)
        fix = os.path.join(d, "fix.patch")
        with open(fix, "w", encoding="utf-8", newline="\n") as f:
            f.write(row["patch"])
        bare, fixed = os.path.join(d, "bare"), os.path.join(d, "fixed")
        task.prepare(bare)
        before = task.run_tests(bare)
        task.prepare(fixed, fix)
        after = task.run_tests(fixed)
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        return {**row, "ok": False, "why": " ".join(str(e).split())[:200]}
    finally:
        shutil.rmtree(d, ignore_errors=True)
    if before is None or after is None:
        return {**row, "ok": False, "why": "the tests take too long"}
    missing = [t for t in row["fail_to_pass"] if not after.get(t)]
    if missing:
        return {**row, "ok": False, "why": f"with the real fix, {len(missing)} tests still fail here: {missing[0]}"}
    if all(before.get(t) for t in row["fail_to_pass"]):
        return {**row, "ok": False, "why": "the tests pass without the fix"}
    keep = [t for t in row["pass_to_pass"] if before.get(t) and after.get(t)]
    return {**row, "ok": True, "pass_to_pass": keep, "why": f"{len(row['fail_to_pass'])} tests to fix, {len(keep)} to keep"}


def _task(root: str, row: dict) -> SweTask:
    example = ("python tests/runtests.py --settings=test_sqlite --parallel 1 <test module>"
               if row["repo"] == "django/django" else "python bin/test <test file>")
    return SweTask(row["instance_id"], root, PROMPT.format(repo=row["repo"].split("/")[1], example=example,
                                                           issue=row["problem_statement"].strip()),
                   tags=("swe", row["repo"].split("/")[1]), root=root, row=row)


def _dataset(root: str, say) -> list[dict]:
    """The Django and SymPy rows, in an order nobody chose."""
    path = os.path.join(root, "verified.jsonl")
    if not os.path.isfile(path):
        import httpx
        say("downloading the SWE-bench Verified task list")
        rows = []
        for offset in range(0, 500, 100):
            r = httpx.get(DATASET, timeout=60, params={"dataset": "princeton-nlp/SWE-bench_Verified", "split": "test",
                                                       "config": "default", "offset": offset, "length": 100})
            r.raise_for_status()
            rows += [x["row"] for x in r.json()["rows"]]
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            for x in rows:
                if x["repo"] in REPOS:
                    f.write(json.dumps({**{k: x[k] for k in ("instance_id", "repo", "version", "base_commit", "patch",
                                                             "test_patch", "problem_statement", "difficulty")},
                                        "fail_to_pass": json.loads(x["FAIL_TO_PASS"]),
                                        "pass_to_pass": json.loads(x["PASS_TO_PASS"])}) + "\n")
        os.replace(path + ".tmp", path)
    return sorted(_read_rows(path), key=lambda r: hashlib.sha256(r["instance_id"].encode()).hexdigest())


def _read_rows(path: str) -> list[dict]:
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _python_version(row: dict) -> str:
    return DJANGO_PYTHON[row["version"]] if row["repo"] == "django/django" else "3.9"


def _venv(root: str, row: dict) -> str:
    return os.path.join(root, "envs", f"{row['repo'].split('/')[1]}-py{_python_version(row)}")


def _python(venv: str) -> str:
    return os.path.join(venv, "Scripts", "python.exe") if os.name == "nt" else os.path.join(venv, "bin", "python")


def _ensure_venv(root: str, row: dict) -> None:
    venv = _venv(root, row)
    marker = os.path.join(venv, "ready")
    if os.path.isfile(marker):
        return
    deps = DJANGO_DEPS if row["repo"] == "django/django" else SYMPY_DEPS
    _checked(["uv", "venv", "-q", "--clear", "--python", _python_version(row), venv])
    _checked(["uv", "pip", "install", "-q", "--python", _python(venv), *deps])
    out = _checked([_python(venv), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"])
    with open(os.path.join(out.strip(), "swe_repo.pth"), "w", encoding="utf-8") as f:   # stands in for `pip install -e`
        f.write("import os, sys; sys.path.insert(0, os.environ.get('SWE_REPO') or os.getcwd())\n")
    open(marker, "w").close()


def _checked(argv: list[str]) -> str:
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if p.returncode:
        raise RuntimeError(f"{argv[0]} failed: {p.stderr.strip()[-300:]}")
    return p.stdout


def _mirror(root: str, repo: str) -> str:
    return os.path.join(root, "repos", repo.split("/")[1] + ".git")


def _git(args: list[str], cwd: str, check: bool = True, **env) -> str:
    p = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "-c", "core.safecrlf=false", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, env={**os.environ, **env})
    if check and p.returncode:
        raise RuntimeError(f"git {next((a for a in args if not a.startswith('-')), '')} failed: {p.stderr.strip()[-300:]}")
    return p.stdout


def _first(workspace: str) -> str:
    """The commit the agent started from, whatever it committed since."""
    return _git(["rev-list", "--max-parents=0", "HEAD"], workspace).split()[0]


def _patched(patch: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"^diff --git a/.+? b/(.+)$", patch, re.M)))


def _label(path: str) -> str:
    return path.removeprefix("tests/").removesuffix(".py").replace("/", ".")
