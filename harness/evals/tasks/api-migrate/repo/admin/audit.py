from net import old_fetch


def audit(day):
    args = (f"/audit/{day}", 4)
    return old_fetch(*args)
