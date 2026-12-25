import re

TOKEN = re.compile(r"\s*(?:(\d+\.?\d*|\.\d+)|(\*\*|[-+*/()]))")


def _tokens(expr):
    pos, out = 0, []
    expr = expr.rstrip()
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m:
            raise ValueError(f"bad character at {pos}")
        out.append(("num", float(m.group(1))) if m.group(1) else ("op", m.group(2)))
        pos = m.end()
    return out


def evaluate(expr: str) -> float:
    toks = _tokens(expr)
    i = 0

    def peek():
        return toks[i] if i < len(toks) else (None, None)

    def take():
        nonlocal i
        i += 1
        return toks[i - 1]

    def additive():
        v = term()
        while peek() in (("op", "+"), ("op", "-")):
            op = take()[1]
            r = term()
            v = v + r if op == "+" else v - r
        return v

    def term():
        v = unary()
        while peek() in (("op", "*"), ("op", "/")):
            op = take()[1]
            r = unary()
            v = v * r if op == "*" else v / r
        return v

    def unary():
        if peek() in (("op", "-"), ("op", "+")):
            op = take()[1]
            v = unary()
            return -v if op == "-" else v
        return power()

    def power():
        base = atom()
        if peek() == ("op", "**"):
            take()
            return base ** unary()
        return base

    def atom():
        kind, val = peek()
        if kind == "num":
            take()
            return val
        if (kind, val) == ("op", "("):
            take()
            v = additive()
            if peek() != ("op", ")"):
                raise ValueError("missing )")
            take()
            return v
        raise ValueError("expected a number")

    if not toks:
        raise ValueError("empty")
    v = additive()
    if i != len(toks):
        raise ValueError("unexpected token")
    return float(v)
