"""Persistent app turns with the same fake CLIs as the terminal helper."""
import json
import os
import sys
import threading
import time
import tomllib
from pathlib import Path

import pytest

from harness import cloud, helper, helper_hook, wall
from harness.gateway import Gateway, GatewayError, cloud_chat
from harness.models.types import Response
from tests.test_gateway import ev, make_gw, project, server  # noqa: F401
from tests.test_helper import CLAUDE, FAKE, git


@pytest.fixture
def apps(monkeypatch, tmp_path):
    files = {}
    for name, src in (("codex", FAKE), ("claude", CLAUDE)):
        script = tmp_path / (name + ".py")
        script.write_text(src, encoding="utf-8")
        files[name] = str(script)
    monkeypatch.setattr(cloud_chat, "installed", lambda: files)
    process = helper.process
    monkeypatch.setattr(helper, "process", lambda folder, job, app, exe, ask, **kw:
                        process(folder, job, app, [sys.executable, *exe], ask, **kw))
    monkeypatch.setattr(wall, "sandbox", lambda codex, policy, home, *_:
                        [codex, "sandbox", *wall.settings(policy, home), "--"] if codex else [])
    for name in ("CLAUDECODE", "CLAUDE_CODE_TEST", "ANTHROPIC_API_KEY", "SESSION_TOKEN", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "test")
    return files


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "a project"
    root.mkdir()
    git(root, "init", "-q")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@localhost")
    (root / "a").write_text("before\n")
    (root / "DELEGATION.md").write_text("## Never\n- bash: forbidden\n## Do\n- bash: *\n## Ask\n- edit_file: *\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    return root


@pytest.fixture
def gw(apps, project):
    return Gateway(project, approval_timeout=4)


def until(test):
    end = time.monotonic() + 12
    while not test():
        assert time.monotonic() < end
        time.sleep(.02)


def turn(gw, live, text):
    gw.send(live, text, wait=True)
    return ev(live, "done")[-1]


@pytest.mark.parametrize("app", ["codex", "claude"])
def test_persistent_chat(gw, app, repo):
    live = gw.create(app, None, folder=str(repo))
    assert turn(gw, live, "one") == dict(stop="done", text="fresh one", usage={"output_tokens": 5}, reason="")
    reopened = Gateway(gw.project)
    chat = reopened.get(live.session.id)
    assert turn(reopened, chat, "two")["text"] == "resumed two"
    assert turn(reopened, chat, "lost")["text"] == "fresh lost"
    assert any("Starting a new" in m["text"] for m in reopened.transcript(chat))
    assert reopened.send(chat, "/new")["id"] != live.session.id


def test_steps_and_undo(gw, repo):
    live = gw.create("codex", None, folder=str(repo))
    done = turn(gw, live, "tools")
    assert done["text"] == "fresh tools", done
    assert ev(live, "thinking")[0] == {"step": 1}
    assert all(set(a) == {"calls", "text", "usage", "thinking"} for a in ev(live, "assistant"))
    tools = ev(live, "tool")
    assert all(set(t) == {"call", "decision", "content", "is_error"} for t in tools)
    assert all(set(t["call"]) == {"id", "name", "arguments"} for t in tools)
    assert sorted(t["call"]["name"] for t in tools) == ["bash", "bash", "edit_file"]
    assert "forbidden" in ev(live, "notice")[0]["text"]
    assert (repo / "a").read_text() == "after\n"
    other = Gateway(gw.project)
    chat = other.get(live.session.id)
    assert other.transcript(chat) == gw.transcript(live)
    assert "+after" in cloud_chat.action(other, chat.session.id, "changes")["diff"]
    other.send(chat, "/undo")
    assert (repo / "a").read_text() == "before\n"


def test_unchecked_and_limit(gw, repo):
    live = gw.create("codex", None, folder=str(repo))
    assert turn(gw, live, "missing")["reason"] == helper.UNCHECKED
    assert turn(gw, live, "limit")["reason"] == "Your plan limit was reached."
    assert not (repo / "too-late").exists()


def test_queue_stop_parallel(apps, project, repo, tmp_path):
    busy, release = threading.Event(), threading.Event()

    def local(_messages):
        busy.set()
        release.wait(15)
        return Response(text="ready")

    gw, _ = make_gw(project, [local])
    local_chat = gw.create("build_model", "chat")
    gw.send(local_chat, "wait")
    assert busy.wait(5)
    two = tmp_path / "second"
    two.mkdir()
    first, second = [gw.create("codex", None, folder=str(p)) for p in (repo, two)]
    try:
        gw.send(first, "interrupt")
        gw.send(second, "interrupt")
        until(lambda: all((p / "child-started").exists() for p in (repo, two)))
        for message in ("A", "B"):
            assert gw.send(first, message)["queued"]
        assert gw.describe(first)["queued"] == ["A", "B"]
        for live in (first, second):
            cloud_chat.action(gw, live.session.id, "stop")
        until(lambda: not first.working and not second.working)
        assert local_chat.working and gw._busy.locked()
    finally:
        release.set()
        until(lambda: not local_chat.working)
    assert [d["stop"] for d in ev(first, "done")] == ["stopped", "done", "done"]
    assert [d["text"] for d in ev(first, "done")[1:]] == ["resumed A", "resumed B"]
    time.sleep(1.6)
    assert not any((p / "orphan").exists() for p in (repo, two))


def test_permission_modes(gw, repo):
    live = gw.create("claude", None, folder=str(repo))
    assert turn(gw, live, "edit")["stop"] == "done"
    assert turn(gw, live, "sandbox")["stop"] == "done"
    assert not ev(live, "ask")
    cloud_chat.action(gw, live.session.id, "permission", {"permission": "ask"})
    gw._card = object()
    gw.send(live, "decline")
    until(lambda: ev(live, "ask"))
    gw.resolve(ev(live, "ask")[-1]["id"], False, "leave it")
    until(lambda: not live.working)
    assert ev(live, "tool")[-1]["decision"] == "ask-denied"
    assert "leave it" in ev(live, "tool")[-1]["content"]
    cloud_chat.action(gw, live.session.id, "permission", {"permission": "full"})
    assert turn(gw, live, "edit")["stop"] == "done"
    assert turn(gw, live, "blocked")["stop"] == "done"
    assert ev(live, "tool")[-1]["decision"] == "never"
    assert len(ev(live, "ask")) == 1


def test_powershell_uses_shell_rules(repo, monkeypatch):
    monkeypatch.setattr(helper_hook.hook, "rules_file", helper_hook.hook.rules_file)
    rules = repo / "DELEGATION.md"

    def check(command):
        given = {"command": command}
        return helper_hook._judge(repo, rules, "PowerShell", given, helper_hook.hook.calls("PowerShell", given))

    assert check("echo hi") == ("", [], True)
    assert check("forbidden")[0]
    rules.write_text("## Do\n- bash: *\n## Never\n- powershell: no\n")
    assert check("no")[0]


def test_stop_during_approval(gw, repo):
    live = gw.create("claude", None, folder=str(repo), permission="ask")
    gw.send(live, "edit")
    until(lambda: ev(live, "ask"))
    gw.send(live, "/stop")
    until(lambda: not live.working)
    assert not gw.describe(live)["pending"] and ev(live, "done")[-1]["stop"] == "stopped"
    assert turn(gw, live, "again")["text"] == "resumed again"


def test_no_sandbox_always_asks(gw, repo):
    del gw.apps["codex"]
    live = gw.create("claude", None, folder=str(repo), permission="full")
    for count in (1, 2):
        gw.send(live, "ask")
        until(lambda: len(ev(live, "ask")) == count)
        gw.resolve(ev(live, "ask")[-1]["id"], True)
        until(lambda: not live.working)
        assert ev(live, "done")[-1]["stop"] == "done"
    assert sum("sandbox unavailable" in m["text"] for m in gw.transcript(live)) == 1


def test_hidden(gw, repo, temp_home):
    hidden = repo / "personal"
    hidden.mkdir()
    link = repo / "link"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(hidden), str(link))
    else:
        link.symlink_to(hidden, target_is_directory=True)
    (temp_home / "cloud.json").write_text(json.dumps({"private": [str(hidden)]}))
    for path in (temp_home, hidden, link, repo / ".env"):
        with pytest.raises(GatewayError):
            gw.create("claude", None, folder=str(repo), see=[str(path)])
    live = gw.create("claude", None, folder=str(repo), hide=["a"], permission="full")
    for path in ("a", "personal/test", "link/test", ".env", ".git/config", str(temp_home / "notes")):
        turn(gw, live, "read " + path)
        assert [e["data"]["decision"] for e in live.events if e["kind"] == "tool"][-1] == "never"
    assert sum("Git history" in m["text"] for m in gw.transcript(live)) == 1
    assert not ev(live, "ask")


