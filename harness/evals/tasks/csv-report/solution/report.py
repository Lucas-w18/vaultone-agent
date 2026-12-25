import csv
import json
import sys
from collections import Counter, defaultdict


def main(path):
    total, regions, units = 0.0, defaultdict(float), Counter()
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                qty, price = float(row["qty"]), float(row["price"])
            except (TypeError, ValueError):
                continue
            total += qty * price
            regions[row["region"]] += qty * price
            units[row["product"]] += qty
    print(json.dumps({"total": round(total, 2),
                      "by_region": {k: round(regions[k], 2) for k in sorted(regions)},
                      "top_product": units.most_common(1)[0][0] if units else None}))


if __name__ == "__main__":
    main(sys.argv[1])
