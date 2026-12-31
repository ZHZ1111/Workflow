import pytest

from subject import (
    calculate_discount,
    cart_subtotal,
    checkout,
    item_total,
    shipping_fee,
)


def test_item_normal():
    assert item_total(2000, 3) == 6000


def test_item_bounds():
    assert item_total(1_000_000, 99) == 99_000_000


def test_item_type_bool():
    with pytest.raises(TypeError):
        item_total(True, 1)


def test_item_price_range():
    with pytest.raises(ValueError):
        item_total(1_000_001, 1)


def test_item_qty_range():
    with pytest.raises(ValueError):
        item_total(100, 0)


def test_item_type_precedence():
    with pytest.raises(TypeError):
        item_total(2_000_000, "5")


def test_cart_normal_duplicates():
    items = [[1000, 2], [500, 3], [0, 1]]
    snapshot = [[1000, 2], [500, 3], [0, 1]]
    assert cart_subtotal(items) == 3500
    assert items == snapshot


def test_cart_length_20():
    items = [[100, 1] for _ in range(20)]
    assert cart_subtotal(items) == 2000


def test_cart_empty():
    with pytest.raises(ValueError):
        cart_subtotal([])


def test_cart_too_long():
    with pytest.raises(ValueError):
        cart_subtotal([[100, 1] for _ in range(21)])


def test_cart_not_list():
    with pytest.raises(TypeError):
        cart_subtotal(((100, 1),))


def test_cart_item_not_pair():
    with pytest.raises(TypeError):
        cart_subtotal([5])


def test_cart_item_wrong_length():
    with pytest.raises(ValueError):
        cart_subtotal([[100, 1, 2]])


def test_cart_item_tuple():
    assert cart_subtotal([(1000, 2), (500, 3)]) == 3500


def test_discount_silver_floor():
    assert calculate_discount(101, "silver", None) == 5


def test_discount_gold_floor():
    assert calculate_discount(101, "gold", None) == 10


def test_discount_save500_threshold():
    assert calculate_discount(5000, "gold", "SAVE500") == 1000


def test_discount_save500_below():
    with pytest.raises(ValueError):
        calculate_discount(4999, "regular", "SAVE500")


def test_discount_percent_below():
    with pytest.raises(ValueError):
        calculate_discount(19999, "regular", "PERCENT10")


def test_discount_percent_silver():
    assert calculate_discount(20000, "silver", "PERCENT10") == 2900


def test_discount_percent_gold_cap():
    assert calculate_discount(20000, "gold", "PERCENT10") == 3000


def test_discount_gold_at_cap():
    assert calculate_discount(30000, "gold", None) == 3000


def test_discount_gold_cap_exceeded():
    assert calculate_discount(40000, "gold", None) == 3000


def test_discount_zero():
    assert calculate_discount(0, "regular", None) == 0


def test_discount_subtotal_type():
    with pytest.raises(TypeError):
        calculate_discount(True, "regular", None)


def test_discount_subtotal_negative():
    with pytest.raises(ValueError):
        calculate_discount(-1, "regular", None)


def test_discount_membership_type():
    with pytest.raises(TypeError):
        calculate_discount(1000, 5, None)


def test_discount_membership_case():
    with pytest.raises(ValueError):
        calculate_discount(1000, "Gold", None)


def test_discount_coupon_type():
    with pytest.raises(TypeError):
        calculate_discount(1000, "regular", 500)


def test_discount_coupon_empty():
    with pytest.raises(ValueError):
        calculate_discount(1000, "regular", "")


def test_shipping_city_below():
    assert shipping_fee(14999, "city", expedited=False) == 1200


def test_shipping_city_free():
    assert shipping_fee(15000, "city", expedited=False) == 0


def test_shipping_remote_below():
    assert shipping_fee(19999, "remote", expedited=False) == 2500


def test_shipping_remote_free():
    assert shipping_fee(20000, "remote", expedited=False) == 0


def test_shipping_expedited_free_base():
    assert shipping_fee(15000, "city", expedited=True) == 800


def test_shipping_payable_type():
    with pytest.raises(TypeError):
        shipping_fee(True, "city")


def test_shipping_payable_negative():
    with pytest.raises(ValueError):
        shipping_fee(-1, "city")


def test_shipping_region_type():
    with pytest.raises(TypeError):
        shipping_fee(1000, 1)


def test_shipping_region_value():
    with pytest.raises(ValueError):
        shipping_fee(1000, "suburb")


def test_shipping_expedited_int():
    with pytest.raises(TypeError):
        shipping_fee(1000, "city", expedited=1)


def test_checkout_default():
    bill = checkout([(2000, 3)])
    assert bill == {"subtotal": 6000, "discount": 0, "shipping": 1200, "total": 7200}
    assert set(bill) == {"subtotal", "discount", "shipping", "total"}
    assert all(type(value) is int for value in bill.values())


def test_checkout_zero_item():
    assert checkout([(0, 1)]) == {
        "subtotal": 0,
        "discount": 0,
        "shipping": 1200,
        "total": 1200,
    }


def test_checkout_error_propagation():
    with pytest.raises(TypeError):
        checkout([(2000, 3)], membership="gold", coupon="SAVE500", region="city", expedited="yes")


def test_collab_cart_item_accumulation():
    items = [[2000, 3], [500, 4]]
    snapshot = [[2000, 3], [500, 4]]
    assert cart_subtotal(items) == 8000
    assert items == snapshot


def test_collab_cart_item_error():
    with pytest.raises(ValueError):
        cart_subtotal([[1000, 2], [1000, 0]])


def test_collab_checkout_cart_mixed():
    assert checkout([(1000, 2), [500, 3]], membership="silver") == {
        "subtotal": 3500,
        "discount": 175,
        "shipping": 1200,
        "total": 4525,
    }


def test_collab_checkout_gold_save500():
    assert checkout([(2000, 3)], membership="gold", coupon="SAVE500") == {
        "subtotal": 6000,
        "discount": 1100,
        "shipping": 1200,
        "total": 6100,
    }


def test_collab_checkout_percent_cap_expedited():
    assert checkout(
        [(20000, 1)], membership="gold", coupon="PERCENT10", region="city", expedited=True
    ) == {"subtotal": 20000, "discount": 3000, "shipping": 800, "total": 17800}


def test_collab_checkout_remote_large():
    assert checkout(
        [(40000, 1)], membership="silver", coupon="PERCENT10", region="remote", expedited=True
    ) == {"subtotal": 40000, "discount": 3000, "shipping": 800, "total": 37800}


def test_collab_post_discount_drops_threshold():
    assert checkout([(15000, 1)], membership="silver") == {
        "subtotal": 15000,
        "discount": 750,
        "shipping": 1200,
        "total": 15450,
    }


def test_collab_percent_restores_free_shipping():
    assert checkout([(20000, 1)], membership="silver", coupon="PERCENT10") == {
        "subtotal": 20000,
        "discount": 2900,
        "shipping": 0,
        "total": 17100,
    }


def test_collab_checkout_remote_threshold():
    assert checkout([(20000, 1)], membership="gold", region="remote") == {
        "subtotal": 20000,
        "discount": 2000,
        "shipping": 2500,
        "total": 20500,
    }
