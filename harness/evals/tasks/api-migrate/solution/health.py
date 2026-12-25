import net


def ping():
    return net.fetch("/health", retries=5, timeout=30.0)
