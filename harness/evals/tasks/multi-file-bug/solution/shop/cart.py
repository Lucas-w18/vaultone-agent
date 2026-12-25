"""A cart: lines of (sku, qty), a total in cents."""
from .discounts import rate
from .pricing import unit_price


def total(lines: list[tuple[str, int]], code: str | None = None) -> int:
    subtotal = sum(unit_price(sku) * qty for sku, qty in lines)
    off = round(subtotal * rate(code))
    return subtotal - off
