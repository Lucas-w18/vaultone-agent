import threading

from limiter import TokenBucket


def test_never_more_than_capacity_with_a_frozen_clock():
    for _ in range(30):
        b = TokenBucket(rate=0.0, capacity=50, clock=lambda: 0.0)
        got = []
        start = threading.Barrier(16)

        def worker():
            start.wait()
            got.append(sum(b.try_acquire() for _ in range(20)))
        threads = [threading.Thread(target=worker) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sum(got) == 50


def test_refills_over_time():
    now = [0.0]
    b = TokenBucket(rate=2.0, capacity=2, clock=lambda: now[0])
    assert b.try_acquire() and b.try_acquire() and not b.try_acquire()
    now[0] = 0.5
    assert b.try_acquire() and not b.try_acquire()
    now[0] = 10.0
    assert sum(b.try_acquire() for _ in range(5)) == 2
