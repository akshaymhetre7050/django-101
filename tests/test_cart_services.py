"""Unit tests for catalog.cart_services.CartService and the CartItem model (DT-21).

Covers add / update / remove / clear / totals / count, quantity validation, per-user
isolation, query counts, DB constraints and cascade deletes.
"""

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from catalog.cart_services import CartService
from catalog.exceptions import (
    CartItemNotFoundError,
    InvalidCartQuantityError,
    ItemNotFoundError,
)
from catalog.models import CartItem, Item

User = get_user_model()

UNKNOWN_ID = 999_999


@pytest.fixture
def owner():
    """The user whose cart is tested."""
    return User.objects.create_user("owner@example.com", "secret123")


@pytest.fixture
def other_user():
    """A second user."""
    return User.objects.create_user("other@example.com", "secret123")


@pytest.fixture
def item():
    """A catalog item."""
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


@pytest.fixture
def other_item():
    """A second catalog item."""
    return Item.objects.create(name="Saw", price=Decimal("0.10"))


def _quantity(user, entry):
    return CartItem.objects.get(user=user, item=entry).quantity


def test_add_creates_line_with_default_and_given_quantity(owner, item, other_item):
    """AC1: add creates a line with quantity 1 or the given quantity."""
    assert CartService.add_item(owner.pk, item.pk).quantity == 1
    assert CartService.add_item(owner.pk, other_item.pk, 4).quantity == 4


def test_add_same_item_increments_single_line(owner, item):
    """AC1: adding again increases the quantity, never a second row."""
    CartService.add_item(owner.pk, item.pk, 2)
    line = CartService.add_item(owner.pk, item.pk, 3)

    assert line.quantity == 5
    assert CartItem.objects.filter(user=owner, item=item).count() == 1


def test_add_beyond_maximum_raises_and_leaves_line(owner, item):
    """AC10: a result above 10 is rejected and nothing changes."""
    CartService.add_item(owner.pk, item.pk, 8)

    with pytest.raises(InvalidCartQuantityError) as info:
        CartService.add_item(owner.pk, item.pk, 3)

    assert "at most 10" in str(info.value.detail)
    assert _quantity(owner, item) == 8


@pytest.mark.parametrize("bad", [0, 11, -1, "3", 2.5, True, None])
def test_add_rejects_invalid_quantity(owner, item, bad):
    """AC2: invalid quantities raise and create nothing."""
    with pytest.raises(InvalidCartQuantityError):
        CartService.add_item(owner.pk, item.pk, bad)

    assert CartItem.objects.count() == 0


@pytest.mark.parametrize("bad", [0, 11, -1, "3", 2.5, True, None])
def test_update_rejects_invalid_quantity(owner, item, bad):
    """AC2: invalid quantities raise and leave the line unchanged."""
    CartService.add_item(owner.pk, item.pk, 2)

    with pytest.raises(InvalidCartQuantityError):
        CartService.update_quantity(owner.pk, item.pk, bad)

    assert _quantity(owner, item) == 2


def test_update_sets_quantity(owner, item):
    """AC4: update sets the line quantity."""
    CartService.add_item(owner.pk, item.pk, 2)

    assert CartService.update_quantity(owner.pk, item.pk, 7).quantity == 7


def test_unknown_item_raises_item_not_found(owner):
    """AC5: add / update / remove of an unknown item raise ItemNotFoundError."""
    with pytest.raises(ItemNotFoundError):
        CartService.add_item(owner.pk, UNKNOWN_ID)
    with pytest.raises(ItemNotFoundError):
        CartService.update_quantity(owner.pk, UNKNOWN_ID, 1)
    with pytest.raises(ItemNotFoundError):
        CartService.remove_item(owner.pk, UNKNOWN_ID)


def test_update_and_remove_of_other_users_line_raise_not_found(owner, other_user, item):
    """AC5: a line that exists only in another user's cart is not found, and untouched."""
    CartService.add_item(other_user.pk, item.pk, 3)

    with pytest.raises(CartItemNotFoundError):
        CartService.update_quantity(owner.pk, item.pk, 5)
    with pytest.raises(CartItemNotFoundError):
        CartService.remove_item(owner.pk, item.pk)

    assert _quantity(other_user, item) == 3


def test_remove_deletes_line(owner, item):
    """AC4: remove deletes the line."""
    CartService.add_item(owner.pk, item.pk)

    CartService.remove_item(owner.pk, item.pk)

    assert CartItem.objects.count() == 0


def test_clear_returns_count_and_keeps_other_carts(owner, other_user, item, other_item):
    """AC4: clear removes only the user's lines and returns how many."""
    CartService.add_item(owner.pk, item.pk)
    CartService.add_item(owner.pk, other_item.pk)
    CartService.add_item(other_user.pk, item.pk)

    assert CartService.clear(owner.pk) == 2
    assert CartService.clear(owner.pk) == 0
    assert CartItem.objects.filter(user=other_user).count() == 1


