"""Persistent app turns with the same fake CLIs as the terminal helper."""
import json
import os
import subprocess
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
    end = time.monotonic() + 30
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
        until(lambda: len(ev(first, "done")) == 3 and not first.working and not second.working)     # between two messages nothing works for a moment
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
    live.turn = object()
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
    assert wall.sandbox("stand-in", policy, temp_home, temp_home) == line and len(runs) == 1      # held once with these settings
    wall._held.clear()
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


def test_the_words_come_while_they_are_written(gw, repo):
    live, seen = gw.create("claude", "agent", folder=str(repo)), []
    turn = cloud.Turn(live.session, lambda k, d: seen.append((k, d)))
    turn.observe(dict(type="stream_event", event=dict(type="content_block_delta", delta=dict(type="text_delta", text="Rain"))))
    turn.observe(dict(type="stream_event", event=dict(type="message_stop")))
    turn.observe(dict(type="stream_event", parent_tool_use_id="x", event=dict(delta=dict(text="a helper of its own"))))
    assert seen == [("delta", {"text": "Rain"})]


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
        assert cloud_chat.action(gw, live.session.id, "changes")["files"] == []
        with pytest.raises(GatewayError):
            cloud_chat.action(gw, live.session.id, "hide", {"hide": []})      # what it may see never changes under a running answer
    chat = live.session.cloud
    assert (chat["permission"], chat["talk"], chat["brain"], chat["resume"]) == ("full", True, "gpt-x", "r1")


def test_claude_gets_a_shell_that_starts_behind_the_wall(tmp_path):
    from harness.helper_apps import Claude
    app = Claude(tmp_path, tmp_path)
    if sys.platform == "win32":                 # read before the arguments are made, as the process is started
        assert app.env == {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"} and "Bash" in app.argv("x", resume="")


def test_the_phone_hears_of_a_question_and_the_end(gw, repo, monkeypatch):
    told = []
    monkeypatch.setattr(cloud_chat.notify, "send", lambda home, title, text, **kw: told.append(title))
    live = gw.create("claude", "agent", folder=str(repo))
    monkeypatch.setattr(gw, "_ask", lambda *a: True)
    with monkeypatch.context() as m:                         # the clock starts at 0 with the computer: for 45 seconds somebody "had the chat open"
        m.setattr("harness.gateway.core.time.monotonic", lambda: 10.0)
        assert not live.listeners()
    live.cloud.ask(dict(tool="Bash", target="git push", reason="Ask"))
    gw.send(live, "hello", wait=True)
    until(lambda: len(told) == 2)
    assert told == ["Claude needs your OK", "Claude is done"]
    monkeypatch.setattr(live, "listeners", lambda: 1)
    live.cloud.ask(dict(tool="Bash", target="git push", reason="Ask"))
    assert len(told) == 2


def test_the_folders_own_instructions_reach_the_app_and_hidden_ones_do_not(repo, temp_home, tmp_path):
    from harness.helper_apps import Claude
    temp_home.mkdir(exist_ok=True)
    (tmp_path / "AGENTS.md").write_text("above the folder")
    (repo / "CLAUDE.md").write_text("Prices are in prices.csv\n" + "@more.md\n")
    (repo / "more.md").write_text("word: bluebell")

    def room(*hide):
        return wall.room(temp_home, dict(folder=str(repo), cwd=str(repo), see=[str(repo)], hide=list(hide), permission="edits"))
    assert "bluebell" in wall.instructions(room()) and "above" not in wall.instructions(room())
    assert wall.instructions(room("more.md")) == wall.instructions(room("CLAUDE.md")) == ""
    assert "project_doc_max_bytes=0" in wall.codex_docs(room("CLAUDE.md")) and "project_doc_max_bytes=0" not in wall.codex_docs(room())
    app = Claude(tmp_path, repo)
    assert "--append-system-prompt-file" not in app.argv("x", resume="")
    (tmp_path / "instructions.md").write_text("x")
    assert "--append-system-prompt-file" in app.argv("x", resume="")


@pytest.mark.parametrize("failure", ["limits", "notification"])
def test_failed_bookkeeping_releases_chat_and_waiters(gw, repo, monkeypatch, failure):
    live = gw.create("codex", None, folder=str(repo))
    chat = live.cloud

    def fail(*args):
        raise OSError("unavailable")

    def run(self, home, apps, text, ask):
        self.limits = [1]
        return dict(stop="done", text=text)

    monkeypatch.setattr(cloud.Turn, "run", run)
    if failure == "limits":
        monkeypatch.setattr(cloud_chat, "save_limits", fail)
    else:
        monkeypatch.setattr(chat, "tell", fail)
    first, second = threading.Event(), threading.Event()
    assert chat.lock.acquire(False)
    chat.start("first")
    chat.queue.append(("second", second, None))
    chat.drain("first", first)
    assert [d["text"] for d in ev(live, "done")] == ["first", "second"]
    assert first.is_set() and second.is_set() and not live.working and not chat.lock.locked()


def test_limit_file_unavailable_after_answer(gw, repo, tmp_path, monkeypatch):
    live = gw.create("codex", None, folder=str(repo))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "sessions/y/m/d/rollout-x-abc.jsonl").mkdir(parents=True)
    cloud.save(live.session, resume="abc")
    monkeypatch.setattr(cloud.Turn, "start", lambda self, *args: self.say("answer"))
    assert turn(gw, live, "one")["stop"] == "done"


