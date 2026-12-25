from net import fetch


def audit(day):
    return fetch(f"/audit/{day}", retries=4, timeout=30.0)
