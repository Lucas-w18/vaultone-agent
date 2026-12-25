"""The check digit: weights 3,1,3,1,... from the left, then 10 minus the sum mod 10, and 0 for 10."""
WEIGHTS = (3, 1)


def check_digit(digits: str) -> int:
    total = sum(int(d) * WEIGHTS[i % 2] for i, d in enumerate(digits))
    return (10 - total % 10) % 10