def test_switch_before_checkpoint_finishes_waits_for_next_turn(gw, repo, monkeypatch):
    live = gw.create("codex", None, folder=str(repo))
    seen = []

    def checkpoint(*args):
        gw.set_bypass(live, True)
        cloud_chat.action(gw, live.session.id, "brain", {"brain": "other"})
        return ""

    monkeypatch.setattr(cloud, "checkpoint", checkpoint)
    monkeypatch.setattr(cloud.Turn, "attempt", lambda self, home, apps, text, ask, resume, policy: seen.append(policy["permission"]))
    turn(gw, live, "one")
    turn(gw, live, "two")
    assert seen == ["edits", "full"]


def test_reconnect_gets_answer_once_across_transcript_and_events(gw, repo, monkeypatch):
    live = gw.create("codex", None, folder=str(repo))
    live.cloud.start("question")
    ready, sent = threading.Event(), threading.Event()
    transcript = gw.transcript

    def reply():
        ready.wait(2)
        live.cloud.turn.say("answer")
        sent.set()

    def snapshot(chat):
        rows = transcript(chat)
        ready.set()
        sent.wait(.3)
        return rows

    monkeypatch.setattr(gw, "transcript", snapshot)
    worker = threading.Thread(target=reply)
    worker.start()
    view = gw.describe(live)
    worker.join(2)
    words = [m["text"] for m in view["transcript"]]
    words.extend(e["data"]["text"] for e in live.wait_events(view["next_event"], 0) if e["kind"] == "assistant")
    assert words.count("answer") == 1


def test_interrupted_claude_keeps_streamed_words(gw, repo, apps):
    script = Path(apps["claude"])
    script.write_text(CLAUDE.replace('emit("system", session_id="session-1")',
                                    'emit("stream_event", event=dict(delta=dict(text="so far")))\nsys.exit(1)'), encoding="utf-8")
    live = gw.create("claude", None, folder=str(repo))
    assert turn(gw, live, "one")["stop"] == "error"
    assert ev(live, "delta") == [{"text": "so far"}]
    assert [m["text"] for m in gw.transcript(live)].count("so far") == 1


