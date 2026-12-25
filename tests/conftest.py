"""Every test runs against a throwaway home: VAULTONE_HOME, HOME and
USERPROFILE all point into tmp_path, so no test reads or writes your real
~/.vaultone, ~/.claude/skills, ~/.hermes, ... .

One deliberate, read-only exception: the public-content check needs YOUR
private patterns list to know what to look for. Its path is captured here,
before any test changes HOME, and handed to that test only.
"""
import importlib
import os

import pytest

REAL_CHECK_PATTERNS = os.environ.get("VAULTONE_CHECK_PATTERNS") or os.path.join(
    os.path.expanduser("~"), ".vaultone", "check_patterns.txt")
REAL_CHECK_ALLOW = os.environ.get("VAULTONE_CHECK_ALLOW") or os.path.join(
    os.path.expanduser("~"), ".vaultone", "check_allow.txt")


@pytest.fixture(autouse=True)
def temp_home(tmp_path_factory, monkeypatch, request):
    fake_user = tmp_path_factory.mktemp("user")
    home = fake_user / ".vaultone"
    monkeypatch.setenv("HOME", str(fake_user))
    monkeypatch.setenv("USERPROFILE", str(fake_user))
    monkeypatch.setenv("VAULTONE_HOME", str(home))
    monkeypatch.delenv("VAULTONE_CHECK_PATTERNS", raising=False)
    # A Studio in a test makes nothing by itself: its thread outlived the test, found the real ffmpeg and voices of this machine, and its calls ended up in
    # the records of whichever ads test ran next. Tests about the queue are marked studio_queue.
    from harness.gateway import studio
    if not request.node.get_closest_marker("studio_queue"):
        monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    yield home

# The Studio loads its modules again before each job, so new code is live without a restart. A Studio thread left over from one test did that in the
# middle of another and wiped its stand-ins (the ads tests failed now and then, only in the full run). In a test the code never changes.
_reload = importlib.reload
importlib.reload = lambda m: m if m.__name__.startswith("harness") else _reload(m)
