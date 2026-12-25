"""Turns raw order dicts into a shipping summary."""

RATES = {"US": 4.99, "CA": 9.99, "MX": 9.99}
ABROAD = 19.99


def _problem(o):
    if not o.get("id"):
        return ("?", "no id")
    if not o.get("items"):
        return (o["id"], "no items")
    if any(it.get("qty", 0) <= 0 or it.get("price", 0) < 0 for it in o["items"]):
        return (o["id"], "bad item")
    return None


def _shipping(subtotal, country, express, free_over):
    ship = 0.0 if subtotal >= free_over else RATES.get(country, ABROAD)
    return ship + 10.0 if express else ship


def _add(summary, subtotal, ship, country):
    summary["count"] += 1
    summary["revenue"] += subtotal
    summary["shipping"] += ship
    summary["countries"][country] = summary["countries"].get(country, 0) + 1


def process_orders(orders, free_shipping_over=50.0):
    summary = {"count": 0, "revenue": 0.0, "shipping": 0.0, "countries": {}, "rejected": []}
    for o in orders:
        problem = _problem(o)
        if problem:
            summary["rejected"].append(problem)
            continue
        subtotal = 0.0
        for it in o["items"]:
            subtotal += it["qty"] * it["price"]
        country = (o.get("country") or "US").upper()
        _add(summary, subtotal, _shipping(subtotal, country, o.get("express"), free_shipping_over), country)
    summary["revenue"] = round(summary["revenue"], 2)
    summary["shipping"] = round(summary["shipping"], 2)
    return summary
