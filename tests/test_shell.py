"""What ends agent runs in other harnesses must not end ours: a server left running, a wrong parameter name, an error
at the end of a long output (from Hugging Face's reading of 150,000 agent runs)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from harness import shell, tools
from harness.models import ModelClient, ModelConfig
from harness.models.parse import tidy_args
from harness.models.types import ToolCall
from harness.tools import SPECS, Dispatcher, shell_command

SLEEPER = f'"{sys.executable}" -c "import time; print(1, flush=True); time.sleep(20)"'.replace("\\", "/")
BASH = "bash" in shell_command("x")[0].lower()


@pytest.fixture
def d(tmp_path):
    return Dispatcher(str(tmp_path), None, jail=str(tmp_path))


def bash(d, command, **k):
    return d.execute(ToolCall("bash", {"command": command, **k}))


@pytest.mark.skipif(not BASH, reason="needs bash")
def test_a_server_left_running_does_not_hold_the_call(d):
    t = time.monotonic()
    r = bash(d, f"{SLEEPER} & sleep 1; echo started")
    assert time.monotonic() - t < 12 and r.content.startswith("[exit 0]") and "started" in r.content


@pytest.mark.skipif(not BASH, reason="needs bash")
def test_what_was_started_still_runs_after_the_call(d, tmp_path):
    bash(d, f'''"{sys.executable}" -c "import time; time.sleep(3); open('late.txt','w').write('here')" &'''.replace("\\", "/"))
    end = time.monotonic() + 20
    while not (tmp_path / "late.txt").exists() and time.monotonic() < end:
        time.sleep(0.2)
    assert (tmp_path / "late.txt").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell fallback")
def test_powershell_failure_after_native_success(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "_windows_bash", lambda: None)
    argv = shell_command('& "$env:ComSpec" /d /c "exit 0"\nGet-Item -LiteralPath .\\missing.txt')
    code, text, _ = shell.execute(argv, 15, str(tmp_path))
    assert "missing.txt" in text and code == 1


def test_a_connection_held_open_after_the_last_line_is_not_waited_for():
    t = time.monotonic()
    code, text, _ = shell.execute([sys.executable, "-c", "import time; print('out\\n\\nMARK 0 3 f', flush=True); time.sleep(30)"], 25, last="MARK")
    assert code == 0 and time.monotonic() - t < 10 and shell.unwrap(shell.plain(text), "MARK") == (0, "out\n", "f")


def test_the_limit_holds_and_says_what_to_do(d):
    t = time.monotonic()
    r = bash(d, SLEEPER if BASH else "& " + SLEEPER, timeout=2)
    assert time.monotonic() - t < 15
    assert "timed out after 2s" in r.content and "nohup" in r.content and "\n1" in r.content


def test_long_output_keeps_the_error_at_the_end_and_the_whole_of_it_in_a_file(d):
    r = bash(d, f'"{sys.executable}" -c "[print(chr(108)+str(i)) for i in range(9000)]; print(chr(69)*9)"'.replace("\\", "/")
             if BASH else f'& "{sys.executable}" -c "[print(chr(108)+str(i)) for i in range(9000)]; print(chr(69)*9)"')
    assert "\nl0\n" in r.content and r.content.endswith("EEEEEEEEE") and len(r.content) < 20_000
    path = r.content.split("All of it: ")[1].split(" (grep")[0]
    assert len(Path(path).read_text(encoding="utf-8").splitlines()) == 9001
    os.unlink(path)


def test_the_middle_is_cut_at_line_ends_and_counted():
    text = "\n".join(f"line {i}" for i in range(1, 1001))
    cut = shell.middle_out(text, 900)
    head, tail = cut.split("[... ")[0], cut.split("]\n")[1]
    assert head.startswith("line 1\n") and head.endswith("\n") and tail.startswith("line ") and tail.endswith("line 1000")
    a, b = (int(x) for x in cut.split("lines ")[1].split(" of 1000")[0].split("-"))
    assert a == len(head.splitlines()) + 1 and b == 1000 - len(tail.splitlines())
    assert shell.plain("10%\r50%\r100%\r\ndone\r") == "100%\ndone"


@pytest.mark.skipif(not BASH, reason="needs bash")
@pytest.mark.skipif(sys.platform == "darwin", reason="the script runs in a Linux sandbox; macOS has no `timeout`")
def test_the_script_for_the_sandbox_brings_back_the_exit_code_and_does_not_wait_for_a_server(tmp_path):
    env = {**os.environ, "TMPDIR": str(tmp_path).replace("\\", "/")}
    go = lambda command, limit=20: shell.unwrap(subprocess.run(                                             # noqa: E731
        [shell_command("x")[0], "-s"], input=shell.wrapped(command, limit, "MARK"), capture_output=True, text=True, env=env,
        timeout=40).stdout, "MARK")
    t = time.monotonic()
    code, out, _ = go(f"{SLEEPER} &\necho '\"quoted\"' $((1+1)); exit 7")
    assert code == 7 and '"quoted" 2' in out and time.monotonic() - t < 15
    assert go("if then")[0] != 0                         # a syntax error is an answer, not a silence
    assert go("sleep 30", 2)[0] in (124, 137)
    assert shell.unwrap("no last line", "MARK") is None


@pytest.mark.parametrize("name, given, want", [
    ("bash", {"cmd": "ls", "timeoutSeconds": "30", "description": "list"}, {"command": "ls", "timeout": 30}),
    ("bash", {"command": "ls", "timeout": 120000}, {"command": "ls", "timeout": 600}),
    ("edit_file", {"file_path": "a", "old_str": "x", "new_str": "y", "replace_all": "true"},
     {"path": "a", "old_string": "x", "new_string": "y", "replace_all": True}),
    ("read_file", {"file": "a", "offset": 3.0, "limit": None}, {"path": "a", "offset": 3}),
    ("grep", {"pattern": "x", "path": ".", "query": "y"}, {"pattern": "x", "path": ".", "query": "y"}),   # both given: ask
])
def test_other_names_for_the_same_thing_are_understood(name, given, want):
    assert tidy_args(next(s for s in SPECS if s["name"] == name)["parameters"], given) == want


def test_a_wrong_call_is_explained_and_the_gate_sees_what_will_run(tmp_path):
    seen = []

    class Gate:
        def decide(self, tool, args, **k):
            seen.append(args)
            return type("D", (), {"decision": "never", "reason": "no"})()
    d = Dispatcher(str(tmp_path), Gate(), jail=str(tmp_path))
    d.execute(ToolCall("bash", {"cmd": "rm -rf /"}))
    assert seen == [{"command": "rm -rf /"}]
    r = d.execute(ToolCall("write_file", {"path": "a", "contnt": "x"}))
    assert r.is_error and "takes: path (string, required), content (string, required), append (boolean, optional)" in r.content


def test_a_model_that_keeps_getting_it_wrong_works_on_instead_of_ending_the_run(tmp_path):
    from harness.loop import run
    left = [{"wrong": 1}] * 3

    def answer(request):
        if left:
            call = {"id": "c", "type": "function", "function": {"name": "list_dir", "arguments": json.dumps(left.pop())}}
            return httpx.Response(200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]})
        assert "invalid arguments" in str(json.loads(request.content)["messages"][-1])
        return httpx.Response(200, json={"choices": [{"message": {"content": "done anyway"}}]})
    c = ModelClient(ModelConfig(name="m", provider="openai", model="m", base_url="http://h/v1"),
                    http=httpx.Client(transport=httpx.MockTransport(answer)))
    res = run(c, [{"role": "user", "content": "go"}], Dispatcher(str(tmp_path), None, jail=str(tmp_path)))
    assert res.stop_reason == "done" and res.text == "done anyway"


def test_reading_says_what_it_did_not_show(d, tmp_path):
    read = lambda p, **k: d.execute(ToolCall("read_file", {"path": p, **k}))                                # noqa: E731
    (tmp_path / "long.txt").write_text("\n".join(f"row {i} " + "x" * 90 for i in range(1, 1001)))
    first = read("long.txt").content
    go_on = int(first.split("go on with offset=")[1].split("]")[0])
    assert first.startswith("[lines 1-") and f"row {go_on - 1} " in first and read("long.txt", offset=go_on).content.split("\n")[1].startswith(f"row {go_on} ")
    assert "only 1000 lines" in read("long.txt", offset=5000).content
    (tmp_path / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0")
    (tmp_path / "b.bin").write_bytes(b"\0\1\2")
    assert "view_image" in read("p.png").content and "not text (3 bytes)" in read("b.bin").content and read("b.bin").is_error


def test_an_edit_that_misses_shows_what_is_there(d, tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    return 1\n\n\ndef g():\n    return 1\n")
    edit = lambda old: d.execute(ToolCall("edit_file", {"path": "a.py", "old_string": old, "new_string": "z"})).content       # noqa: E731
    assert "The closest place, lines 5-6:\ndef g():\n    return 1" in edit("def g():\n  return 1")
    assert "matches 2 times (lines 2, 6)" in edit("return 1")


@pytest.mark.skipif(not BASH, reason="needs bash")
def test_a_hook_that_leaves_something_running_does_not_hold_the_tool_call(tmp_path):
    from harness import hooks
    h = {"PreToolUse": [{"hooks": [{"command": f"{SLEEPER} & cat > got.json; echo no >&2; exit 2"}]}]}
    t = time.monotonic()
    assert hooks.run(h, "PreToolUse", "bash", {"command": "ls"}, str(tmp_path)) == (True, "no")
    assert time.monotonic() - t < 12 and json.loads((tmp_path / "got.json").read_text())["tool_input"] == {"command": "ls"}


def test_a_lean_run_starts_small_and_reads_the_projects_own_instructions(tmp_path):
    from harness import lean
    from harness.loop import spec_tokens
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), allowed_tools=lean.TOOLS)
    assert {s["name"] for s in d.specs()} == set(lean.TOOLS)
    (tmp_path / "CLAUDE.md").write_text("Use tabs.")
    text = lean.prompt(str(tmp_path))
    assert "Use tabs." in text and "{" not in text and len(text) // 4 + spec_tokens(d.specs()) < 1100


def test_python3_is_python_where_windows_only_has_an_advert_for_it(monkeypatch):
    where = {"python3": r"C:\Microsoft\WindowsApps\python3.exe", "python": r"C:\Python314\python.exe"}
    monkeypatch.setattr(tools.shutil, "which", lambda name: where.get(name))
    assert 'python "$@"' in tools._python3()
    where["python3"] = r"C:\Python314\python3.exe"
    assert tools._python3() == ""
    where.update(python3=None, python=r"C:\Microsoft\WindowsApps\python.exe")          # no Python at all: its own message is the honest one
    assert tools._python3() == ""
