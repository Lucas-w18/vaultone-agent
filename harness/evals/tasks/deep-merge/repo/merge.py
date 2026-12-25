def merge(base: dict, override: dict) -> dict:
    """Merges override into base and returns a new dict; neither input is modified (not even nested values).

    For each key in override:
      - value None: the key is removed from the result (no error if base lacks it).
      - both values are dicts: merged recursively by these same rules.
      - both values are lists: base's items, then override's items not already in the result, in order
        (items may be unhashable, e.g. dicts).
      - the key "!replace" in an override dict: its value (a list of key names) says which keys of this
        dict take override's value as is, without merging; "!replace" itself never appears in the result.
      - anything else: override's value wins.
    Keys keep base's order, and keys new in override follow in override's order.
    """
    raise NotImplementedError
