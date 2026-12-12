from cart import subtotal


def test_empty():
    assert subtotal([]) == 0


def test_quantity():
    lines = [{"cents": 199, "quantity": 3}]
    assert subtotal(lines) == 597
