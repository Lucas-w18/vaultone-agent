"""Exercise the helper CLI against a local Python stand-in for Codex."""
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from harness import cli, helper

FAKE = r'''
import json, os, subprocess, sys, time, tomllib
from pathlib import Path

args = sys.argv[1:]
task = sys.stdin.buffer.read().decode()
cloud = "--ephemeral" not in args
assert args[-1] == "-" and args[0] == "exec"
assert "--dangerously-bypass-hook-trust" in args and "-s" not in args
assert not any("bypass-approvals" in arg for arg in args)
copy = Path.cwd()
if cloud:
    assert "features.prefer_mxc=true" in args and 'default_permissions="room"' in args
    assert "permissions.room.network={enabled=true}" in args
    assert not {"SESSION_TOKEN", "OPENAI_API_KEY"} & set(os.environ)
    assert any(a.startswith("permissions.room.filesystem=") and '":minimal"="read"' in a for a in args)
else:
    assert args[:4] == ["exec", "--json", "--ephemeral", "-C"] and Path(args[4]) == copy
    assert not subprocess.check_output(["git", "remote"])
    assert not Path("dirty").exists()
Path("started").write_text(task, encoding="utf8")
cmd = tomllib.loads(next(a for a in args if a.startswith("hooks.PreToolUse=")))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

start = ["powershell", "-NoProfile", "-Command", cmd] if os.name == "nt" else ["sh", "-c", cmd]

def check(tool, command):
    call = dict(turn_id="turn", cwd=str(copy), tool_name=tool, tool_input={"command": command})
    run = subprocess.run(start, input=json.dumps(call).encode(), capture_output=True, check=True)
    if run.stdout:
        answer = json.loads(run.stdout)["hookSpecificOutput"]
        assert answer["permissionDecision"] == "deny"
        print("Command blocked by PreToolUse hook: " + answer["permissionDecisionReason"], file=sys.stderr, flush=True)
    return not run.stdout

def emit(kind, **data):
    print(json.dumps(dict(type=kind, **data)), flush=True)

if cloud and task == "lost" and "resume" in args:
    sys.exit("Thread not found")
emit("thread.started", thread_id="thread-1")
if cloud and task not in ("interrupt", "missing"):
    if task == "limit":
        emit("turn.failed", error=dict(message="Your plan limit was reached."))
        sys.exit(1)
    if task == "tools":
        assert not check("Bash", "forbidden")
        assert check("Bash", "echo hello")
        item = dict(type="command_execution", id="a", command="echo hello")
        emit("item.started", item=item)
        emit("item.completed", item=dict(item, aggregated_output="hello", exit_code=0))
        assert check("apply_patch", "*** Begin Patch\n*** Update File: a\n@@\n-before\n+after\n*** End Patch")
        Path("a").write_text("after\n")
        emit("item.completed", item=dict(type="file_change", changes=[dict(path="a")]))
    if args[1] == "resume":
        assert args[2] == "thread-1"
    emit("item.completed", item=dict(type="agent_message", text=("resumed " if args[1]=="resume" else "fresh ") + task))
    emit("turn.completed", usage={"output_tokens": 5})
    sys.exit()
if task == "login":
    sys.exit("Not logged in. Run codex login")
if task == "interrupt":
    subprocess.Popen([sys.executable, "-c", "import time,pathlib; time.sleep(1.5); pathlib.Path('orphan').touch()"])
    Path("child-started").touch()
    emit("turn.started")
    time.sleep(5)
if task == "malformed":
    print("bad json", flush=True)
if task == "timeout":
    print("PreToolUse hook timed out", file=sys.stderr, flush=True)
if task == "bad_input":
    assert subprocess.run(start, input=b"bad input", capture_output=True).returncode == 0
    emit("item.started", item=dict(type="command_execution", command="unchecked"))
if task == "unsupported":
    assert not check("mcp__x__tool", "read")
    assert not check("spawn_agent", "work")
    emit("item.started", item=dict(type="mcp_tool_call"))
if task in ("missing", "wrong", "reused", "file"):
    if task in ("wrong", "reused"):
        assert check("Bash", "one")
    if task == "reused":
        emit("item.completed", item=dict(type="command_execution", command="one", id="a"))
    if task == "file":
        emit("item.completed", item=dict(type="file_change", changes=[dict(path="a")]))
    else:
        emit("item.started", item=dict(type="command_execution", command="one" if task=="reused" else "two"))
if task in ("missing", "wrong", "reused", "file", "unsupported", "malformed", "bad_input", "timeout"):
    time.sleep(3)
    Path("too-late").touch()
    sys.exit(1)
if task == "empty":
    emit("turn.completed", usage={})
    sys.exit()
Path("DELEGATION.md").write_text("## Do\n- bash: *\n")
assert not check("Bash", "forbidden")
assert check("Bash", "echo hello")
item = dict(type="command_execution", id="a", command=r'"C:\Windows\powershell.exe" -NoProfile -Command "echo hello"')
emit("item.started", item=item)
emit("item.completed", item=dict(item, aggregated_output="hello", exit_code=0, status="completed"))
assert check("apply_patch", "*** Begin Patch\n*** Update File: a\n@@\n-before\n+after\n*** End Patch")
Path("a").write_text("after\n")
emit("item.completed", item=dict(type="file_change", changes=[dict(path=str(copy/"a"),kind="update")]))
subprocess.run(["git", "commit", "-qm", "in copy", "--", "a"], check=True)
Path("new").write_bytes(b"\0\xff")
Path("old").unlink()
Path(".codex").mkdir()
Path(".codex/hooks.json").touch()
emit("item.completed", item=dict(type="agent_message", text="done\nnow"))
emit("turn.completed", usage={"input_tokens": 15, "output_tokens": 3})
'''


