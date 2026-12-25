from net import fetch

ENDPOINTS = ["/sales", "/stock"]


def all_reports():
    return [fetch(e, retries=1, timeout=15) for e in ENDPOINTS]
