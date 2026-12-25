from shop.cart import total


def test_no_code():
    assert total([("bear", 2)]) == 4998


def test_welcome_code():
    assert total([("bear", 1), ("card", 1)], "WELCOME10") == 2608
