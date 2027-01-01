"""Every test runs against a throwaway home: VAULTONE_HOME, HOME and
USERPROFILE all point into tmp_path, so no test reads or writes your real
~/.vaultone, ~/.claude/skills, ~/.hermes, ... .

One deliberate, read-only exception: the public-content check needs YOUR
private patterns list to know what to look for. Its path is captured here,
before any test changes HOME, and handed to that test only.
"""
import importlib
import os
import socket

import httpx
import pytest

REAL_CHECK_PATTERNS = os.environ.get("VAULTONE_CHECK_PATTERNS") or os.path.join(
    os.path.expanduser("~"), ".vaultone", "check_patterns.txt")
REAL_CHECK_ALLOW = os.environ.get("VAULTONE_CHECK_ALLOW") or os.path.join(
    os.path.expanduser("~"), ".vaultone", "check_allow.txt")


@pytest.fixture(autouse=True)
def temp_home(tmp_path_factory, monkeypatch, request):
    before = dict(os.environ)
    fake_user = tmp_path_factory.mktemp("user")
    home = fake_user / ".vaultone"
    monkeypatch.setenv("HOME", str(fake_user))
    monkeypatch.setenv("USERPROFILE", str(fake_user))
    monkeypatch.setenv("VAULTONE_HOME", str(home))
    monkeypatch.delenv("VAULTONE_CHECK_PATTERNS", raising=False)
    from harness import caramel, setup
    from harness.gateway import cloud_chat, studio
    # Claude Code or Codex on this machine stood in every list a test looked at. tests/test_cloud.py brings stand-ins.
    if "test_discovery" not in request.node.name:
        monkeypatch.setattr(cloud_chat, "installed", dict)
    monkeypatch.setattr(setup, "_apps", list)
    # A fake film shoot still found the installed narrator and recorded a real line through WSL.
    monkeypatch.setattr(caramel, "there", lambda: False)
    monkeypatch.setattr(caramel, "_shell", lambda *_a, **_kw: pytest.fail("a test tried to run the narrator"))
    # A Studio in a test makes nothing by itself: its thread outlived the test, found the real ffmpeg and voices of this machine, and its calls ended up in
    # the records of whichever ads test ran next. Tests about the queue are marked studio_queue.
    if not request.node.get_closest_marker("studio_queue"):
        monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    yield home
    # Code under test loads keys into the environment by itself (load_keys), which monkeypatch never sees: a pretend cloud key
    # from one test chose another default in the next.
    for k in set(os.environ) - set(before) - {"PYTEST_CURRENT_TEST"}:
        del os.environ[k]
    os.environ.update({k: v for k, v in before.items() if k != "PYTEST_CURRENT_TEST"})


# The Studio loads its modules again before each job, so new code is live without a restart. A Studio thread left over from one test did that in the
# middle of another and wiped its stand-ins (the ads tests failed now and then, only in the full run). In a test the code never changes.
_reload = importlib.reload
importlib.reload = lambda m: m if m.__name__.startswith("harness") else _reload(m)


# No test talks to the models of this machine. A forgotten stand-in made Ollama load a second 15 GB model beside a film in the making, and the PC ran out
# of memory (12-27).
_send = httpx.HTTPTransport.handle_request


def _no_models(self, request):
    if request.url.host in ("127.0.0.1", "localhost") and request.url.port in (11434, 8080, 8188):
        raise httpx.ConnectError(f"a test asked a real model: {request.url}", request=request)
    return _send(self, request)


httpx.HTTPTransport.handle_request = _no_models


# Nor to the internet. Setup asked one question more on a computer with Claude Code, a test's answers moved up by one, and it fetched a real 31 GB model
# for twelve minutes while the owner's chat waited for the card (12-31).
_look_up = socket.getaddrinfo


def _only_here(host, *args, **kw):
    name = host.decode() if isinstance(host, bytes) else host
    if name and name not in ("localhost", socket.gethostname()) and not name.replace(".", "").isdigit() and ":" not in name:
        raise socket.gaierror(f"a test asked the internet: {name}")
    return _look_up(host, *args, **kw)


socket.getaddrinfo = _only_here
