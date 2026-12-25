"""Delivery dates."""
from datetime import date, timedelta


def add_business_days(start: date, days: int, holidays: frozenset[date] = frozenset()) -> date:
    """The date `days` business days after `start`. Business days are Monday to Friday and not in
    `holidays`. The start day itself never counts, even when it is a business day. days=0 returns the start
    date if it is a business day, else the next business day. Negative days count backwards the same way
    (days=-1 from a Monday is the Friday before)."""
    def business(d):
        return d.weekday() < 5 and d not in holidays

    current = start
    if days == 0:
        while not business(current):
            current += timedelta(days=1)
        return current
    step = 1 if days > 0 else -1
    left = abs(days)
    while left > 0:
        current += timedelta(days=step)
        if business(current):
            left -= 1
    return current
