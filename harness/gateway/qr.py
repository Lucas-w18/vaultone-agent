"""Byte-mode QR for phone links. Versions 3–5 at level L each need just one Reed-Solomon block."""
from itertools import groupby


def _multiply(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = (a << 1) ^ (0x11D if a & 128 else 0)
        b >>= 1
    return result


def _words(data, capacity, parity):
    # Four mode bits, eight length bits and the four-bit terminator fill two bytes.
    block = bytearray.fromhex(f"4{len(data):02x}{data.hex()}0")
    block.extend((236, 17)[i % 2] for i in range(capacity - len(block)))
    polynomial = [1]
    root = 1
    for _ in range(parity):
        polynomial = [a ^ _multiply(b, root) for a, b in zip(polynomial + [0], [0] + polynomial)]
        root = _multiply(root, 2)
    remainder = block + bytes(parity)
    for i in range(capacity):
        factor = remainder[i]
        for j, coef in enumerate(polynomial):
            remainder[i + j] ^= _multiply(factor, coef)
    return block + remainder[capacity:]


def _mask(k, x, y):
    p = x * y
    return ((x + y) % 2, y % 2, x % 3, (x + y) % 3, (y // 2 + x // 3) % 2,
            p % 2 + p % 3, (p % 2 + p % 3) % 2, ((x + y) % 2 + p % 3) % 2)[k] == 0


def _penalty(rows):
    n = len(rows)
    score = 10 * (abs(20 * sum(map(sum, rows)) - 10 * n * n) // (n * n))
    for line in [*rows, *zip(*rows)]:
        score += sum(length - 2 for _, run in groupby(line) if (length := len(list(run))) >= 5)
        bits = bytes(line)
        for pattern in (b"\0\0\0\0\1\0\1\1\1\0\1", b"\1\0\1\1\1\0\1\0\0\0\0"):
            score += 40 * bits.count(pattern)
    for a, b in zip(rows, rows[1:]):
        score += 3 * sum(a[x] == a[x+1] == b[x] == b[x+1] for x in range(n - 1))
    return score


def matrix(link: str) -> list[list[int]]:
    data = link.encode("ascii")
    for size in ((3, 55, 15), (4, 80, 20), (5, 108, 26)):
        version, capacity, parity = size
        if len(data) <= capacity - 2:
            break
    else:
        raise ValueError("Phone link too long")
    n = version * 4 + 17
    grid = [[None] * n for _ in range(n)]
    for i in range(n):
        grid[i][6] = grid[6][i] = 1 - i % 2
    for cx, cy in ((3, 3), (3, n-4), (n-4, 3), (n-7, n-7)):
        alignment = cx == cy == n-7
        radius = 2 if alignment else 4
        for y in range(max(0, cy-radius), min(n, cy+radius+1)):
            for x in range(max(0, cx-radius), min(n, cx+radius+1)):
                d = max(abs(y-cy), abs(x-cx))
                grid[y][x] = int(d != 1 if alignment else d not in (2, 4))
    grid[n-8][8] = 1
    # Both copies of the format field, least significant bit first.
    first = [(8, y) for y in (0, 1, 2, 3, 4, 5, 7, 8)] + [(x, 8) for x in (7, 5, 4, 3, 2, 1, 0)]
    second = [(n-1-i, 8) for i in range(8)] + [(8, y) for y in range(n-7, n)]
    for x, y in first + second:
        grid[y][x] = 0

    bits = iter("".join(f"{w:08b}" for w in _words(data, capacity, parity)) + "0000000")
    cells = []
    for strip, right in enumerate(range(n-1, 0, -2)):
        if right <= 6:
            right -= 1
        for y in (range(n) if strip % 2 else reversed(range(n))):
            for x in (right, right-1):
                if grid[y][x] is None:
                    cells.append((x, y, int(next(bits))))

    def candidate(k):
        rows = [row.copy() for row in grid]
        for x, y, bit in cells:
            rows[y][x] = bit ^ _mask(k, x, y)
        field = (8 | k) << 10
        remainder = field
        while remainder.bit_length() >= 11:
            remainder ^= 0x537 << (remainder.bit_length() - 11)
        for i, pair in enumerate(zip(first, second)):
            for x, y in pair:
                rows[y][x] = ((field ^ remainder ^ 0x5412) >> i) & 1
        return rows

    return min(map(candidate, range(8)), key=_penalty)


def terminal(rows):
    """Four white modules on each edge. Set both colors so the theme cannot invert them."""
    white = [0] * (len(rows) + 8)
    padded = [white] * 4 + [[0]*4 + row + [0]*4 for row in rows] + [white] * 5
    return "\n".join("\033[30;107m" + "".join(" ▄▀█"[2*a+b] for a, b in zip(top, bottom)) + "\033[0m"
                     for top, bottom in zip(padded[::2], padded[1::2]))