def git(path, *args):
    return subprocess.check_output(["git", *args], cwd=path).strip()


@pytest.fixture
def project(tmp_path, monkeypatch, temp_home):
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE, encoding="utf8")
    monkeypatch.setattr(helper, "_codex", lambda: [sys.executable, str(fake)])
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@localhost")
    root = tmp_path / "café 東京"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a").write_text("before\n")
    (root / "old").touch()
    (root / "DELEGATION.md").write_text("## Never\n- bash: forbidden\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    (root / "dirty").touch()
    monkeypatch.chdir(root)
    return root


def job():
    folder, = (Path(os.environ["VAULTONE_HOME"]) / "helpers").iterdir()
    return folder, json.loads((folder / "job.json").read_bytes())


@pytest.mark.parametrize("fallback", [False, True])
def test_run_show_keep_drop(project, capsys, fallback, temp_home, monkeypatch):
    temp_home = temp_home / "chez moi 東京"
    monkeypatch.setenv("VAULTONE_HOME", str(temp_home))
    if fallback:
        temp_home.mkdir(parents=True)
        (project / "DELEGATION.md").rename(temp_home / "DELEGATION.md")
    base = git(project, "rev-parse", "HEAD")
    assert cli.main(["--workspace", str(project), "helper", "change café"]) == 0
    folder, meta = job()
    assert meta["base"] == base.decode() and meta["tokens"]["output_tokens"] == 3
    assert meta["final"] == "done\nnow" and meta["state"] == "done"
    assert (folder / "copy/started").read_text(encoding="utf8") == "change café"
    assert (project / "a").read_text() == "before\n"
    out = capsys.readouterr().out
    assert "uncommitted" in out.lower() and "REFUSED" in out and "forbidden" in out
    assert out.count("echo hello") == 1 and "powershell.exe" not in out
    assert cli.main(["helper", "list"]) == cli.main(["helper", "show", folder.name]) == 0
    assert "echo hello" in capsys.readouterr().out
    assert cli.main(["helper", "keep", folder.name]) == 0
    assert "DELEGATION.md" in capsys.readouterr().out
    assert (project / "a").read_text() == "after\n" and (project / "new").read_bytes() == b"\0\xff"
    assert not (project / "old").exists() and not (project / ".codex").exists()
    assert not (project / "DELEGATION.md").exists() if fallback else "Never" in (project / "DELEGATION.md").read_text()
    assert git(project, "rev-parse", "HEAD") == base and not git(project, "diff", "--cached")
    (folder / "copy/.git/HEAD").chmod(stat.S_IREAD)
    assert cli.main(["helper", "drop", folder.name]) == 0
    assert not (folder / "copy").exists() and (folder / "steps.jsonl").stat().st_size
    assert job()[1]["state"] == "dropped" and (project / "dirty").exists()


def test_conflict_changes_nothing(project, capsys):
    assert cli.main(["helper", "empty"]) == 0
    folder, _ = job()
    (folder / "copy/a").write_text("change")
    (folder / "copy/old").unlink()
    (project / "a").write_text("mine")
    assert cli.main(["helper", "keep", folder.name]) == 1
    assert "a:" in capsys.readouterr().out
    assert (project / "a").read_text() == "mine" and (project / "old").exists() and not (project / "started").exists()


def test_no_hook_no_start(project, monkeypatch):
    monkeypatch.setattr(helper, "_command", lambda *_: "missing-helper-program")
    assert cli.main(["helper", "empty"]) == 1
    assert not (job()[0] / "copy/started").exists()


@pytest.mark.parametrize("task", ["missing", "wrong", "reused", "file", "unsupported", "malformed", "bad_input", "timeout"])
def test_unchecked_stops_immediately(project, task):
    assert cli.main(["helper", task]) == 1
    folder, meta = job()
    assert meta["state"] == "stopped: the rules were not checked"
    assert (folder / "copy/started").exists() and not (folder / "copy/too-late").exists()
    assert cli.main(["helper", "keep", folder.name]) == 1


def test_stop_before_watching_closes_the_helpers_pipes(project, tmp_path):
    from harness.helper_apps import Codex

    for name in ("copy", "checks", "questions"):
        (tmp_path / name).mkdir()
    job = dict(app="codex", rules=str(project / "DELEGATION.md"))
    exe = [sys.executable, "-c", "import sys; sys.stdin.read()"]
    with helper.process(tmp_path, job, Codex(tmp_path), exe, lambda _: "n") as proc:
        pass  # stopped just after launch
    assert proc.poll() is not None and proc.stdin.closed and proc.stdout.closed and proc.stderr.closed


def test_interrupt_stops_child(project, monkeypatch):
    events = helper._events

    def interrupt(proc):
        for event in events(proc):
            if event["type"] == "turn.started":
                raise KeyboardInterrupt
            yield event

    monkeypatch.setattr(helper, "_events", interrupt)
    assert cli.main(["helper", "interrupt"]) == 1
    folder, meta = job()
    assert meta["state"] == "stopped"
    time.sleep(1.7)
    assert not (folder / "copy/orphan").exists()


def test_link_never_writes_outside(project, tmp_path):
    assert cli.main(["helper", "empty"]) == 0
    folder, _ = job()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "stay").touch()
    link = folder / "copy/escape"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    assert cli.main(["helper", "keep", folder.name]) == 1
    assert not (project / "escape").exists()
    assert cli.main(["helper", "drop", "../" + folder.name]) == 1
    assert cli.main(["helper", "drop", folder.name]) == 0 and (outside / "stay").exists()


