class LRUCache:
    """A least-recently-used cache.

    LRUCache(capacity): capacity >= 0; a capacity of 0 stores nothing (each put is evicted at once and counts
        as an eviction).
    get(key, default=None): the value, and marks the key as most recently used; default if absent.
    put(key, value): stores or updates the value and marks the key most recently used; when the cache is
        over capacity, evicts the least recently used key.
    len(cache), `key in cache` (does NOT count as a use).
    evictions: how many keys have been evicted so far.
    keys(): the keys from least to most recently used.
    Raises ValueError for a negative capacity.
    """
