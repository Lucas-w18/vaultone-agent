from codes import make_code


def test_every_code_has_one_check_digit():
    for n in range(0, 1_000_000, 997):
        code = make_code(n)
        assert len(code) == 7 and code[:6] == f"{n:06d}"
        total = sum(int(d) * (3, 1)[i % 2] for i, d in enumerate(code[:6]))
        assert (total + int(code[6])) % 10 == 0
