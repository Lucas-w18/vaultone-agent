"""Fetch public skill repos used by tests/test_compat.py into
tests/fixtures/external/ (gitignored; their licenses forbid or complicate
redistribution, so they are fetched, not vendored). Parsed only, never run."""
import os
import shutil
import subprocess
import sys

REPOS = ["anthropics/skills", "openai/skills", "huggingface/skills"]
DEST = os.path.join(os.path.dirname(__file__), "..", "tests", "fixtures", "external")

os.makedirs(DEST, exist_ok=True)
for r in REPOS:
    d = os.path.join(DEST, r.replace("/", "_"))
    if os.path.isdir(d):
        print("have", r)
        continue
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"https://github.com/{r}", d], check=True)
    shutil.rmtree(os.path.join(d, ".git"), ignore_errors=True)
    print("fetched", r)
sys.exit(0)
