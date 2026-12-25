from net import fetch


def products():
    return fetch("/products", retries=0, timeout=30.0)
