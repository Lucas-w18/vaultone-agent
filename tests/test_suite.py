"""The suite's own manners: it lets the owner's chat in, and it ends."""
import importlib.util
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from harness import gpu, setup

ROOT = Path(__file__).resolve().parents[1]
CHAT = "import sys; sys.path.insert(0, {root!r})\nfrom harness import gpu\nwith gpu.model_turn({home!r}, owner=True, timeout=20): open({said!r}, 'w').close()"


@pytest.fixture
def suite():
    spec = importlib.util.spec_from_file_location("suite", ROOT / "scripts/suite.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_a_chat_of_the_owner_does_not_wait_for_the_tests(suite, tmp_path, monkeypatch):
    monkeypatch.delenv("VAULTONE_CARD", raising=False)
    monkeypatch.setattr(gpu, "LINGER", 0.0)
    said, home = tmp_path / "answered", str(tmp_path)
    tests = f"import os, time\nend = time.time() + 30\nwhile time.time() < end and not os.path.exists({str(said)!r}): time.sleep(.1)\nraise SystemExit(0 if time.time() < end else 1)"
    with gpu.model_turn(home, soon=True):
        chat = subprocess.Popen([sys.executable, "-c", CHAT.format(root=str(ROOT), home=home, said=str(said))])
        assert suite.run([sys.executable, "-c", tests]) == 0
    assert chat.wait(20) == 0


def test_a_stuck_run_ends(suite):
    began = time.monotonic()
    assert suite.run([sys.executable, "-c", "import time; time.sleep(60)"], longest=1) == 1 and time.monotonic() - began < 20


def test_no_test_reaches_the_internet_or_sees_what_is_installed_here():
    with pytest.raises(socket.gaierror, match="asked the internet"):
        socket.create_connection(("huggingface.co", 443), timeout=2)
    assert setup._apps() == []
