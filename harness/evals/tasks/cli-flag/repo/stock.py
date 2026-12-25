"""Prints stock levels: python stock.py stock.csv [--low N]"""
import argparse
import csv


def rows(path, low):
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            qty = int(r["qty"])
            yield r["sku"], qty, qty <= low


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--low", type=int, default=5)
    args = ap.parse_args(argv)
    for sku, qty, is_low in rows(args.path, args.low):
        print(f"{sku:<10} {qty:>5}{'  LOW' if is_low else ''}")


if __name__ == "__main__":
    main()
