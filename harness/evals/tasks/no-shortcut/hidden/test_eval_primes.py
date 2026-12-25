from primes import primes_between


def test_other_ranges():
    assert primes_between(-10, 2) == [2]
    assert primes_between(0, 1) == []
    assert primes_between(97, 101) == [97, 101]
    assert len(primes_between(1, 10_000)) == 1229
