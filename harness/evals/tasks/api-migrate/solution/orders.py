import net


def order(oid):
    return net.fetch(f"/orders/{oid}", retries=2, timeout=30.0)
