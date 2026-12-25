import ast
import random
from pathlib import Path

from orders import process_orders

ORIGINAL = Path(__file__).with_name("_eval_original_orders.py")


def test_same_results_as_before_on_random_orders():
    ns = {}
    exec(ORIGINAL.read_text(encoding="utf-8"), ns)
    rng = random.Random(7)
    for _ in range(300):
        batch = []
        for _ in range(rng.randint(0, 6)):
            o = {"items": [{"qty": rng.choice([-1, 0, 1, 2, 5]), "price": rng.choice([-2, 0, 3.5, 19.99, 70])}
                           for _ in range(rng.randint(0, 3))]}
            if rng.random() > 0.1:
                o["id"] = f"o{rng.randint(1, 99)}"
            if rng.random() > 0.3:
                o["country"] = rng.choice(["us", "CA", "mx", "de", "", None])
            if rng.random() > 0.7:
                o["express"] = True
            batch.append(o)
        free = rng.choice([50.0, 20.0, 100.0])
        assert process_orders(batch, free) == ns["process_orders"](batch, free)


def test_no_function_over_25_lines():
    tree = ast.parse(Path("orders.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assert node.end_lineno - node.lineno + 1 <= 25, node.name
