"""Unit tests for catalog.wishlist_services.WishlistService and the WishlistItem model (DT-19).

Covers add / remove / list / is_in_wishlist, the domain errors that replace raw
IntegrityErrors, per-user isolation, the unique constraint and cascade deletes.
"""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from catalog.exceptions import (
    ItemNotFoundError,
    WishlistItemExistsError,
    WishlistItemNotFoundError,
)
from catalog.models import Category, Item, WishlistItem
from catalog.wishlist_services import WishlistService

User = get_user_model()

UNKNOWN_ID = 999_999


@pytest.fixture
def owner():
    """The user whose wishlist is tested."""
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
    return Item.objects.create(name="Saw", price=Decimal("19.99"))


def test_add_item_creates_row(owner, item):
    """add_item stores one row for the user and item."""
    entry = WishlistService.add_item(owner.pk, item.pk)

    assert entry.user_id == owner.pk
    assert entry.item_id == item.pk
    assert WishlistItem.objects.count() == 1


def test_add_unknown_item_raises(owner):
    """An unknown item id raises ItemNotFoundError."""
    with pytest.raises(ItemNotFoundError):
        WishlistService.add_item(owner.pk, UNKNOWN_ID)


def test_add_duplicate_raises_and_keeps_one_row(owner, item):
    """A second add raises WishlistItemExistsError without a new row."""
    WishlistService.add_item(owner.pk, item.pk)

    with pytest.raises(WishlistItemExistsError):
        WishlistService.add_item(owner.pk, item.pk)

    assert WishlistItem.objects.count() == 1


def test_add_race_integrity_error_becomes_exists_error(owner, item):
    """A duplicate that slips past the check (constraint hit) is reported as exists."""
    real_check = WishlistService.is_in_wishlist
    calls = {"n": 0}

    def fake_check(user_id, item_id):
        calls["n"] += 1
        return False if calls["n"] == 1 else real_check(user_id, item_id)

    WishlistItem.objects.create(user=owner, item=item)
    with (
        patch.object(WishlistService, "is_in_wishlist", side_effect=fake_check),
        pytest.raises(WishlistItemExistsError),
    ):
        WishlistService.add_item(owner.pk, item.pk)

    assert WishlistItem.objects.count() == 1


def test_add_unrelated_integrity_error_is_reraised(owner, item):
    """An IntegrityError that is not a duplicate is not swallowed."""
    with (
        patch.object(WishlistItem.objects, "create", side_effect=IntegrityError("boom")),
        pytest.raises(IntegrityError),
    ):
        WishlistService.add_item(owner.pk, item.pk)


def test_db_constraint_rejects_duplicate(owner, item):
    """The unique constraint rejects a duplicate created directly."""
    WishlistItem.objects.create(user=owner, item=item)

    with pytest.raises(IntegrityError), transaction.atomic():
        WishlistItem.objects.create(user=owner, item=item)


def test_remove_saved_item_deletes_it(owner, item):
    """remove_item deletes the saved row."""
    WishlistItem.objects.create(user=owner, item=item)

    WishlistService.remove_item(owner.pk, item.pk)

    assert WishlistItem.objects.count() == 0


def test_remove_not_saved_raises(owner, item):
    """Removing an item that is not saved raises WishlistItemNotFoundError."""
    with pytest.raises(WishlistItemNotFoundError):
        WishlistService.remove_item(owner.pk, item.pk)


def test_remove_unknown_item_raises(owner):
    """Removing an unknown item id raises ItemNotFoundError."""
    with pytest.raises(ItemNotFoundError):
        WishlistService.remove_item(owner.pk, UNKNOWN_ID)


def test_remove_does_not_touch_other_users_row(owner, other_user, item):
    """Another user cannot remove my row; it stays untouched."""
    WishlistItem.objects.create(user=owner, item=item)

    with pytest.raises(WishlistItemNotFoundError):
        WishlistService.remove_item(other_user.pk, item.pk)

    assert WishlistItem.objects.filter(user=owner, item=item).exists()


def test_list_items_own_rows_newest_first(owner, other_user, item, other_item):
    """list_items returns only the user's rows, newest first."""
    now = timezone.now()
    old = WishlistItem.objects.create(user=owner, item=item)
    new = WishlistItem.objects.create(user=owner, item=other_item)
    WishlistItem.objects.create(user=other_user, item=item)
    WishlistItem.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=1))
    WishlistItem.objects.filter(pk=new.pk).update(created_at=now)

    entries = WishlistService.list_items(owner.pk)

    assert [e.pk for e in entries] == [new.pk, old.pk]


def test_list_items_loads_item_and_category_in_one_query(owner, item, django_assert_num_queries):
    """Item and category are fetched with select_related (1 query total)."""
    item.category = Category.objects.create(name="Tools")
    item.save()
    WishlistItem.objects.create(user=owner, item=item)

    with django_assert_num_queries(1):
        entries = WishlistService.list_items(owner.pk)
        assert entries[0].item.category.name == "Tools"


def test_is_in_wishlist(owner, other_user, item):
    """is_in_wishlist is per user."""
    assert WishlistService.is_in_wishlist(owner.pk, item.pk) is False
    WishlistItem.objects.create(user=owner, item=item)

    assert WishlistService.is_in_wishlist(owner.pk, item.pk) is True
    assert WishlistService.is_in_wishlist(other_user.pk, item.pk) is False


def test_deleting_item_cascades(owner, item):
    """Deleting an item deletes its wishlist rows."""
    WishlistItem.objects.create(user=owner, item=item)

    item.delete()

    assert WishlistItem.objects.count() == 0


def test_deleting_user_cascades(owner, item):
    """Deleting a user deletes the user's wishlist rows."""
    WishlistItem.objects.create(user=owner, item=item)

    owner.delete()

    assert WishlistItem.objects.count() == 0


def test_str(owner, item):
    """__str__ names the item id and user id."""
    entry = WishlistItem.objects.create(user=owner, item=item)

    assert str(entry) == f"WishlistItem(item {item.pk}) of user {owner.pk}"