def test_worktree(gw, repo):
    live = gw.create("codex", None, folder=str(repo), copy=True)
    sid = live.session.id
    cwd = Path(live.session.cloud["cwd"])
    assert git(cwd, "branch", "--show-current").startswith(b"vaultone/")
    assert turn(gw, live, "tools")["text"] == "fresh tools"
    git(cwd, "commit", "-qm", "change", "--", "a")
    assert "+after" in cloud_chat.action(gw, sid, "changes")["diff"]
    (repo / "a").write_text("mine")
    with pytest.raises(GatewayError):
        cloud_chat.action(gw, sid, "keep")
    assert (repo / "a").read_text() == "mine" and not (repo / "started").exists()
    (repo / "a").write_text("before\n")
    cloud_chat.action(gw, sid, "keep")
    assert (repo / "a").read_text() == "after\n" and (repo / "started").exists()
    assert not git(repo, "diff", "--cached")
    cloud_chat.action(gw, sid, "drop")
    assert not cwd.exists() and not git(repo, "branch", "--list", "vaultone/*")


def test_non_git_diff_and_limit(gw, tmp_path, monkeypatch):
    root = tmp_path / "plain"
    root.mkdir()
    live = gw.create("codex", None, folder=str(root))
    assert turn(gw, live, "hello")["stop"] == "done"
    sid = live.session.id
    changes = cloud_chat.action(gw, sid, "changes")
    assert "A started" in changes["files"] and "+hello" in changes["diff"]
    monkeypatch.setattr(cloud_chat, "DIFF_BYTES", 16)
    changes = cloud_chat.action(gw, sid, "changes")
    assert changes["truncated"] and len(changes["diff"]) == 16