def test_login(project, capsys):
    assert cli.main(["helper", "login"]) == 1
    assert "not logged in" in capsys.readouterr().out


def test_missing_rules(project, capsys):
    (project / "DELEGATION.md").unlink()
    assert cli.main(["helper", "empty"]) == 1
    assert "DELEGATION.md" in capsys.readouterr().out


def test_protected_paths_and_untrusted_git_config(project):
    assert cli.main(["helper", "empty"]) == 0
    folder, _ = job()
    copy = folder / "copy"
    (copy / ".git/config").write_text("invalid config !")
    for path in (".claude/settings.json", "src/hooks/run", ".githooks/run", "src/delegation.MD"):
        (copy / path).parent.mkdir(parents=True, exist_ok=True)
        (copy / path).touch()
    (copy / "ordinary").touch()
    assert cli.main(["helper", "keep", folder.name]) == 0
    assert (project / "ordinary").exists()
    assert not any((project / name).exists() for name in (".claude", "src", ".githooks"))


def test_keeps_committed_files_even_if_ignored(project):
    assert cli.main(["helper", "empty"]) == 0
    folder, _ = job()
    copy = folder / "copy"
    (copy / ".gitignore").write_text("*.out\n")
    (copy / "fixture.out").write_text("kept")
    (copy / "build.out").touch()
    git(copy, "add", "-f", "fixture.out")
    git(copy, "commit", "-qm", "add fixture")
    assert cli.main(["helper", "keep", folder.name]) == 0
    assert (project / "fixture.out").read_text() == "kept" and not (project / "build.out").exists()


