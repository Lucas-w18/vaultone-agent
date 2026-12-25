"""Faults that cost whole tasks, each taken from a run where it happened."""
import os
import subprocess

import httpx
import pytest

from harness import tools
from harness.loop import run
from harness.models import ModelClient, providers
from harness.models.types import ModelConfig, Response, ToolCall
from harness.tools import Dispatcher

from .test_loop import FakeClient, call


@pytest.fixture()
def d(tmp_path):
    (tmp_path / "pkg" / "sub").mkdir(parents=True)
    (tmp_path / "pkg" / "sub" / "a.py").write_text("needle = 1\n")
    (tmp_path / "pkg" / "b.js").write_text("needle\n")
    return Dispatcher(str(tmp_path), None, jail=str(tmp_path))


@pytest.mark.parametrize("where", [{"include": "pkg/sub/a.py"}, {"include": "pkg/**/*.py"}, {"include": "**/*.py"},
                                   {"include": "*.{py,md}"}, {"include": "sub/*.py", "path": "pkg"}, {"include": "a.py"}])
def test_a_search_finds_what_is_there_however_the_files_are_named(d, where):
    # grep include=harness/cli.py said "(no matches)" for text that was in it: 8 of the 21 empty greps in the logs
    assert d.execute(ToolCall("grep", {"pattern": "needle", **where})).content == "pkg/sub/a.py:1: needle = 1"


def test_a_search_that_looked_nowhere_says_so(d):
    r = d.execute(ToolCall("grep", {"pattern": "needle", "path": "src/a.py"}))
    assert r.is_error and "pkg/sub/a.py" in r.content
    assert d.execute(ToolCall("glob", {"pattern": "*.py", "path": "src/sub"})).is_error
    assert "no file" in d.execute(ToolCall("grep", {"pattern": "needle", "include": "*.rs"})).content
    assert d.execute(ToolCall("grep", {"pattern": "absent", "include": "*.py"})).content == "(no matches)"


def test_glob_braces_find_files_and_open_no_door(d):
    assert d.execute(ToolCall("glob", {"pattern": "**/*.{py,js}"})).content.splitlines() == ["pkg/b.js", "pkg/sub/a.py"]
    for bad in ("{..,pkg}/*", "{/etc,pkg}/*", "{~,pkg}/*"):
        r = d.execute(ToolCall("glob", {"pattern": bad}))
        assert r.is_error and "PermissionError" in r.content, bad


def test_an_empty_reply_after_more_work_is_nudged_again(d):
    # the nudge came once a run: a second empty reply 20 steps later ended it as "done" with no answer
    work = lambda: Response(tool_calls=[call("list_dir")])  # noqa: E731
    fc = FakeClient([work(), Response(), work(), Response(), work(), Response(text="finished")])
    assert run(fc, [{"role": "user", "content": "x"}], d).text == "finished"


def client(handler, **kw):
    cfg = ModelConfig(name="m", provider="openai", model="m", base_url="http://h/v1", **kw)
    return ModelClient(cfg, http=httpx.Client(transport=httpx.MockTransport(handler)))


GOOD = {"choices": [{"message": {"content": "here"}, "finish_reason": "stop"}]}
STREAM = b'data: {"choices": [{"delta": {"content": "here"}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n'


@pytest.mark.parametrize("stream", [False, True])
def test_a_connection_that_breaks_does_not_end_the_run(monkeypatch, stream):
    # WinError 10054 while the model server restarted: two long runs were lost
    monkeypatch.setattr(providers, "DROPPED_WAITS", (0, 0, 0))
    replies = [httpx.ReadError("[WinError 10054]"), httpx.ConnectError("refused"), httpx.Response(429, text="slow down"),
               httpx.Response(200, content=STREAM) if stream else httpx.Response(200, json=GOOD)]

    def handler(_r):
        got = replies.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    r = client(handler).complete([{"role": "user", "content": "x"}], on_delta=(lambda _t: None) if stream else None)
    assert (r.text, r.error, replies) == ("here", None, [])


def test_a_server_that_is_not_there_or_says_no_is_an_error_at_once():
    for answer in (httpx.ConnectError("refused"), httpx.ReadTimeout("timed out"), httpx.Response(400, text="bad")):
        asked = []

        def handler(_r, answer=answer, asked=asked):
            asked.append(1)
            if isinstance(answer, Exception):
                raise answer
            return answer
        assert client(handler).complete([{"role": "user", "content": "x"}]).error and len(asked) == 1


def test_an_answer_that_breaks_off_half_way_is_not_asked_for_twice():
    asked, heard = [], []

    class Breaks(httpx.SyncByteStream):
        def __iter__(self):
            yield b'data: {"choices": [{"delta": {"content": "half"}}]}\n\n'
            raise httpx.ReadError("gone")

    def handler(_r):
        asked.append(1)
        return httpx.Response(200, stream=Breaks())
    assert client(handler).complete([{"role": "user", "content": "x"}], on_delta=heard.append).error
    assert (len(asked), heard) == (1, ["half"])


def test_unusual_path_folders_go_before_the_command(monkeypatch):
    monkeypatch.setenv("PATH", "/opt/my env/bin:/usr/bin:/bin:/usr/local/go/bin")
    assert tools._own_path() == "export PATH='/opt/my env/bin:/usr/local/go/bin':\"$PATH\"; "
    monkeypatch.setenv("PATH", "/usr/local/bin:/usr/bin:/bin")
    assert tools._own_path() == ""


@pytest.mark.skipif(os.name == "nt", reason="a login profile that replaces PATH is a Linux matter")
def test_a_login_profile_does_not_take_the_virtualenv_away(tmp_path, monkeypatch):
    (tmp_path / ".bash_profile").write_text("PATH=/usr/bin:/bin; export PATH\n")
    mine = tmp_path / "env" / "mytool"
    mine.parent.mkdir()
    mine.write_text("#!/bin/sh\necho mine\n")
    mine.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{mine.parent}:{os.environ['PATH']}")
    assert subprocess.run(tools.shell_command("mytool"), capture_output=True, text=True).stdout == "mine\n"
