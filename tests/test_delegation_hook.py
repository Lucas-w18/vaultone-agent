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
    for command, want in (("cat .env", "deny"), ("cd x && git push", "ask"), ("cat .env.local | sort", "deny"), ("node -e 'process.environ'", ""), ("npm test", "")):
        assert ask(tmp_path, "Bash", command=command)[0] == want, command
    (tmp_path / "DELEGATION.md").write_text("## Do\n", encoding="utf-8")
    settings.write_text("{ // a comment\n}", encoding="utf-8")
    assert plug.on(str(tmp_path), ["claude"], both) == 1 and settings.read_text(encoding="utf-8") == "{ // a comment\n}"    # what it can't read it does not touch
    assert (tmp_path / "DELEGATION.md").read_text(encoding="utf-8") == "## Do\n" and plug.on(str(tmp_path), ["cursor"], both) == 1
