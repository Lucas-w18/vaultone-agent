def group_anagrams(words: list[str]) -> list[list[str]]:
    """Groups words that are anagrams of each other (case-insensitive). Groups appear in the order of their
    first word in the input; words keep their input order inside a group; exact duplicates are kept."""
    groups: list[list[str]] = []
    for w in words:
        for g in groups:
            if sorted(g[0].lower()) == sorted(w.lower()):
                g.append(w)
                break
        else:
            groups.append([w])
    return groups
