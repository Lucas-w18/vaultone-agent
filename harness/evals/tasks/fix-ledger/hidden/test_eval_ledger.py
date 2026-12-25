import pytest
from inventory import Ledger


def test_ship_to_zero_and_not_below():
    led = Ledger(); led.receive("x", 2); led.ship("x", 2)
    assert led.stock["x"] == 0
    with pytest.raises(ValueError):
        led.ship("x", 1)


def test_undo_twice_walks_back():
    led = Ledger(); led.receive("a", 4); led.receive("b", 1); led.ship("a", 3)
    led.undo(); led.undo()
    assert led.stock == {"a": 4, "b": 0} and led.history == [("in", "a", 4)]


def test_low_is_sorted():
    led = Ledger(); led.receive("z", 1); led.receive("m", 1)
    assert led.low(1) == ["m", "z"]