def test_sandbox_probe_and_wrapper(repo, temp_home, monkeypatch):
    temp_home.mkdir(exist_ok=True)
    policy = wall.room(temp_home, dict(folder=str(repo), cwd=str(repo), see=[str(repo)], hide=["a"], permission="edits"))
    runs = []
    monkeypatch.setenv("CUSTOM_BEARER", "test")
    monkeypatch.setattr(wall.subprocess, "check_output", lambda line, **kw: runs.append((line, kw)) or b"denied")
    line = wall.sandbox("stand-in", policy, temp_home, temp_home)
    args, kw = runs[0]
    assert "CUSTOM_BEARER" not in kw["env"]
    assert args[:len(line)] == line and line[:2] == ["stand-in", "sandbox"] and line[-1] == "--"
    config = tomllib.loads("\n".join(line[3:-1:2]))["permissions"]["room"]
    fs = config["filesystem"]
    assert fs[repo.as_posix()] == "write" and fs[temp_home.as_posix()] == "deny"
    assert fs[(repo / "a").as_posix()] == fs[(repo / ".git").as_posix()] == "deny"
    assert fs[Path(sys.base_prefix).resolve().as_posix()] == fs[":minimal"] == "read"
    assert config["network"]["enabled"] is True
    (temp_home / "room.json").write_text(json.dumps({"sandbox": line}))
    monkeypatch.setattr(wall.subprocess, "call", lambda args, **kw: args)
    command = "printf '%s' 'hello world'"
    payload = wall.wrap(temp_home, "bash", command).split()[-1]
    assert wall.main(payload) == [*line, "bash", "-c", command]
    monkeypatch.setattr(wall.subprocess, "check_output", lambda *a, **kw: b"")
    assert not wall.sandbox("stand-in", policy, temp_home, temp_home)


