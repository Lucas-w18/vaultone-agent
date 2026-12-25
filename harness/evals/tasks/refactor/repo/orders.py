"""Turns raw order dicts into a shipping summary."""


def process_orders(orders, free_shipping_over=50.0):
    summary = {"count": 0, "revenue": 0.0, "shipping": 0.0, "countries": {}, "rejected": []}
    for o in orders:
        if not o.get("id"):
            summary["rejected"].append(("?", "no id"))
            continue
        if not o.get("items"):
            summary["rejected"].append((o["id"], "no items"))
            continue
        bad = False
        for it in o["items"]:
            if it.get("qty", 0) <= 0 or it.get("price", 0) < 0:
                bad = True
        if bad:
            summary["rejected"].append((o["id"], "bad item"))
            continue
        subtotal = 0.0
        for it in o["items"]:
            subtotal += it["qty"] * it["price"]
        country = (o.get("country") or "US").upper()
        if subtotal >= free_shipping_over:
            ship = 0.0
        elif country == "US":
            ship = 4.99
        elif country in ("CA", "MX"):
            ship = 9.99
        else:
            ship = 19.99
        if o.get("express"):
            ship += 10.0
        summary["count"] += 1
        summary["revenue"] += subtotal
        summary["shipping"] += ship
        if country not in summary["countries"]:
            summary["countries"][country] = 0
        summary["countries"][country] += 1
    summary["revenue"] = round(summary["revenue"], 2)
    summary["shipping"] = round(summary["shipping"], 2)
    return summary
