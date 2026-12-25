"""HTTP helpers (a stub transport records calls so tests can see them)."""
CALLS: list[tuple[str, int, float]] = []


def fetch(url: str, *, retries: int = 3, timeout: float = 10.0) -> str:
    CALLS.append((url, retries, timeout))
    return f"<{url}>"

