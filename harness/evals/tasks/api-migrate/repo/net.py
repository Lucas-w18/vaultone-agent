"""HTTP helpers (a stub transport records calls so tests can see them)."""
CALLS: list[tuple[str, int, float]] = []


def fetch(url: str, *, retries: int = 3, timeout: float = 10.0) -> str:
    CALLS.append((url, retries, timeout))
    return f"<{url}>"


def old_fetch(url, retries=0, timeout=30.0):
    """Deprecated: use fetch()."""
    return fetch(url, retries=retries, timeout=timeout)
