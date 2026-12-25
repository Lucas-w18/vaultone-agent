import catalog
import net
import orders


def test_products_and_orders():
    net.CALLS.clear()
    assert catalog.products() == "</products>"
    orders.order(7)
    assert net.CALLS == [("/products", 0, 30.0), ("/orders/7", 2, 30.0)]
