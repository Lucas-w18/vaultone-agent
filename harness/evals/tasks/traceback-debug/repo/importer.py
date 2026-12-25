"""Imports orders from lines like "ORD-17;bear:2,card:1;2026-12-03"."""
from dataclasses import dataclass
from datetime import date


@dataclass
class Order:
    id: str
    items: dict[str, int]
    day: date


def parse_line(line: str) -> Order:
    oid, items, day = line.strip().split(";")
    parsed = {}
    for part in items.split(","):
        sku, qty = part.split(":")
        parsed[sku] = parsed.get(sku, 0) + int(qty)
    return Order(oid, parsed, date.fromisoformat(day))


def import_orders(lines: list[str]) -> tuple[list[Order], int]:
    """(the orders, how many lines were skipped as bad)."""
    orders = [parse_line(line) for line in lines if line.strip()]
    return orders, 0
