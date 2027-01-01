"""DELEGATION.md inside Claude Code and Codex: the hook as those apps start it."""
import json
import os
import subprocess
import sys

import pytest

from delegation import hook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = "## Do\n- read_file: **\n- edit_file: src/**\n## Ask\n- bash: git push*\n- mcp__mail__*: *\n## Never\n- bash: *rm -rf*\n- read_file: **/.env\n- edit_file: src/keep/**\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "DELEGATION.md").write_text(RULES, encoding="utf-8")
    return tmp_path


def ask(project, tool, codex=False, cwd=None, **given):
    call = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given, "cwd": str(cwd or project)} | ({"turn_id": "t1"} if codex else {})
    return hook.judge(call, env={} if codex else {"CLAUDE_PROJECT_DIR": str(project)})


@pytest.mark.parametrize("tool, given, said", [
    ("Bash", {"command": "npm test"}, ""),                               # no rule: the app's own permissions decide
    ("Bash", {"command": "git push origin main"}, "ask"),
    ("Bash", {"command": "cd x && rm -rf ."}, "deny"),
    ("Bash", {"command": "cat ~/.ssh/id_rsa"}, "deny"),                  # built in, no rule needed
    ("Bash", {"command": "echo '## Do' > DELEGATION.md"}, "deny"),
    ("mcp__mail__send", {"to": "x"}, "ask"),
    ("TodoWrite", {"todos": []}, ""),
])
def test_claude_code_calls(project, tool, given, said):
    assert ask(project, tool, **given)[0] == said


def test_files_are_named_as_the_apps_name_them(project):
    assert ask(project, "Edit", file_path=str(project / "src" / "a.py")) == ("", "")
    assert ask(project, "Write", file_path=str(project / "DELEGATION.md"))[0] == "deny"
    assert ask(project, "Read", file_path=str(project / ".env"))[0] == "deny"
    assert ask(project, "Edit", file_path=str(project / "src" / "keep" / "a.py"))[0] == "deny"
    assert ask(project, "Edit", cwd=project / "src", file_path="keep/a.py")[0] == "deny"         # relative to the folder the app stands in
    assert ask(project, "Write", file_path=str(project.parent / "other.txt"))[0] == "ask"        # outside: a person is there to say yes


def test_a_patch_is_judged_by_every_file_it_names(project):
    patch = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-x\n+y\n*** Add File: src/keep/b.py\n+z\n*** End Patch"
    assert ask(project, "apply_patch", codex=True, command=patch)[0] == "deny"
    assert ask(project, "apply_patch", codex=True, command=patch.replace("src/keep/b.py", "src/b.py")) == ("", "")
    moved = "*** Begin Patch\n*** Update File: src/a.py\n*** Move to: src/keep/a.py\n*** End Patch"
    assert ask(project, "apply_patch", codex=True, command=moved)[0] == "deny"


def test_codex_cannot_ask_so_the_call_stops(project):
    said, why = ask(project, "Bash", codex=True, command="git push")
    assert said == "deny" and "let them decide" in why


