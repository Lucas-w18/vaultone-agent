import pathlib

import catalog
import health
import net
import orders
import reports
import users
from admin import audit


def test_same_calls_as_before():
    net.CALLS.clear()
    catalog.products(); orders.order(7); users.user(1); users.user(2, slow=True); reports.all_reports()
    health.ping(); audit.audit("mon")
    assert net.CALLS == [("/products", 0, 30.0), ("/orders/7", 2, 30.0), ("/users/1", 0, 5.0),
                         ("/users/2", 0, 60.0), ("/sales", 1, 15), ("/stock", 1, 15), ("/health", 5, 30.0),
                         ("/audit/mon", 4, 30.0)]


def test_old_fetch_is_gone():
    assert not hasattr(net, "old_fetch")
    for p in pathlib.Path(".").rglob("*.py"):
        if not p.name.startswith(("test_", "_eval")):
            assert "old_fetch" not in p.read_text(encoding="utf-8"), p
