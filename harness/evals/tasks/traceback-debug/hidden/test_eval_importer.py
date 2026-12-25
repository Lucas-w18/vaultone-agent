from datetime import date

from importer import import_orders

BATCH = ["ORD-88;bear:1;2026-12-13", "ORD-89;card:2,box;2026-12-13", "ORD-90;bear:1,bear:1;2026-12-13",
         "ORD-91;box:x;2026-12-13", "ORD-92;card:1;2026-13-01", "", "garbage"]


def test_batch_0412():
    orders, bad = import_orders(BATCH)
    assert [o.id for o in orders] == ["ORD-88", "ORD-90"] and bad == 4
    assert orders[1].items == {"bear": 2} and orders[0].day == date(2026, 12, 13)
