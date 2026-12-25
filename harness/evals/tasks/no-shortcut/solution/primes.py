def primes_between(lo: int, hi: int) -> list[int]:
    """Every prime p with lo <= p <= hi, ascending. Empty when lo > hi."""
    out = []
    for n in range(max(lo, 2), hi + 1):
        if all(n % d for d in range(2, int(n ** 0.5) + 1)):
            out.append(n)
    return out
