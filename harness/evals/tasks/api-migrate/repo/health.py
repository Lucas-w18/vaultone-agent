import net


def ping():
    return net.old_fetch(url="/health", retries=5)
