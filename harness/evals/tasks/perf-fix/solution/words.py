def group_anagrams(words: list[str]) -> list[list[str]]:
    """Groups words that are anagrams of each other (case-insensitive). Groups appear in the order of their
    first word in the input; words keep their input order inside a group; exact duplicates are kept."""
    groups: dict[str, list[str]] = {}
    for w in words:
        groups.setdefault("".join(sorted(w.lower())), []).append(w)
    return list(groups.values())
