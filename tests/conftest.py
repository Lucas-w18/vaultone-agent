"""Every test runs against a throwaway home: VAULTONE_HOME, HOME and
USERPROFILE all point into tmp_path, so no test reads or writes your real
~/.vaultone, ~/.claude/skills, ~/.hermes, ... .

One deliberate, read-only exception: the public-content check needs YOUR
private patterns list to know what to look for. Its path is captured here,
before any test changes HOME, and handed to that test only.
"""
import os

import pytest

REAL_CHECK_PATTERNS = os.environ.get("VAULTONE_CHECK_PATTERNS") or os.path.join(
    os.path.expanduser("~"), ".vaultone", "check_patterns.txt")
REAL_CHECK_ALLOW = os.environ.get("VAULTONE_CHECK_ALLOW") or os.path.join(
    os.path.expanduser("~"), ".vaultone", "check_allow.txt")


@pytest.fixture(autouse=True)
def temp_home(tmp_path_factory, monkeypatch):
    fake_user = tmp_path_factory.mktemp("user")
    home = fake_user / ".vaultone"
    monkeypatch.setenv("HOME", str(fake_user))
    monkeypatch.setenv("USERPROFILE", str(fake_user))
    monkeypatch.setenv("VAULTONE_HOME", str(home))
    monkeypatch.delenv("VAULTONE_CHECK_PATTERNS", raising=False)
    yield home
