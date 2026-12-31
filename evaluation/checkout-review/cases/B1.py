import pytest
from subject import item_total, cart_subtotal, calculate_discount, shipping_fee, checkout


def test_item_total_normal():
    assert item_total(2000, 3) == 6000


def test_item_total_price_bounds():
    assert item_total(1000000, 1) == 1000000


def test_item_total_price_zero():
    assert item_total(0, 99) == 0


def test_item_total_type_bool():
    with pytest.raises(TypeError):
        item_total(100, "5")


def test_item_total_bool_price():
    with pytest.raises(TypeError):
        item_total(True, 1)


def test_item_total_price_out_of_range():
    with pytest.raises(ValueError):
        item_total(1000001, 1)


def test_item_total_quantity_zero():
    with pytest.raises(ValueError):
        item_total(10, 0)


def test_cart_subtotal_normal():
    assert cart_subtotal([[1000, 2], [500, 3]]) == 3500


def test_cart_subtotal_zero_price():
    assert cart_subtotal([[0, 1]]) == 0


def test_cart_subtotal_max_items():
    assert cart_subtotal([[1, 1]] * 20) == 20


def test_cart_subtotal_not_mutated():
    items = [[1000, 2], [500, 3]]
    snapshot = [list(p) for p in items]
    assert cart_subtotal(items) == 3500
    assert items == snapshot


def test_cart_subtotal_not_list():
    with pytest.raises(TypeError):
        cart_subtotal("(1000,2)")


def test_cart_subtotal_empty():
    with pytest.raises(ValueError):
        cart_subtotal([])


def test_cart_subtotal_too_long():
    with pytest.raises(ValueError):
        cart_subtotal([[1, 1]] * 21)


def test_cart_subtotal_bad_item_type():
    with pytest.raises(TypeError):
        cart_subtotal([[1000, 2], 5])


def test_cart_subtotal_bad_item_length():
    with pytest.raises(ValueError):
        cart_subtotal([[1000, 2, 9]])


def test_cart_subtotal_propagates():
    with pytest.raises(ValueError):
        cart_subtotal([[1000, 2], [10, 0]])


def test_discount_silver():
    assert calculate_discount(101, "silver", None) == 5


def test_discount_gold():
    assert calculate_discount(101, "gold", None) == 10


def test_discount_save500_ok():
    assert calculate_discount(5000, "gold", "SAVE500") == 1000


def test_discount_save500_too_low():
    with pytest.raises(ValueError):
        calculate_discount(4999, "regular", "SAVE500")


def test_discount_percent10_silver():
    assert calculate_discount(20000, "silver", "PERCENT10") == 2900


def test_discount_percent10_gold_capped():
    assert calculate_discount(20000, "gold", "PERCENT10") == 3000


def test_discount_percent10_too_low():
    with pytest.raises(ValueError):
        calculate_discount(19999, "regular", "PERCENT10")


def test_discount_gold_cap_exact():
    assert calculate_discount(30000, "gold", None) == 3000


def test_discount_gold_cap_exceeded():
    assert calculate_discount(40000, "gold", None) == 3000


def test_discount_zero_subtotal():
    assert calculate_discount(0, "regular", None) == 0


def test_discount_subtotal_bool():
    with pytest.raises(TypeError):
        calculate_discount(True, "regular", None)


def test_discount_subtotal_negative():
    with pytest.raises(ValueError):
        calculate_discount(-1, "regular", None)


def test_discount_bad_membership():
    with pytest.raises(ValueError):
        calculate_discount(1000, "GOLD", None)


def test_discount_membership_type():
    with pytest.raises(TypeError):
        calculate_discount(1000, 5, None)


def test_discount_bad_coupon():
    with pytest.raises(ValueError):
        calculate_discount(20000, "gold", "save500")


def test_discount_coupon_type():
    with pytest.raises(TypeError):
        calculate_discount(20000, "gold", 500)


def test_shipping_city_under():
    assert shipping_fee(14999, "city") == 1200


def test_shipping_city_free():
    assert shipping_fee(15000, "city") == 0


def test_shipping_remote_under():
    assert shipping_fee(19999, "remote") == 2500


def test_shipping_remote_free():
    assert shipping_fee(20000, "remote") == 0


def test_shipping_expedited_free_base():
    assert shipping_fee(15000, "city", True) == 800


def test_shipping_payable_bool():
    with pytest.raises(TypeError):
        shipping_fee(True, "city")


def test_shipping_payable_negative():
    with pytest.raises(ValueError):
        shipping_fee(-1, "city")


def test_shipping_region_type():
    with pytest.raises(TypeError):
        shipping_fee(100, 1)


def test_shipping_region_value():
    with pytest.raises(ValueError):
        shipping_fee(100, "moon")


def test_shipping_expedited_int():
    with pytest.raises(TypeError):
        shipping_fee(100, "city", 1)


def test_co_default():
    assert checkout([(2000, 3)]) == {"subtotal": 6000, "discount": 0, "shipping": 1200, "total": 7200}


def test_co_gold_save500():
    assert checkout([(2000, 3)], "gold", "SAVE500", "city", False) == {"subtotal": 6000, "discount": 1100, "shipping": 1200, "total": 6100}


def test_co_silver_mixed_cart():
    assert checkout([(1000, 2), [500, 3]], "silver", None, "city", False) == {"subtotal": 3500, "discount": 175, "shipping": 1200, "total": 4525}


def test_co_city_free():
    assert checkout([(15000, 1)], "regular", None, "city", False) == {"subtotal": 15000, "discount": 0, "shipping": 0, "total": 15000}


def test_co_below_free_threshold():
    assert checkout([(15000, 1)], "silver", None, "city", False) == {"subtotal": 15000, "discount": 750, "shipping": 1200, "total": 15450}


def test_co_silver_percent10():
    assert checkout([(20000, 1)], "silver", "PERCENT10", "city", False) == {"subtotal": 20000, "discount": 2900, "shipping": 0, "total": 17100}


def test_co_gold_percent10_expedited():
    assert checkout([(20000, 1)], "gold", "PERCENT10", "city", True) == {"subtotal": 20000, "discount": 3000, "shipping": 800, "total": 17800}


def test_co_gold_remote():
    assert checkout([(20000, 1)], "gold", None, "remote", False) == {"subtotal": 20000, "discount": 2000, "shipping": 2500, "total": 20500}


def test_co_capped_remote_expedited():
    assert checkout([(40000, 1)], "silver", "PERCENT10", "remote", True) == {"subtotal": 40000, "discount": 3000, "shipping": 800, "total": 37800}


def test_co_zero_cart():
    assert checkout([(0, 1)], "regular", None, "city", False) == {"subtotal": 0, "discount": 0, "shipping": 1200, "total": 1200}