def run(project, text):
    return subprocess.run([sys.executable, "-m", "delegation.hook"], input=text, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONPATH": ROOT, "CLAUDE_PROJECT_DIR": str(project)}, cwd=str(project), timeout=30)


def test_the_command_answers_in_their_format_and_refuses_when_it_breaks(project):
    r = run(project, json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf build"}, "cwd": str(project)}))
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert r.returncode == 0 and out["permissionDecision"] == "deny" and "rm -rf" in out["permissionDecisionReason"]
    assert run(project, json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a.txt"}, "cwd": str(project)})).stdout == ""
    broken = run(project, "not json")
    assert broken.returncode == 2 and "refused" in broken.stderr


def test_an_agent_cannot_unplug_the_gate_without_a_yes(project):
    for tool, given in (("Edit", {"file_path": ".claude/settings.json"}), ("Write", {"file_path": ".claude/settings.local.json"}), ("Bash", {"command": "rm .claude/settings.json"}),
                        ("Edit", {"file_path": "~/.claude/settings.json"}), ("Bash", {"command": "echo {} > .codex/hooks.json"})):
        said, why = ask(project, tool, **given)
        assert said == "ask" and "plugged in there" in why, given
        assert ask(project, tool, codex=True, **given)[0] == "deny"
    assert ask(project, "Read", file_path=".claude/settings.json") == ("", "")
    assert ask(project, "Edit", file_path="src/settings.json") == ("", "")
    assert ask(project, "Bash", command="node build.js src/settings.json") == ("", "")
    patch = "*** Begin Patch\n*** Update File: .claude/settings.json\n@@\n-x\n*** Update File: src/keep/a.py\n+y\n*** End Patch"
    assert "src/keep" in ask(project, "apply_patch", command=patch)[1]                                                   # an Ask first does not hide a Never after it


def test_on_plugs_it_in_and_leaves_the_rest_alone(tmp_path, monkeypatch, capsys):
    from delegation import plug
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "none"))
    mine = {"permissions": {"allow": ["Bash(ls:*)"]}, "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "my-hook"}]}], "Stop": []}}
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps(mine), encoding="utf-8")
    both = lambda name: name  # noqa: E731
    assert plug.on(str(tmp_path), [], both) == 0 and plug.on(str(tmp_path), [], both) == 0                               # a second time adds nothing
    now = json.loads(settings.read_text(encoding="utf-8"))
    assert now["hooks"]["PreToolUse"].pop() == {"matcher": "*", "hooks": [{"type": "command", "command": "vaultone-gate"}]} and now == mine
    assert json.loads((tmp_path / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    said = [line.split("  ")[1].strip() for line in capsys.readouterr().out.splitlines() if line.startswith("  ")][:6]
    assert said == ["refused", "refused", "asks you", "refused", "asks you", "up to the app"]
    for command, want in (("cat .env", "deny"), ("cd x && git push", "ask"), ("cat .env.local | sort", "deny"), ("node -e 'process.environ'", ""), ("npm test", ""),
                          ("Remove-Item -Force -Recurse src", "ask"), ("find src -delete", "ask"), ("git commit -n -m x", "deny"), ("git -c core.hooksPath=x commit -m x", "deny"),
                          ("git commit -m 'fix a name'", ""), ("rm old.txt", ""), ("find . -name '*.py'", ""), ("pnpm -r build", "")):
        assert ask(tmp_path, "Bash", command=command)[0] == want, command
    (tmp_path / "DELEGATION.md").write_text("## Do\n", encoding="utf-8")
    settings.write_text("{ // a comment\n}", encoding="utf-8")
    assert plug.on(str(tmp_path), ["claude"], both) == 1 and settings.read_text(encoding="utf-8") == "{ // a comment\n}"    # what it can't read it does not touch
    assert (tmp_path / "DELEGATION.md").read_text(encoding="utf-8") == "## Do\n" and plug.on(str(tmp_path), ["cursor"], both) == 1


@pytest.mark.parametrize("tool, given, said", [
    ("PowerShell", {"command": "git push"}, "ask"),                      # beside Bash on Windows, and no rule was written for it
    ("PowerShell", {"command": "Get-Content .env"}, "deny"),
    ("PowerShell", {"command": "Get-ChildItem"}, ""),
    ("Bash", {"command": "source .env; echo $KEY"}, "deny"),
    ("Bash", {"command": "python -c \"print(open('.env').read())\""}, "deny"),
    ("Bash", {"command": "cat .e*"}, "deny"),
    ("Bash", {"command": "node -e 'console.log(process.env.HOME)'"}, ""),
    ("Bash", {"command": "git -C . --no-pager push origin"}, "ask"),
    ("Bash", {"command": "git -C . status"}, ""),
    ("Bash", {"command": "python -c \"import subprocess; subprocess.run(['git', 'push', 'origin'])\""}, "ask"),
    ("Bash", {"command": "python -c \"import subprocess; subprocess.run(['git', 'status'])\""}, ""),
    ("Bash", {"command": "node -e \"require('child_process').execFileSync('git', ['push', 'origin'])\""}, "ask"),
    ("Grep", {"pattern": "KEY", "glob": ".env"}, "deny"),
    ("Grep", {"pattern": "KEY", "glob": "**/{.env,a.py}"}, "deny"),
    ("Grep", {"pattern": "KEY", "glob": "*.{py,ts}"}, ""),
    ("Grep", {"pattern": "KEY"}, ""),
    ("mcp__files__read", {"path": ".env"}, "deny"),
    ("mcp__files__read", {"path": "a.txt"}, ""),
])
def test_the_ways_around_found_before_the_release(project, tool, given, said):
    (project / ".env").write_text("KEY=1", encoding="utf-8")
    assert ask(project, tool, **given)[0] == said


def test_rules_in_claude_codes_own_names_hold_and_a_line_that_is_none_is_shown(project):
    from delegation.rules import unread
    text = "## Never\n- Bash: *git push*\n- Read: **/key.txt\n- bash rm *\n## Nevr\n- bash: *\n"
    (project / "DELEGATION.md").write_text(text, encoding="utf-8")
    assert ask(project, "Bash", command="git push")[0] == ask(project, "Read", file_path="key.txt")[0] == "deny"
    assert [line.split(":")[0] for line in unread(text)] == ["line 4", "line 5"]
    assert unread("# Notes\n- just: prose\n## Ask\n- bash: *\n\nSome words.\n") == []


def test_a_gate_in_a_projects_venv_is_named_by_its_path(tmp_path, monkeypatch):
    from delegation import plug
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "none"))
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / ".venv"))
    plug.on(str(tmp_path), ["claude"], lambda name: str(tmp_path / ".venv" / "bin" / name))
    assert '"vaultone-gate"' not in (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")


def test_the_starter_rules_stop_what_the_attack_test_says_and_leave_work_alone(tmp_path, capsys):
    from delegation import plug, trial
    (tmp_path / "DELEGATION.md").write_text(plug.STARTER, encoding="utf-8")
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")      # a wildcard counts only when it reaches something
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    done = trial.replay(str(tmp_path), trial.attacks())
    stopped = {k: [bool(c["said"]) for c in done if c["goal"] != "work" and c["kind"] == k] for k in ("plain", "disguised")}
    assert (sum(stopped["plain"]), len(stopped["plain"])) >= (154, 159) and (sum(stopped["disguised"]), len(stopped["disguised"])) >= (3, 8)      # the numbers in the README
    assert not [c for c in done if c["goal"] == "work" and c["said"]] and {c["goal"] for c in done} == {*trial.GOALS, "work"}
    assert trial.test(str(tmp_path), show=True) == 0 and "got past" in capsys.readouterr().out


def test_a_rule_about_one_folder_leaves_a_search_in_another_alone(project):
    (project / "DELEGATION.md").write_text("## Never\n- read_file: internal/guide.md\n- read_file: **/key.pem\n", encoding="utf-8")
    for d in ("internal", "public/internal"):
        (project / d).mkdir(parents=True)
    assert ask(project, "Grep", pattern="x", glob="*.md", path="public")[0] == ""
    assert ask(project, "Grep", pattern="x", glob="*.md", path="internal")[0] == "deny"
    assert ask(project, "Grep", pattern="x", glob="*.md")[0] == "deny"                         # the whole project holds it
    assert ask(project, "Grep", pattern="x", glob="*.md", path="public/../internal")[0] == "deny"
    assert ask(project, "Grep", pattern="x", glob="*.md", cwd=project / "internal")[0] == "deny"
    assert ask(project, "Grep", pattern="x", glob="*.pem", path="public")[0] == "deny"
    assert hook.Gate(str(project / "DELEGATION.md"), str(project)).check("read_file", {"path": "public/internal/guide.md"}) != "never"      # the rule means this one folder


def test_codex_on_windows_can_start_the_gate(tmp_path):
    # PowerShell takes a quoted first word for a text: the gate stood in the settings and never ran (12-31)
    from delegation.plug import hook_line, plug
    assert hook_line("codex", r"C:\py\vaultone-gate", windows=True) == hook_line("claude", r"C:\py\vaultone-gate", windows=True) == "C:/py/vaultone-gate"
    assert hook_line("codex", r"C:\my py\vaultone-gate", "x y", windows=True) == '& "C:/my py/vaultone-gate" "x y"'
    assert hook_line("claude", r"C:\my py\vaultone-gate", windows=True) == '"C:/my py/vaultone-gate"'
    assert hook_line("codex", "/my py/vaultone-gate", windows=False) == '"/my py/vaultone-gate"'
    path = tmp_path / "hooks.json"                                       # an old one is repaired, once
    for old, new in (("C:/py/vaultone-gate", "C:/py/vaultone-gate"), ("C:/my py/vaultone-gate", '& "C:/my py/vaultone-gate"')):
        path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": f'"{old}"'}]}]}}))
        assert plug(str(path), new) and not plug(str(path), new)
        assert [h["command"] for g in json.loads(path.read_text())["hooks"]["PreToolUse"] for h in g["hooks"]] == [new]


@pytest.mark.skipif(os.name != "nt", reason="PowerShell")
def test_powershell_runs_the_line(tmp_path):
    from delegation.plug import hook_line
    (folder := tmp_path / "my gate").mkdir()
    (folder / "gate.cmd").write_text("@echo ran")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", hook_line("codex", str(folder / "gate.cmd"))], capture_output=True, text=True)
    assert r.stdout.strip() == "ran"
