from net import fetch


def user(uid, slow=False):
    return fetch(f"/users/{uid}", retries=0, timeout=60.0 if slow else 5.0)
