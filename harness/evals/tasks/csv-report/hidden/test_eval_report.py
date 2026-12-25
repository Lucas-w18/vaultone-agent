import json
import subprocess
import sys


def run(path):
    out = subprocess.run([sys.executable, "report.py", str(path)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_given_file():
    r = run("sales.csv")
    assert r == {"total": 194.76, "by_region": {"east": 40.95, "north": 113.91, "south": 39.9},
                 "top_product": "card"}
    assert list(r["by_region"]) == ["east", "north", "south"]


def test_other_file(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("region,product,qty,price\nb,x,1,0.1\na,y,2,0.2\na,y,abc,1\nb,z,1,0.333\n")
    assert run(p) == {"total": 0.83, "by_region": {"a": 0.4, "b": 0.43}, "top_product": "y"}