def test_failed_worker_start_releases_chat(gw, repo, monkeypatch):
    live = gw.create("codex", None, folder=str(repo))

    def fail(self):
        raise RuntimeError("thread unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail)
        with pytest.raises(GatewayError, match="thread unavailable"):
            gw.send(live, "one")
    assert not live.working and not live.cloud.lock.locked()
    assert not ev(live, "user") and turn(gw, live, "two")["stop"] == "done"


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="


def test_a_photo_goes_to_the_app_and_not_through_the_wall(tmp_path, gw, repo, monkeypatch):
    from harness.helper_apps import Claude, Codex
    live = gw.create("codex", None, folder=str(repo))
    seen = []
    monkeypatch.setattr(cloud.Turn, "attempt", lambda self, *a: seen.append([p.suffix for p in self.photos(tmp_path)]))
    gw.send(live, "", images=[PNG], wait=True)
    assert seen == [[".png"]] and ev(live, "user") == [{"text": "(photo)", "images": 1}]
    assert "--image=x.png" in Codex(tmp_path, tmp_path).argv("x", resume="r", photos=["x.png"])
    app = Claude(tmp_path, tmp_path)
    assert "--input-format" in app.argv("x", resume="", photos=["x.png"]) and "--input-format" not in app.argv("x", resume="")
    said = json.loads(app.say("what is this", [PNG]))["message"]["content"]
    assert said[0]["source"] == dict(type="base64", media_type="image/png", data=PNG) and said[1]["text"] == "what is this" and app.say("hi") == "hi"


def test_a_chat_works_every_day_at_its_time(apps, project, repo, tmp_path):
    from harness.scheduler import Scheduler
    clock = [time.mktime((2026, 12, 31, 18, 0, 0, 0, 0, -1))]
    sch = Scheduler([], str(tmp_path / "state.json"), clock=lambda: clock[0], reload=list)
    gw = Gateway(project, scheduler=sch)
    live = gw.create("codex", None, folder=str(repo))
    view = cloud_chat.action(gw, live.session.id, "repeat", {"at": "9:30", "text": "hello"})
    assert view["repeat"] == {"at": "9:30", "text": "hello"}
    sch.jobs = sch.reload()
    assert sch.tick() == [] and time.localtime(gw._next(f"chat {live.session.id}"))[:5] == (2027, 1, 1, 9, 30)
    clock[0] += 16 * 3600
    assert [r["ok"] for r in sch.tick()] == [True]
    until(lambda: len(ev(live, "done")) == 1)
    assert ev(live, "user") == [{"text": "hello"}]
    for bad in ({"at": "25:00", "text": "x"}, {"at": "9:30", "text": " "}):
        with pytest.raises(GatewayError):
            cloud_chat.action(gw, live.session.id, "repeat", bad)
    assert cloud_chat.action(gw, live.session.id, "repeat", {})["repeat"] is None and sch.reload() == []


def test_signed_out_is_said_once_and_plainly(gw, repo, apps):
    script = Path(apps["claude"])
    script.write_text(CLAUDE.replace('emit("system", session_id="session-1")',
                                    'emit("assistant", message=dict(content=[dict(type="text", text="Not logged in \\u00b7 Please run /login")]))\nsys.exit(1)'), encoding="utf-8")
    live = gw.create("claude", None, folder=str(repo))
    turn(gw, live, "one")
    said = [m["text"] for m in gw.transcript(live) if m["role"] == "assistant"]
    assert len(said) == 1 and said[0].startswith("Claude Code is not logged in.")


@pytest.mark.parametrize("bad", ["null", "[]", '{"SID":null}', '{"SID":{"at":"oops","text":"hello"}}'])
def test_bad_repeat_settings_do_not_hide_a_chat(gw, repo, bad):
    live = gw.create("codex", None, folder=str(repo))
    path = Path(gw.project.home, "cloud_repeats.json")
    path.write_text(bad.replace("SID", live.session.id))
    assert gw.describe(live)["repeat"] is None
    assert cloud_chat.jobs(gw) == []


def test_malformed_limits_do_not_hide_contacts(gw):
    Path(gw.project.home, "cloud_limits.json").write_text("null")
    assert gw.contacts()["contacts"]


def test_invalid_daily_time_does_not_cancel_saved_job(apps, project, repo, tmp_path):
    from harness.scheduler import Scheduler
    gw = Gateway(project, scheduler=Scheduler([], str(tmp_path / "s"), reload=list))
    live = gw.create("codex", None, folder=str(repo))
    cloud_chat.repeat(gw, live, {"at": "00:00", "text": "hello"})
    with pytest.raises(GatewayError):
        cloud_chat.repeat(gw, live, {"at": "", "text": "hello"})
    assert live.cloud.view()["repeat"]["at"] == "00:00"


def test_recent_project_uses_latest_of_its_chats(gw, repo, tmp_path, monkeypatch):
    other = tmp_path / "Müller's project"
    other.mkdir()
    monkeypatch.setattr(cloud_chat.Session, "list", lambda _: [
        {"folder": str(repo), "updated": 3}, {"folder": str(other), "updated": 2}, {"folder": str(repo), "updated": 1}])
    assert cloud_chat.projects(gw)["projects"][0]["path"] == str(repo)


def test_stopped_daily_message_is_not_sent_from_an_old_job_list(apps, project, repo, tmp_path, monkeypatch):
    from harness.scheduler import Scheduler
    now = [time.mktime((2026, 12, 31, 23, 59, 0, 0, 0, -1))]
    sch = Scheduler([], str(tmp_path / "s"), reload=list, clock=lambda: now[0])
    gw = Gateway(project, scheduler=sch)
    live = gw.create("codex", None, folder=str(repo))
    sent = []
    monkeypatch.setattr(gw, "send", lambda live, text: sent.append(text))
    cloud_chat.repeat(gw, live, {"at": "00:00", "text": "hello"})
    sch.jobs = sch.reload()
    cloud_chat.repeat(gw, live, {})
    now[0] += 60
    sch.tick()
    assert not sent


def test_a_command_of_claude_really_starts(tmp_path):
    """The line the hook hands to Claude, started by its path and from another folder, as Claude does."""
    from harness import wall
    (tmp_path / "room.json").write_text(json.dumps({"sandbox": []}), encoding="utf-8")
    tool = "powershell" if os.name == "nt" else "bash"
    out = subprocess.run(wall.wrap(tmp_path, tool, "echo it-ran").split(), cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert (out.returncode, out.stdout.strip()) == (0, "it-ran"), out.stderr