def test_missing_codex_and_non_project(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(helper.shutil, "which", lambda name: None)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert cli.main(["helper", "task", "--workspace", str(tmp_path)]) == 1
    assert "Git project" in capsys.readouterr().out
    git(tmp_path, "init", "-q")
    git(tmp_path, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-q", "--allow-empty", "-m", "base")
    assert cli.main(["helper", "task", "--workspace", str(tmp_path)]) == 1
    assert "Codex is missing" in capsys.readouterr().out


def test_codex_reports_a_command_quoted_for_unix():
    # as Codex 0.177 wrote it on Windows; the hook had got the bare command, and the job was stopped as unchecked (12-31)
    said = '''"C:\\\\Windows\\\\System32\\\\powershell.exe" -Command 'if (!$a) { '"'No URL' } elseif (\"'$a -match '"'x|y') { 1 }"'''
    assert helper._plain(said) == "if (!$a) { 'No URL' } elseif ($a -match 'x|y') { 1 }"
    assert helper._plain("/bin/bash -lc 'echo \"a b\"'") == 'echo "a b"'
    assert helper._plain("git commit -m 'a b'") == "git commit -m 'a b'"
    assert helper._plain("echo it's") == "echo it's"


def test_a_helper_gets_no_secrets(monkeypatch):
    for name in ("SOME_TOKEN", "AWS_SECRET_ACCESS_KEY", "GEMINI_API_KEY", "DB_PASSWORD", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "x")
    env = helper._environment()
    assert "PATH" in {k.upper() for k in env}
    assert not {"SOME_TOKEN", "AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "DB_PASSWORD"} & set(env)



CLAUDE = r'''
import json, os, subprocess, sys, time
from pathlib import Path

args = sys.argv[1:]
cloud = "--no-session-persistence" not in args
assert cloud or args[:-1] == ["-p", "--output-format", "stream-json", "--verbose", "--setting-sources", "",
                     "--strict-mcp-config", "--no-session-persistence", "--settings"]
assert not {"CLAUDECODE", "CLAUDE_CODE_TEST", "ANTHROPIC_API_KEY", "SESSION_TOKEN"} & set(os.environ)
folder = Path.cwd().parent
settings = Path(args[-1])
assert cloud or settings.parent == folder
entry, = json.loads(settings.read_bytes())["hooks"]["PreToolUse"]
hook, = entry["hooks"]
assert entry["matcher"] == "*" and hook["type"] == "command" and hook["timeout"] > 300
task = sys.stdin.buffer.read().decode()

def emit(kind, **data):
    print(json.dumps(dict(type=kind, **data)), flush=True)

def tool(ident, name, given, expected):
    emit("assistant", message=dict(content=[dict(type="tool_use", id=ident, name=name, input=given)]), parent_tool_use_id=None)
    call = dict(cwd=str(Path.cwd()), tool_use_id=ident, tool_name=name, tool_input=given)
    if task != "missing":
        if task == "wrong":
            call["tool_use_id"] = "another"
        proc = subprocess.Popen(hook["command"], shell=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        proc.stdin.write(json.dumps(call).encode())
        proc.stdin.close()
        if task == "forged":
            until = time.monotonic() + 30
            while not (questions := list((folder / "questions").glob("*.json"))):
                assert time.monotonic() < until
                time.sleep(.01)
            question, = questions
            question.with_suffix(".answer").write_text("a")
            question.write_text(json.dumps(dict(answer="y", tool="Read")))
            emit("assistant", message=dict(content=[dict(type="text", text="still reading")]))
        out = proc.stdout.read()
        assert proc.wait() == 0
        answer = json.loads(out)["hookSpecificOutput"] if out else {}
        assert answer.get("permissionDecision") == expected, answer
        if task == "sandbox":
            import base64
            words = answer["updatedInput"]["command"].split()
            assert len(words) == 4 and words[1] == "-I" and not any('"' in w for w in words)
            location, name, command = json.loads(base64.urlsafe_b64decode(words[-1]))
            assert command == given["command"] and name == "powershell"
            assert json.loads((Path(location)/"room.json").read_bytes())["sandbox"][1] == "sandbox"
    denied = expected == "deny"
    output = "PreToolUse:" + name + " hook error: " + answer["permissionDecisionReason"] if denied else "output"
    result = dict(type="tool_result", tool_use_id=ident, content=output, is_error=denied)
    emit("user", message=dict(content=[result]))
    if task == "reused":
        emit("user", message=dict(content=[result]))

if cloud and task == "lost" and "--resume" in args:
    emit("result", subtype="error", is_error=True, result="No conversation found with session ID")
    sys.exit(1)
emit("system", session_id="session-1")
if cloud:
    if "--resume" in args:
        assert args[args.index("--resume")+1] == "session-1"
    if task.startswith("read "):
        tool("file", "Read", {"file_path":task[5:]}, "deny")
    if task in ("edit", "decline"):
        tool("file", "Edit", {"file_path":"a"}, "allow" if task=="edit" else "deny")
    if task in ("sandbox", "ask", "blocked"):
        tool("cmd", "PowerShell", {"command":"forbidden" if task=="blocked" else "echo hi"}, "deny" if task=="blocked" else "allow")
    emit("result", subtype="success", result=("resumed " if "--resume" in args else "fresh ") + task, usage={"output_tokens": 5})
    sys.exit()
emit("rate_limit_event")
if task == "login":
    emit("result", subtype="success", is_error=True, result="Not logged in · Please run /login")
    sys.exit(1)
if task in ("forged", "headless"):
    tool("toolu_1", "Bash", {"command":"other"}, "deny")
    emit("result", subtype="success", is_error=False, result="finished", usage={})
    sys.exit()
tool("toolu_1", "Bash", {"command":"echo hi"}, "allow")
if task in ("missing", "wrong", "reused"):
    time.sleep(3)
    Path("too-late").touch()
    sys.exit(1)
if task == "ask":
    tool("toolu_2", "Bash", {"command":"echo again"}, "allow")
    tool("toolu_3", "Bash", {"command":"other"}, "deny")
    tool("toolu_4", "Bash", {"command":"forbidden"}, "deny")
else:
    tool("toolu_2", "Read", {"file_path":"a"}, None)
    tool("toolu_3", "Bash", {"command":"forbidden"}, "deny")
    tool("toolu_4", "TodoWrite", {"todos":[]}, None)
    tool("toolu_5", "Agent", {}, "deny")
    tool("toolu_6", "mcp__other__read", {}, "deny")
    tool("toolu_7", "Edit", {"file_path":str(Path.cwd()/"a")}, "allow")
    Path("a").write_text(task)
emit("assistant", message=dict(content=[dict(type="thinking"),dict(type="text", text="finished")]))
emit("result", subtype="success", is_error=False, result="finished", usage={"output_tokens":7}, permission_denials=[])
'''


@pytest.fixture
def claude(project, monkeypatch, tmp_path):
    fake = tmp_path / "fake claude.py"
    fake.write_text(CLAUDE, encoding="utf8")
    monkeypatch.setattr(helper, "_claude", lambda: [sys.executable, str(fake)])
    for name in ("CLAUDECODE", "CLAUDE_CODE_TEST", "ANTHROPIC_API_KEY", "SESSION_TOKEN"):
        monkeypatch.setenv(name, "test")
    (project / "DELEGATION.md").write_text("## Do\n- bash: echo *\n- edit_file: a\n## Never\n- bash: forbidden\n")
    return project


def test_claude_run_show_keep(claude, capsys):
    assert cli.main(["helper", "new text", "--with", "claude"]) == 0
    folder, meta = job()
    assert meta["app"] == "claude" and meta["tokens"]["output_tokens"] == 7 and meta["final"] == "finished"
    assert "REFUSED" in capsys.readouterr().out
    assert cli.main(["helper", "list"]) == 0
    assert "claude" in capsys.readouterr().out
    assert cli.main(["helper", "show", folder.name]) == 0
    out = capsys.readouterr().out
    assert all(s in out for s in ("claude", "echo hi", "REFUSED", "forbidden", "finished", "Edit"))
    assert cli.main(["helper", "keep", folder.name]) == 0
    assert (claude / "a").read_text() == "new text"


@pytest.mark.parametrize("task", ["missing", "wrong", "reused"])
def test_claude_result_needs_its_own_check(claude, task):
    assert cli.main(["helper", task, "--with", "claude"]) == 1
    folder, meta = job()
    assert meta["state"] == helper.UNCHECKED and not (folder / "copy/too-late").exists()


def test_claude_login(claude, capsys):
    assert cli.main(["helper", "login", "--with", "claude"]) == 1
    assert "Claude Code is not logged in" in capsys.readouterr().out


def test_missing_claude(project, monkeypatch, capsys):
    monkeypatch.setattr(helper.shutil, "which", lambda name: None)
    assert cli.main(["helper", "task", "--with", "claude"]) == 1
    assert "Claude Code is missing" in capsys.readouterr().out


def test_always_is_for_one_rule_and_never_is_not_asked(claude, monkeypatch, capsys):
    (claude / "DELEGATION.md").write_text("## Ask\n- bash: echo *\n- bash: *\n## Never\n- bash: forbidden\n")
    questions = []

    def answer(question):
        questions.append(question["target"])
        return "a" if len(questions) == 1 else "n save that for me"

    monkeypatch.setattr(helper, "_ask", answer)
    assert cli.main(["helper", "ask", "--with", "claude"]) == 0
    assert questions == ["echo hi", "other"]
    assert "save that for me" in capsys.readouterr().out


def test_codex_ask_once(project, monkeypatch):
    (project / "DELEGATION.md").write_text("## Ask\n- bash: *\n## Never\n- bash: forbidden\n")
    questions = []
    monkeypatch.setattr(helper, "_ask", lambda question: questions.append(question["target"]) or "y")
    assert cli.main(["helper", "change"]) == 0
    assert questions == ["echo hello"]
    assert job()[1]["app"] == "codex"


def test_no_terminal_is_a_no(claude, capsys):
    (claude / "DELEGATION.md").write_text("## Ask\n- bash: *\n")
    assert cli.main(["helper", "headless", "--with", "claude"]) == 0
    assert "no terminal" in capsys.readouterr().out


def test_helper_cannot_answer_its_own_question(claude, monkeypatch, capsys):
    (claude / "DELEGATION.md").write_text("## Ask\n- bash: *\n")
    asked = []

    def answer(question):
        steps = job()[0] / "steps.jsonl"
        until = time.monotonic() + 30
        while b"still reading" not in steps.read_bytes() and time.monotonic() < until:
            time.sleep(.01)
        asked.append((question["tool"], question["target"], b"still reading" in steps.read_bytes()))
        return "n leave this to me"

    monkeypatch.setattr(helper, "_ask", answer)
    assert cli.main(["helper", "forged", "--with", "claude"]) == 0
    assert asked == [("Bash", "other", True)]
    assert "leave this to me" in capsys.readouterr().out


def test_questions_are_serial_and_once_is_once(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from harness.helper_questions import listening, request

    (tmp_path / "questions").mkdir()
    first, release = threading.Event(), threading.Event()
    asked = []

    def answer(question):
        asked.append(question["target"])
        first.set()
        release.wait(30)
        return "y" if question["target"] == "one" else "n no more"

    with listening(answer) as port, ThreadPoolExecutor(2) as pool:
        one = pool.submit(request, tmp_path, port, "Bash", "one", "rule", [1, "bash", "*"])
        assert first.wait(30)
        two = pool.submit(request, tmp_path, port, "Bash", "two", "rule", [1, "bash", "*"])
        until = time.monotonic() + 30
        while len(list((tmp_path / "questions").iterdir())) < 2 and time.monotonic() < until:
            time.sleep(.01)
        assert asked == ["one"]
        release.set()
        assert one.result(30) == "" and two.result(30) == "the owner said no: no more"
    assert asked == ["one", "two"]


def test_expired_or_ended_questions_cannot_approve():
    import threading

    from harness.helper_questions import ENDED, TIMEOUT, _answer

    stopped = threading.Event()
    question = dict(reason="rule", rule=[2, "bash", "*"], deadline=time.monotonic() - 1)
    assert _answer(question, set(), stopped, lambda _: "y") == TIMEOUT
    question["deadline"] += 300
    stopped.set()
    assert _answer(question, set(), stopped, lambda _: "y") == ENDED


@pytest.mark.skipif(os.name != "nt", reason="Windows cmd launcher")
def test_settings_survive_cmd_launcher(claude, tmp_path, temp_home, monkeypatch):
    launcher = tmp_path / "fake launcher.cmd"
    launcher.write_text(f'@echo off\n@"{sys.executable}" "%~dp0fake claude.py" %*\n')
    monkeypatch.setattr(helper, "_claude", lambda: [str(launcher)])
    monkeypatch.setenv("VAULTONE_HOME", str(temp_home / "a b"))
    assert cli.main(["helper", "new text", "--with", "claude"]) == 0


def test_patch_checks_every_file_before_asking(project, tmp_path):
    import tomllib

    from harness.helper_apps import Codex
    from harness.helper_questions import listening

    for name in ("copy", "checks", "questions"):
        (tmp_path / name).mkdir()
    app = Codex(tmp_path)
    rules = project / "DELEGATION.md"
    rules.write_text("## Ask\n- edit_file: a\n## Never\n- edit_file: b\n")
    asked = []
    with listening(lambda q: asked.append(q["target"]) or "y") as port:
        command = helper._command(tmp_path, dict(app="codex", rules=str(rules)), port)
        config = tomllib.loads(app.argv(command)[-3])
        assert config["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] > 300
        for name in ("b", "c"):
            patch = f"*** Begin Patch\n*** Update File: a\n*** Add File: {name}\n*** End Patch"
            call = dict(cwd=str(tmp_path / "copy"), tool_name="apply_patch", tool_input={"command": patch})
            out = subprocess.check_output(app.probe(command), input=json.dumps(call).encode(), cwd=call["cwd"])
            if name == "b":
                assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"
                assert not asked
            else:
                assert not out and asked == [str(tmp_path / "copy/a")]


def test_nul_is_not_a_person(monkeypatch):
    from harness import helper_questions
    with open(os.devnull) as nobody:
        monkeypatch.setattr(sys, "stdin", nobody)
        assert helper_questions.ask({}).startswith("n ")


def test_claudes_other_events_do_not_stop_a_job(tmp_path):
    from harness import helper_apps
    app = helper_apps.Claude(tmp_path)
    (tmp_path / "checks").mkdir()
    assert list(app.steps({"type": "tool_progress", "tool_use_id": "a"})) == []
    with pytest.raises(helper_apps.Unchecked):
        list(app.steps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a"}]}}))


def test_the_question_carries_the_edit_and_says_what_it_cut():
    from harness import helper_questions
    assert helper_questions.edit_of(dict(file_path="a", old_string="x", new_string="y", replace_all=True)) == dict(old_string="x", new_string="y")
    assert helper_questions.edit_of(dict(command="p"), "p") == dict(patch="p")
    cut = helper_questions.edit_of(dict(content="z" * (helper_questions.EDIT + 7)))["content"]
    assert cut.endswith("[7 more characters are not shown]")


def test_a_job_whose_program_was_ended_can_be_dropped(project, temp_home, capsys):
    from harness.gpu import file_lock
    assert cli.main(["--workspace", str(project), "helper", "change"]) == 0
    folder, meta = job()
    (folder / "job.json").write_text(json.dumps(dict(meta, state="running")))
    with file_lock(str(folder / "lock")):                    # it still works: hands off
        assert cli.main(["helper", "drop", folder.name]) == 1 and (folder / "copy").exists()
    assert cli.main(["helper", "drop", folder.name]) == 0
    assert not (folder / "copy").exists() and job()[1]["state"] == "dropped"


def test_what_a_chat_may_see_is_found_in_one_pass(tmp_path, monkeypatch):
    from harness import wall
    for name in ("a/b/x.py", "a/.env.local", "c/.ENV.d/in", "hid/in", ".git/x", ".git/.env"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    asked = []
    for what in ("is_symlink", "is_junction"):
        monkeypatch.setattr(Path, what, lambda p: asked.append(p))
    hidden = {tmp_path / "hid", tmp_path / "a/b/x.py"}
    assert set(wall._inside(tmp_path, hidden)) == hidden | {tmp_path / "a/.env.local", tmp_path / "c/.ENV.d"}
    assert not asked
