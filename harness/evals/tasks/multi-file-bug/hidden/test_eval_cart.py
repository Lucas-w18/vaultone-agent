from shop.cart import total


def test_codes_any_case_and_unknown():
    assert total([("box", 2)], "vip25") == 1125
    assert total([("box", 2)], "NOPE") == 1500


def test_rounds_to_nearest_cent():
    # 2499 * 0.25 = 624.75 off -> 625
    assert total([("bear", 1)], "VIP25") == 1874
    # 399 * 0.10 = 39.9 off -> 40
    assert total([("card", 1)], "WELCOME10") == 359
