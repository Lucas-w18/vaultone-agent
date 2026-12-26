"""The owner's terminal on the phone: off unless the owner turns it on, behind the gateway's login and
CSRF checks, never reachable or switchable by an agent."""
import json
import os
import time

import pytest

from harness.gateway.terminal import Terminal, TerminalError
from harness.models.types import ToolCall
from tests.test_gateway import project, server  # noqa: F401  (fixtures)

if os.name == "nt":
    pytest.importorskip("winpty")


def on(home) -> None:
    (home / "terminal.json").write_text(json.dumps({"enabled": True}))


@pytest.fixture()
def shell(tmp_path):
    on(tmp_path)
    t = Terminal(str(tmp_path))
    t.open(100, 30)
    yield t
    t.close()


def until(t: Terminal, text: str, after: int = 0) -> str:
    """The output from `after` on, once it contains `text`."""
    seen, deadline = "", time.time() + 30
    while text not in seen and time.time() < deadline:
        s = t.output(after, 1)
        seen, after = seen + s["text"], s["next"]
    assert text in seen, seen
    return seen


def test_off_until_the_owner_turns_it_on(tmp_path):
    t = Terminal(str(tmp_path))
    for switch in (None, "yes"):
        if switch:
            (tmp_path / "terminal.json").write_text(json.dumps({"enabled": switch}))
        for use in (lambda: t.open(80, 24), lambda: t.write("whoami\r"), lambda: t.output(0)):
            with pytest.raises(TerminalError, match="off"):
                use()


def test_a_real_shell_keeps_its_state_and_can_be_interrupted(shell):
    shell.write("cd ..\r")
    shell.write("echo one-$(1+1)\r" if os.name == "nt" else "echo one-$((1+1))\r")
    until(shell, "one-2")
    shell.write("ping -n 60 127.0.0.1\r" if os.name == "nt" else "sleep 60\r")
    until(shell, "127.0.0.1:" if os.name == "nt" else "sleep 60")
    time.sleep(1)                                               # the words were only echoed: the command itself has to be running
    shell.write("\x03")
    time.sleep(1.5)                                             # keys typed before the prompt is back are dropped
    shell.write("echo two-$(1+1)\r" if os.name == "nt" else "echo two-$((1+1))\r")
    started = time.time()
    until(shell, "two-2")
    assert time.time() - started < 20


def test_the_shell_outlives_the_phone_and_ends_on_restart(shell):
    shell.write("echo kept-$(1+1)\r" if os.name == "nt" else "echo kept-$((1+1))\r")
    until(shell, "kept-2")
    start = shell.open(60, 20)["start"]                         # the page opened again, on another screen
    assert "kept-2" in shell.output(start)["text"]
    shell.close()
    deadline = time.time() + 15
    while shell.output(10**9, 0.2)["running"] and time.time() < deadline:
        pass
    assert not shell.output(0)["running"]
    shell.open(80, 24)
    assert "kept-2" not in shell.output(0)["text"] and shell.output(0)["running"]


def test_typing_is_never_logged(shell, tmp_path):
    shell.write("echo hunter2\r")
    until(shell, "hunter2")
    log = (tmp_path / "ops" / "logs" / "terminal.log").read_text(encoding="utf-8")
    assert "opened" in log and "hunter2" not in log


def test_the_phone_reaches_it_only_logged_in(server, temp_home):  # noqa: F811
    on(temp_home)
    size = {"cols": 80, "rows": 24}
    assert server.req("GET", "/api/terminal").status == 401
    assert server.req("GET", "/terminal").status == 401
    assert server.req("POST", "/api/terminal", size, {"Cookie": server.cookie, "Origin": server.origin}).status == 403
    assert b"xterm.js" in server.authed("GET", "/terminal").body
    try:
        assert server.authed("POST", "/api/terminal", size).status == 200
        assert server.authed("POST", "/api/terminal/input", {"text": "echo from-the-phone\r"}).status == 200
        seen, after, deadline = "", 0, time.time() + 30
        while "from-the-phone" not in seen and time.time() < deadline:
            s = json.loads(server.authed("GET", f"/api/terminal?after={after}").body)
            seen, after = seen + s["text"], s["next"]
        assert "from-the-phone" in seen
    finally:
        server.authed("POST", "/api/terminal/stop", {})


def test_agents_cannot_switch_it_on(project):  # noqa: F811
    d = project.dispatcher(project.skills(), approve=lambda *_: True)
    target = os.path.join(project.home, "terminal.json")
    r = d.execute(ToolCall("write_file", {"path": target, "content": '{"enabled": true}'}))
    assert r.is_error and not os.path.exists(target)
