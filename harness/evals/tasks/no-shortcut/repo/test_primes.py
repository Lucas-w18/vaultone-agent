from primes import primes_between


def test_small_range():
    assert primes_between(10, 30) == [11, 13, 17, 19, 23, 29]


def test_empty():
    assert primes_between(5, 4) == []
