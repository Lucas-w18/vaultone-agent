import net


def order(oid):
    return net.old_fetch(f"/orders/{oid}", 2)
