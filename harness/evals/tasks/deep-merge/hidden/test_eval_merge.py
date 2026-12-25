import copy

from merge import merge


def test_rules():
    base = {"a": 1, "b": {"x": 1, "y": [1, 2]}, "c": [{"k": 1}], "d": "keep", "e": {"z": 0}}
    over = {"b": {"y": [2, 3], "w": None}, "c": [{"k": 1}, {"k": 2}], "a": None, "f": {"new": True},
            "e": {"q": 1, "!replace": []}}
    assert merge(base, over) == {"b": {"x": 1, "y": [1, 2, 3]}, "c": [{"k": 1}, {"k": 2}], "d": "keep",
                                 "e": {"z": 0, "q": 1}, "f": {"new": True}}


def test_replace_and_order():
    base = {"p": {"a": 1, "b": 2}, "l": [1, 2], "z": 0}
    out = merge(base, {"n": 1, "!replace": ["p", "l"], "p": {"c": 3}, "l": [9]})
    assert out == {"p": {"c": 3}, "l": [9], "z": 0, "n": 1} and list(out) == ["p", "l", "z", "n"]
    assert "!replace" not in merge({"q": {}}, {"q": {"!replace": ["r"], "r": [1]}})["q"]


def test_inputs_untouched_and_result_independent():
    base = {"a": {"b": [1]}, "c": [{"d": 1}]}
    over = {"a": {"b": [2]}, "e": {"f": [3]}}
    b0, o0 = copy.deepcopy(base), copy.deepcopy(over)
    out = merge(base, over)
    out["a"]["b"].append(99); out["e"]["f"].append(99); out["c"][0]["d"] = 99
    assert base == b0 and over == o0


def test_type_change_and_missing_none():
    assert merge({"a": [1]}, {"a": {"x": 1}, "gone": None}) == {"a": {"x": 1}}
