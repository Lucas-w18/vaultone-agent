from slug import slugify


def test_basic_and_accents():
    assert slugify("Crème Brûlée Mug") == "creme-brulee-mug"
    assert slugify("Señor Piñata") == "senor-pinata"


def test_ampersand_and_runs():
    assert slugify("Salt & Pepper -- Set!!") == "salt-and-pepper-set"


def test_edges_trimmed_and_non_latin_dropped():
    assert slugify("  ***Rose Bear***  ") == "rose-bear"
    assert slugify("熊 Bear 🐻") == "bear"


def test_cut_at_word_boundary():
    assert slugify("Everbloom rose bear with gift box and card", max_len=20) == "everbloom-rose-bear"
    assert slugify("abcdefghijklmnopqrstuvwxyz", max_len=10) == "abcdefghij"


def test_empty():
    assert slugify("!!!") == "item"
    assert slugify("") == "item"
