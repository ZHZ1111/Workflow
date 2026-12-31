import pytest
from subject import item_total, cart_subtotal, calculate_discount, shipping_fee, checkout


def test_item_normal():
    assert item_total(2000, 3) == 6000


def test_item_price_boundaries():
    assert item_total(1000000, 1) == 1000000
    assert item_total(0, 1) == 0


def test_item_price_too_high():
    with pytest.raises(ValueError):
        item_total(1000001, 1)


def test_item_quantity_boundaries():
    assert item_total(0, 99) == 0
    assert item_total(1, 1) == 1


def test_item_quantity_zero():
    with pytest.raises(ValueError):
        item_total(100, 0)


def test_item_bool_type():
    with pytest.raises(TypeError):
        item_total(True, 1)


def test_cart_normal():
    items = [[1000, 2], (500, 3)]
    snapshot = [[1000, 2], (500, 3)]
    assert cart_subtotal(items) == 3500
    assert items == snapshot


def test_cart_empty():
    with pytest.raises(ValueError):
        cart_subtotal([])


def test_cart_not_list():
    with pytest.raises(TypeError):
        cart_subtotal(((100, 1),))


def test_cart_bad_item_type():
    with pytest.raises(TypeError):
        cart_subtotal([[100, 1], 5])


def test_cart_bad_item_length():
    with pytest.raises(ValueError):
        cart_subtotal([[100, 1, 2]])


def test_cart_item_error_propagates():
    with pytest.raises(ValueError):
        cart_subtotal([[100, 1], [100, 0]])


def test_discount_silver_table():
    assert calculate_discount(101, "silver", None) == 5


def test_discount_gold_table():
    assert calculate_discount(101, "gold", None) == 10


def test_discount_save500_ok():
    assert calculate_discount(5000, "gold", "SAVE500") == 1000


def test_discount_save500_below():
    with pytest.raises(ValueError):
        calculate_discount(4999, "regular", "SAVE500")


def test_discount_percent_silver():
    assert calculate_discount(20000, "silver", "PERCENT10") == 2900


def test_discount_percent_cap():
    assert calculate_discount(20000, "gold", "PERCENT10") == 3000


def test_discount_percent_below():
    with pytest.raises(ValueError):
        calculate_discount(19999, "regular", "PERCENT10")


def test_discount_gold_cap():
    assert calculate_discount(30000, "gold", None) == 3000
    assert calculate_discount(40000, "gold", None) == 3000


def test_discount_bool_subtotal():
    with pytest.raises(TypeError):
        calculate_discount(True, "regular", None)


def test_discount_negative_subtotal():
    with pytest.raises(ValueError):
        calculate_discount(-1, "regular", None)


def test_discount_bad_membership():
    with pytest.raises(ValueError):
        calculate_discount(1000, "GOLD", None)


def test_discount_bad_membership_type():
    with pytest.raises(TypeError):
        calculate_discount(1000, 3, None)


def test_discount_bad_coupon_type():
    with pytest.raises(TypeError):
        calculate_discount(1000, "regular", 5)


def test_discount_bad_coupon_value():
    with pytest.raises(ValueError):
        calculate_discount(1000, "regular", "save500")


def test_shipping_city_threshold():
    assert shipping_fee(15000, "city") == 0


def test_shipping_city_below():
    assert shipping_fee(14999, "city") == 1200


def test_shipping_remote_threshold():
    assert shipping_fee(20000, "remote") == 0


def test_shipping_remote_below():
    assert shipping_fee(19999, "remote") == 2500


def test_shipping_expedited_freebase():
    assert shipping_fee(20000, "city", True) == 800


def test_shipping_bool_payable():
    with pytest.raises(TypeError):
        shipping_fee(True, "city")


def test_shipping_negative_payable():
    with pytest.raises(ValueError):
        shipping_fee(-1, "city")


def test_shipping_bad_region_type():
    with pytest.raises(TypeError):
        shipping_fee(1000, 5)


def test_shipping_bad_region_value():
    with pytest.raises(ValueError):
        shipping_fee(1000, "suburb")


def test_shipping_int_expedited():
    with pytest.raises(TypeError):
        shipping_fee(1000, "city", 1)


def test_checkout_default():
    assert checkout([(2000, 3)]) == {"subtotal": 6000, "discount": 0, "shipping": 1200, "total": 7200}


def test_checkout_zero_price():
    assert checkout([(0, 1)]) == {"subtotal": 0, "discount": 0, "shipping": 1200, "total": 1200}


def test_checkout_propagates_error():
    with pytest.raises(ValueError):
        checkout([(2000, 3)], coupon="PERCENT10")


def test_checkout_output_shape():
    result = checkout([(2000, 3)], membership="gold", coupon="SAVE500")
    assert set(result.keys()) == {"subtotal", "discount", "shipping", "total"}
    assert all(type(v) is int for v in result.values())


def test_checkout_inmutability():
    items = [[1000, 2], (500, 3)]
    snapshot = [[1000, 2], (500, 3)]
    result = checkout(items, membership="silver")
    assert result["subtotal"] == 3500
    assert items == snapshot


def test_checkout_determinism():
    items = [(2000, 3)]
    first = checkout(items, membership="gold", coupon="SAVE500")
    second = checkout(items, membership="gold", coupon="SAVE500")
    assert first == second
    assert first is not second
    assert first == {"subtotal": 6000, "discount": 1100, "shipping": 1200, "total": 6100}
    assert second == {"subtotal": 6000, "discount": 1100, "shipping": 1200, "total": 6100}


def test_collab_cart_repeats():
    assert cart_subtotal([[2000, 3], [2000, 3]]) == 12000


def test_collab_checkout_gold_save():
    assert checkout([(2000, 3)], membership="gold", coupon="SAVE500", region="city", expedited=False) == {"subtotal": 6000, "discount": 1100, "shipping": 1200, "total": 6100}


def test_collab_checkout_mixed_types():
    assert checkout([(1000, 2), [500, 3]], membership="silver", coupon=None, region="city", expedited=False) == {"subtotal": 3500, "discount": 175, "shipping": 1200, "total": 4525}


def test_collab_checkout_drop_below_free():
    assert checkout([(15000, 1)], membership="silver", coupon=None, region="city", expedited=False) == {"subtotal": 15000, "discount": 750, "shipping": 1200, "total": 15450}


def test_collab_checkout_free_city():
    assert checkout([(15000, 1)], membership="regular", coupon=None, region="city", expedited=False) == {"subtotal": 15000, "discount": 0, "shipping": 0, "total": 15000}


def test_collab_checkout_percent_silver():
    assert checkout([(20000, 1)], membership="silver", coupon="PERCENT10", region="city", expedited=False) == {"subtotal": 20000, "discount": 2900, "shipping": 0, "total": 17100}


def test_collab_checkout_gold_percent_cap_expedited():
    assert checkout([(20000, 1)], membership="gold", coupon="PERCENT10", region="city", expedited=True) == {"subtotal": 20000, "discount": 3000, "shipping": 800, "total": 17800}


def test_collab_checkout_remote():
    assert checkout([(20000, 1)], membership="gold", coupon=None, region="remote", expedited=False) == {"subtotal": 20000, "discount": 2000, "shipping": 2500, "total": 20500}


def test_collab_checkout_large_remote():
    assert checkout([(40000, 1)], membership="silver", coupon="PERCENT10", region="remote", expedited=True) == {"subtotal": 40000, "discount": 3000, "shipping": 800, "total": 37800}
