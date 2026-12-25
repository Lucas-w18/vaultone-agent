from codes import make_code


def test_known_codes():
    assert make_code(123456) == "1234561"
    assert make_code(100000) == "1000007"
    assert make_code(5) == "0000055"
    assert make_code(55) == "0000550"
