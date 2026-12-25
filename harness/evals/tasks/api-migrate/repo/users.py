from net import old_fetch as get


def user(uid, slow=False):
    return get(f"/users/{uid}", timeout=60.0 if slow else 5.0)
