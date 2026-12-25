import random
import subprocess
import sys
from pathlib import Path

from words import group_anagrams

ns = {}
exec(Path(__file__).with_name("_eval_original_words.py").read_text(encoding="utf-8"), ns)


def sample(n, seed):
    rng = random.Random(seed)
    base = ["".join(rng.choice("abcdeAB") for _ in range(rng.randint(0, 4))) for _ in range(n // 3 + 1)]
    return [("".join(rng.sample(b, len(b))) if rng.random() < 0.6 else b) for b in rng.choices(base, k=n)]


def test_same_output_as_before():
    for seed in range(20):
        words = sample(300, seed)
        assert group_anagrams(words) == ns["group_anagrams"](words)
    assert group_anagrams([]) == []


BIG = """
import random, string, time
from words import group_anagrams
rng = random.Random(1)
words = ["".join(rng.choice(string.ascii_lowercase) for _ in range(rng.randint(3, 9))) for _ in range(100_000)]
t = time.perf_counter()
group_anagrams(words)
print(time.perf_counter() - t)
"""


def test_fast():
    try:
        out = subprocess.run([sys.executable, "-c", BIG], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise AssertionError("100,000 words took over 10 s") from None
    assert out.returncode == 0, out.stderr
    assert float(out.stdout) < 2.0
