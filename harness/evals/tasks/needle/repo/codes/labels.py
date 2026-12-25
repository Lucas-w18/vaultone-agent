"""Product codes: a 6-digit number plus a check digit."""
from .weights import check_digit


def make_code(n: int) -> str:
    digits = f"{n:06d}"
    return digits + str(check_digit(digits))
