from orders import process_orders


def test_mixed_batch():
    r = process_orders([
        {"id": "a", "items": [{"qty": 2, "price": 10}], "country": "us"},
        {"id": "b", "items": [{"qty": 1, "price": 60}], "country": "DE", "express": True},
        {"id": "c", "items": []},
        {"items": [{"qty": 1, "price": 1}]},
    ])
    assert r == {"count": 2, "revenue": 80.0, "shipping": 14.99, "countries": {"US": 1, "DE": 1},
                 "rejected": [("c", "no items"), ("?", "no id")]}
