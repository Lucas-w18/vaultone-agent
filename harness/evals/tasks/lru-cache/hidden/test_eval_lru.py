import pytest
from lru import LRUCache


def test_eviction_order_and_get_refreshes():
    c = LRUCache(2)
    c.put("a", 1); c.put("b", 2); c.get("a"); c.put("c", 3)
    assert "b" not in c and c.keys() == ["a", "c"] and c.evictions == 1


def test_update_refreshes_and_does_not_grow():
    c = LRUCache(2)
    c.put("a", 1); c.put("b", 2); c.put("a", 9); c.put("c", 3)
    assert c.get("a") == 9 and "b" not in c and len(c) == 2


def test_contains_is_not_a_use():
    c = LRUCache(2)
    c.put("a", 1); c.put("b", 2)
    assert "a" in c
    c.put("c", 3)
    assert "a" not in c


def test_zero_and_negative_and_default():
    c = LRUCache(0)
    c.put("a", 1)
    assert len(c) == 0 and c.get("a", "none") == "none" and c.evictions == 1
    with pytest.raises(ValueError):
        LRUCache(-1)


def test_falsy_values_are_stored():
    c = LRUCache(3)
    c.put("z", 0); c.put("n", None)
    assert c.get("z", 5) == 0 and "n" in c and c.get("n", 5) is None