def test_get_cart_totals_use_decimal_with_two_places(owner, item, other_item):
    """AC3: line and grand totals are 2-decimal Decimals (9.99 x 3, 0.10 x 3)."""
    CartService.add_item(owner.pk, item.pk, 3)
    CartService.add_item(owner.pk, other_item.pk, 3)

    cart = CartService.get_cart(owner.pk)

    totals = {line.item.pk: line.line_total for line in cart.lines}
    assert totals == {item.pk: Decimal("29.97"), other_item.pk: Decimal("0.30")}
    assert cart.grand_total == Decimal("30.27")
    assert cart.count == 6
    for value in (*totals.values(), cart.grand_total):
        assert isinstance(value, Decimal)
        assert value.as_tuple().exponent == -2


def test_get_cart_empty(owner):
    """AC3/AC13: an empty cart has a 0.00 grand total and count 0."""
    cart = CartService.get_cart(owner.pk)

    assert cart.lines == []
    assert cart.grand_total == Decimal("0.00")
    assert cart.grand_total.as_tuple().exponent == -2
    assert cart.count == 0


def test_get_cart_newest_updated_first(owner, item, other_item):
    """The most recently changed line comes first."""
    CartService.add_item(owner.pk, item.pk)
    CartService.add_item(owner.pk, other_item.pk)
    CartService.add_item(owner.pk, item.pk)

    assert [line.item.pk for line in CartService.get_cart(owner.pk).lines] == [
        item.pk,
        other_item.pk,
    ]


@pytest.mark.parametrize("count", [1, 5])
def test_get_cart_runs_one_query(owner, count, django_assert_num_queries):
    """AC7: one query regardless of the number of lines."""
    for i in range(count):
        entry = Item.objects.create(name=f"Item {i}", price=Decimal("1.00"))
        CartService.add_item(owner.pk, entry.pk, 2)

    with django_assert_num_queries(1):
        cart = CartService.get_cart(owner.pk)

    assert len(cart.lines) == count


def test_get_count_sums_quantities_in_one_query(owner, item, other_item, django_assert_num_queries):
    """AC7: count is the sum of quantities, in one aggregate query; 0 when empty."""
    with django_assert_num_queries(1):
        assert CartService.get_count(owner.pk) == 0
    CartService.add_item(owner.pk, item.pk, 2)
    CartService.add_item(owner.pk, other_item.pk, 3)

    with django_assert_num_queries(1):
        assert CartService.get_count(owner.pk) == 5


def test_duplicate_user_item_violates_unique_constraint(owner, item):
    """The (user, item) pair is unique in the database."""
    CartItem.objects.create(user=owner, item=item)

    with pytest.raises(IntegrityError), transaction.atomic():
        CartItem.objects.create(user=owner, item=item)


@pytest.mark.parametrize("bad", [0, 11])
def test_quantity_range_check_constraint(owner, item, bad):
    """The DB rejects quantities outside 1..10."""
    with pytest.raises(IntegrityError), transaction.atomic():
        CartItem.objects.create(user=owner, item=item, quantity=bad)


def test_deleting_item_or_user_cascades(owner, other_user, item, other_item):
    """AC8: deleting an item or a user removes their cart rows."""
    CartService.add_item(owner.pk, item.pk)
    CartService.add_item(other_user.pk, other_item.pk)

    item.delete()
    assert CartItem.objects.filter(user=owner).count() == 0
    other_user.delete()
    assert CartItem.objects.count() == 0


def test_str(owner, item):
    """__str__ names quantity, item and user."""
    line = CartItem.objects.create(user=owner, item=item, quantity=2)

    assert str(line) == f"CartItem(2 x item {item.pk}) of user {owner.pk}"


def _lose_race(owner, item, winner_quantity):
    """Create the winner's line, then make the first lookups miss so add_item tries to insert."""
    CartItem.objects.create(user=owner, item=item, quantity=winner_quantity)
    real_increment = CartService._increment
    calls = iter([False])
    return (
        patch.object(
            CartService,
            "_increment",
            side_effect=lambda *a: next(calls, None) is not False and real_increment(*a),
        ),
        patch.object(CartService, "_has_line", side_effect=[False, True]),
    )


def test_concurrent_create_retries_increment(owner, item):
    """A create that loses the race falls back to incrementing the winner's line."""
    increment, has_line = _lose_race(owner, item, 2)

    with increment, has_line:
        line = CartService.add_item(owner.pk, item.pk, 3)

    assert line.quantity == 5


def test_concurrent_create_over_maximum_raises(owner, item):
    """A lost race whose merged quantity exceeds 10 raises and keeps the winner's line."""
    increment, has_line = _lose_race(owner, item, 9)

    with increment, has_line, pytest.raises(InvalidCartQuantityError):
        CartService.add_item(owner.pk, item.pk, 3)

    assert _quantity(owner, item) == 9


def test_unexpected_integrity_error_is_reraised(owner, item):
    """An IntegrityError with no row behind it is not swallowed."""
    with patch.object(CartItem.objects, "create", side_effect=IntegrityError("boom")):
        with pytest.raises(IntegrityError):
            CartService.add_item(owner.pk, item.pk)
