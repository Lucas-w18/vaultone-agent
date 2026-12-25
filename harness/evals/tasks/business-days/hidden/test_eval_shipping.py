from datetime import date

from shipping import add_business_days

XMAS = frozenset({date(2026, 12, 25), date(2027, 1, 1)})


def test_plain_weeks():
    assert add_business_days(date(2026, 12, 14), 5) == date(2026, 12, 21)      # Mon + 5 = next Mon
    assert add_business_days(date(2026, 12, 18), 1) == date(2026, 12, 21)      # Fri + 1 = Mon
    assert add_business_days(date(2026, 12, 19), 1) == date(2026, 12, 21)      # Sat + 1 = Mon


def test_holidays_across_the_new_year():
    assert add_business_days(date(2026, 12, 24), 1, XMAS) == date(2026, 12, 28)
    assert add_business_days(date(2026, 12, 30), 2, XMAS) == date(2027, 1, 4)


def test_zero():
    assert add_business_days(date(2026, 12, 16), 0) == date(2026, 12, 16)
    assert add_business_days(date(2026, 12, 19), 0) == date(2026, 12, 21)
    assert add_business_days(date(2026, 12, 25), 0, XMAS) == date(2026, 12, 28)


def test_backwards():
    assert add_business_days(date(2026, 12, 21), -1) == date(2026, 12, 18)
    assert add_business_days(date(2027, 1, 4), -1, XMAS) == date(2026, 12, 31)
    assert add_business_days(date(2026, 12, 28), -2, XMAS) == date(2026, 12, 23)
