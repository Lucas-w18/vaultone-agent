from net import old_fetch

ENDPOINTS = ["/sales", "/stock"]


def all_reports():
    return [old_fetch(e, 1, 15) for e in ENDPOINTS]
