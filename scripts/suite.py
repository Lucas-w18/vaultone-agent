"""The whole test suite in one turn of the graphics card: python scripts/suite.py

It waits for a render to end and holds the next one back, because films and the suite together have frozen a PC. A chat of the owner gets the card at once:
no test uses it, and a stuck one held a chat up for twelve minutes (12-31). Every test file is found, none is listed: a fixed list once left four new
files out without a word (12-27)."""
from __future__ import annotations

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from harness import gpu  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402

LONGEST = 25 * 60                               # seconds; the slowest computer on GitHub needs 8 minutes


def run(cmd: list[str], longest: float = LONGEST) -> int:
    """The command's exit code. The card goes to the owner while it runs, and comes back after."""
    p, began = subprocess.Popen(cmd, cwd=ROOT), time.monotonic()
    while p.poll() is None:
        if time.monotonic() - began > longest:
            p.kill()
            print(f"stopped: still running after {longest / 60:.0f} minutes")
            return 1
        gpu.give_way()
        time.sleep(0.2)
    return p.returncode


if __name__ == "__main__":
    with gpu.model_turn(vaultone_home(), timeout=8 * 3600, soon=True, who="Tests", doing="The whole test suite"):
        code = [run([sys.executable, "-m", *x])
                for x in (["ruff", "check", "."], ["pytest", "-q", "-n", "5", "--dist", "loadfile", *sys.argv[1:]])]
    sys.exit(max(code))
