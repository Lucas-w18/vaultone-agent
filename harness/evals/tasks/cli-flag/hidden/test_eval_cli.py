import json
import subprocess
import sys


def run(*args):
    return subprocess.run([sys.executable, "stock.py", *args], capture_output=True, text=True, timeout=60)


def test_text_unchanged():
    r = run("stock.csv")
    assert r.returncode == 0 and r.stdout == "bear           3  LOW\ncard          40\nbox            5  LOW\n"


def test_json():
    r = run("stock.csv", "--json", "--low", "3")
    assert json.loads(r.stdout) == [{"sku": "bear", "qty": 3, "low": True}, {"sku": "card", "qty": 40, "low": False},
                                    {"sku": "box", "qty": 5, "low": False}]


def test_missing_file():
    r = run("nope.csv")
    assert r.returncode == 2 and r.stderr.strip() and "Traceback" not in r.stderr
