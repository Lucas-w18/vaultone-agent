"""The whole test suite in one turn of the graphics card: python scripts/suite.py

It waits for a render to end and holds the next one back, because films and the suite together have frozen a PC. Every test file is found, none is listed:
a fixed list once left four new files out without a word (12-27)."""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from harness import gpu  # noqa: E402
from harness.instructions import vaultone_home  # noqa: E402

if __name__ == "__main__":
    with gpu.model_turn(vaultone_home(), timeout=8 * 3600, soon=True, who="Tests", doing="The whole test suite"):
        code = [subprocess.run([sys.executable, "-m", *x], cwd=ROOT).returncode
                for x in (["ruff", "check", "."], ["pytest", "-q", "-n", "5", "--dist", "loadfile", *sys.argv[1:]])]
    sys.exit(max(code))
