"""Discount codes: percent off the subtotal."""
CODES = {"WELCOME10": 10, "VIP25": 25}


def rate(code: str | None) -> float:
    """The fraction of the subtotal taken off, 0.0 for no code or an unknown one."""
    if not code:
        return 0.0
    return CODES.get(code.upper(), 0) / 100
