import pytest
from inventory import Ledger


def test_receive_and_ship():
    led = Ledger(); led.receive("bear", 5); led.ship("bear", 2)
    assert led.stock["bear"] == 3


def test_cannot_oversell():
    led = Ledger(); led.receive("bear", 2)
    with pytest.raises(ValueError):
        led.ship("bear", 3)


def test_low_includes_threshold():
    led = Ledger(); led.receive("a", 3); led.receive("b", 10)
    assert led.low(3) == ["a"]


def test_undo_reverts_last():
    led = Ledger(); led.receive("a", 4); led.ship("a", 1); led.undo()
    assert led.stock["a"] == 4 and len(led.history) == 1
