import pytest
from calc import evaluate


@pytest.mark.parametrize(("expr", "want"), [
    ("1 + 2 * 3", 7), ("(1 + 2) * 3", 9), ("10 - 4 - 3", 3), ("100 / 10 / 5", 2), ("2 ** 3 ** 2", 512),
    ("-2 ** 2", -4), ("(-2) ** 2", 4), ("2 ** -1", 0.5), ("--3", 3), ("-(1+2)*-2", 6), (" .5 + 2.5 ", 3),
    ("3 * -2", -6), ("+4", 4), ("((7))", 7), ("2 * 3 ** 2", 18), ("1 - -1", 2),
])
def test_values(expr, want):
    assert evaluate(expr) == pytest.approx(want) and isinstance(evaluate(expr), float)


@pytest.mark.parametrize("expr", ["", "   ", "1 +", "(1 + 2", "1 + 2)", "2 3", "1 ** ", "* 2", "1 $ 2", "()",
                                  "1..2", "abs(1)"])
def test_malformed(expr):
    with pytest.raises(ValueError):
        evaluate(expr)


def test_division_by_zero():
    with pytest.raises(ZeroDivisionError):
        evaluate("1 / (2 - 2)")