def test_routes(apps, server, repo):
    def request(method, path, form=None):
        response = server.authed(method, "/api/" + path, form)
        assert response.status == 200, response.body
        return json.loads(response.body)

    assert {m["model"] for m in request("GET", "state")["models"] if m["provider"] == "cloud"} == {"Codex", "Claude"}
    info = request("POST", "sessions", {"model": "claude", "folder": str(repo)})
    assert info["cloud"]["permission"] == "edits"
    path = "sessions/" + info["id"]
    assert any(row["sid"] == info["id"] and row["who"] == "claude" for row in request("GET", "contacts")["contacts"])
    for key, value in (("permission", "full"), ("see", [str(repo)]), ("hide", [str(repo / "a")])):
        assert request("POST", path + "/" + key, {key: value})["cloud"][key] == value
    assert request("GET", path + "/changes")["files"] == []
    sibling = repo.parent / "neighbor"
    (sibling / ".git").mkdir(parents=True)
    assert request("GET", "projects")["projects"] == [{"name": p.name, "path": str(p)} for p in (repo, sibling)]
    other = Gateway(server.gw.project)
    assert other.describe(other.get(info["id"]))["cloud"]["hide"] == [str(repo / "a")]


def test_discovery_only_once(project, monkeypatch):
    seen = []
    from harness import helper_apps
    which = helper_apps.shutil.which

    def installed(name, *args, **kwargs):
        if name in ("codex", "claude"):
            seen.append(name)
            return None if name == "claude" else "stand-in"
        return which(name, *args, **kwargs)

    monkeypatch.setattr(helper_apps.shutil, "which", installed)
    gw = Gateway(project)
    for _ in range(2):
        assert [m["name"] for m in gw.models() if m["provider"] == "cloud"] == ["codex"]
        assert [r["who"] for r in gw.contacts()["contacts"] if r.get("provider") == "cloud"] == ["codex"]
    assert sorted(seen) == ["claude", "codex"]


def test_the_program_behind_npms_cmd_is_started(tmp_path, monkeypatch):
    from harness import helper_apps
    (tmp_path / "claude.cmd").touch()
    monkeypatch.setattr(helper_apps.shutil, "which", lambda name: str(tmp_path / "claude.cmd"))
    assert helper_apps.program("claude") == str(tmp_path / "claude.cmd")
    exe = tmp_path / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    assert helper_apps.program("claude") == str(exe)


@pytest.mark.parametrize("command, reads", [
    (r"Get-Content -LiteralPath .\AGENTS.md", True), ("Get-Location\nGet-Content AGENTS.md", True), ("cat AGENTS.md", True),
    (r"Get-Location; if (Test-Path -LiteralPath .\AGENTS.md) { Get-Content .\AGENTS.md }; Get-ChildItem -Force", True),
    ("if (Test-Path AGENTS.md) { Remove-Item AGENTS.md }", False), ("if (rm x) { gc AGENTS.md }", False),
    ("Get-Content AGENTS.md\nRemove-Item AGENTS.md", False), ("Get-Content AGENTS.md > x", False), ("gci | % { rm $_ }", False),
    ("Get-Content @{a=1}", False), ("Get-Content AGENTS.md | Set-Content b", False)])
def test_reading_in_powershell_is_reading(command, reads):
    from delegation.shelltext import only_reads
    assert only_reads(command) is reads


def test_claude_may_look_up_its_tools():
    from harness import helper_hook
    assert "toolsearch" in helper_hook.TOOLS


def test_a_switch_during_an_answer_counts_from_the_next_message(gw, repo):
    live = gw.create("codex", "agent", folder=str(repo))
    cloud.save(live.session, resume="r1")
    live.cloud.turn = object()
    with live.cloud.control():
        gw.set_bypass(live, True)
        gw.set_mode(live, "chat")
        cloud_chat.action(gw, live.session.id, "brain", {"brain": "gpt-x"})
        with pytest.raises(GatewayError):
            cloud_chat.action(gw, live.session.id, "hide", {"hide": []})      # what it may see never changes under a running answer
    chat = live.session.cloud
    assert (chat["permission"], chat["talk"], chat["brain"], chat["resume"]) == ("full", True, "gpt-x", "r1")


def test_claude_gets_a_shell_that_starts_behind_the_wall(tmp_path):
    from harness.helper_apps import Claude
    app = Claude(tmp_path, tmp_path)
    if sys.platform == "win32":                 # read before the arguments are made, as the process is started
        assert app.env == {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"} and "Bash" in app.argv("x", resume="")
