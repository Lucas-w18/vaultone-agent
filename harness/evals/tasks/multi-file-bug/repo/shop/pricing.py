"""Unit prices in cents."""
PRICES = {"bear": 2499, "card": 399, "box": 750}


def unit_price(sku: str) -> int:
    return PRICES[sku]
