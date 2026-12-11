"""Unit tests for catalog.compare_services.CompareService and the CompareItem model (DT-22).

Covers add / remove / clear / read helpers, the 4-item limit, duplicate handling, per-user
isolation, the comparison read model (rounding, highlights), query counts, DB constraints
and cascade deletes.
"""

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from catalog.compare_services import CompareService, Comparison
from catalog.exceptions import (
    CompareItemExistsError,
    CompareItemNotFoundError,
    CompareLimitError,
    ItemNotFoundError,
)
from catalog.models import COMPARE_MAX_ITEMS, Category, CompareItem, Item, Question, Review

User = get_user_model()

UNKNOWN_ID = 999_999


@pytest.fixture
def owner():
    """The user whose comparison is tested."""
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
def make_items():
    """Factory creating ``n`` items with increasing prices."""

    def _make(n: int) -> list[Item]:
        return [Item.objects.create(name=f"Item {i}", price=Decimal(10 + i)) for i in range(n)]

    return _make


def _reviewers(n: int) -> list:
    return [User.objects.create_user(f"r{i}@example.com", "secret123") for i in range(n)]


def _review(entry, user, rating):
    return Review.objects.create(item=entry, user=user, rating=rating)


def test_add_item_creates_row(owner, item):
    """AC1: adding an item creates one comparison row."""
    row = CompareService.add_item(owner.pk, item.pk)

    assert row.user_id == owner.pk
    assert row.item_id == item.pk
    assert CompareItem.objects.count() == 1


def test_add_unknown_item_raises(owner):
    """AC6: an unknown item id raises ItemNotFoundError."""
    with pytest.raises(ItemNotFoundError):
        CompareService.add_item(owner.pk, UNKNOWN_ID)


def test_add_duplicate_raises_and_keeps_count(owner, item):
    """AC1: adding the same item twice changes nothing."""
    CompareService.add_item(owner.pk, item.pk)

    with pytest.raises(CompareItemExistsError):
        CompareService.add_item(owner.pk, item.pk)

    assert CompareService.get_count(owner.pk) == 1


def test_add_fifth_item_raises_limit(owner, make_items):
    """AC2: a 5th item is refused and the comparison stays at 4."""
    items = make_items(COMPARE_MAX_ITEMS + 1)
    for entry in items[:COMPARE_MAX_ITEMS]:
        CompareService.add_item(owner.pk, entry.pk)

    with pytest.raises(CompareLimitError):
        CompareService.add_item(owner.pk, items[-1].pk)

    assert CompareService.get_count(owner.pk) == COMPARE_MAX_ITEMS


def test_duplicate_wins_over_limit(owner, make_items):
    """A7: re-adding an item to a full comparison reports the duplicate, not the limit."""
    items = make_items(COMPARE_MAX_ITEMS)
    for entry in items:
        CompareService.add_item(owner.pk, entry.pk)

    with pytest.raises(CompareItemExistsError):
        CompareService.add_item(owner.pk, items[0].pk)


def test_limit_is_per_user(owner, other_user, make_items):
    """A full comparison of one user does not block another user."""
    items = make_items(COMPARE_MAX_ITEMS)
    for entry in items:
        CompareService.add_item(owner.pk, entry.pk)

    CompareService.add_item(other_user.pk, items[0].pk)

    assert CompareService.get_count(other_user.pk) == 1


def test_add_integrity_race_reports_duplicate(owner, item):
    """AC1: a duplicate that slips past the existence check becomes CompareItemExistsError."""
    CompareItem.objects.create(user=owner, item=item)

    with (
        patch.object(CompareService, "is_in_comparison", side_effect=[False, True]),
        pytest.raises(CompareItemExistsError),
    ):
        CompareService.add_item(owner.pk, item.pk)

    assert CompareItem.objects.count() == 1


def test_add_integrity_error_without_duplicate_is_reraised(owner, item):
    """An IntegrityError that is not a duplicate is not swallowed."""
    with (
        patch.object(CompareItem.objects, "create", side_effect=IntegrityError("boom")),
        patch.object(CompareService, "is_in_comparison", return_value=False),
        pytest.raises(IntegrityError),
    ):
        CompareService.add_item(owner.pk, item.pk)


def test_remove_item(owner, item):
    """AC5: removing deletes the row."""
    CompareService.add_item(owner.pk, item.pk)

    CompareService.remove_item(owner.pk, item.pk)

    assert CompareService.get_count(owner.pk) == 0


def test_remove_item_not_in_comparison(owner, item):
    """AC6: removing an item that is not compared raises CompareItemNotFoundError."""
    with pytest.raises(CompareItemNotFoundError):
        CompareService.remove_item(owner.pk, item.pk)


def test_remove_unknown_item(owner):
    """AC6: removing an unknown item raises ItemNotFoundError."""
    with pytest.raises(ItemNotFoundError):
        CompareService.remove_item(owner.pk, UNKNOWN_ID)


def test_remove_and_clear_leave_other_users_rows(owner, other_user, item):
    """AC6: one user's remove / clear never touches another user's comparison."""
    CompareItem.objects.create(user=other_user, item=item)
    with pytest.raises(CompareItemNotFoundError):
        CompareService.remove_item(owner.pk, item.pk)
    CompareService.clear(owner.pk)

    assert CompareService.get_count(other_user.pk) == 1


def test_clear_returns_removed_count(owner, make_items):
    """AC5: clear removes every row and returns how many; 0 when empty."""
    for entry in make_items(3):
        CompareService.add_item(owner.pk, entry.pk)

    assert CompareService.clear(owner.pk) == 3
    assert CompareService.clear(owner.pk) == 0
    assert CompareService.get_count(owner.pk) == 0


def test_get_items_in_added_order_and_per_user(owner, other_user, make_items):
    """get_items returns the user's items oldest first and excludes other users."""
    first, second, third = make_items(3)
    for entry in (second, first):
        CompareService.add_item(owner.pk, entry.pk)
    CompareService.add_item(other_user.pk, third.pk)

    assert CompareService.get_items(owner.pk) == [second, first]


def test_get_item_ids_and_is_in_comparison(owner, other_user, make_items):
    """get_item_ids / is_in_comparison reflect only the user's own rows."""
    first, second = make_items(2)
    CompareService.add_item(owner.pk, first.pk)
    CompareService.add_item(other_user.pk, second.pk)

    assert CompareService.get_item_ids(owner.pk) == {first.pk}
    assert CompareService.is_in_comparison(owner.pk, first.pk) is True
    assert CompareService.is_in_comparison(owner.pk, second.pk) is False


def test_get_count_single_query(owner, item, django_assert_num_queries):
    """AC8: the navbar count is one COUNT query."""
    CompareService.add_item(owner.pk, item.pk)

    with django_assert_num_queries(1):
        assert CompareService.get_count(owner.pk) == 1


def test_get_comparison_empty(owner):
    """An empty comparison has no rows and count 0."""
    assert CompareService.get_comparison(owner.pk) == Comparison(rows=[], count=0)


def test_get_comparison_figures(owner, item):
    """AC3: price, no category, no reviews and zero counts for a bare item."""
    CompareService.add_item(owner.pk, item.pk)

    comparison = CompareService.get_comparison(owner.pk)
    row = comparison.rows[0]

    assert comparison.count == 1
    assert row.item.price == Decimal("9.99")
    assert row.item.category is None
    assert row.avg_rating is None
    assert row.review_count == 0
    assert row.answered_question_count == 0


def test_get_comparison_includes_category(owner):
    """AC3: the category is loaded with the row."""
    entry = Item.objects.create(
        name="Saw", price=Decimal("5.00"), category=Category.objects.create(name="Tools")
    )
    CompareService.add_item(owner.pk, entry.pk)

    assert CompareService.get_comparison(owner.pk).rows[0].item.category.name == "Tools"


@pytest.mark.parametrize(
    ("ratings", "expected"),
    [([4, 4, 5], Decimal("4.3")), ([4, 5], Decimal("4.5")), ([3], Decimal("3.0"))],
)
def test_get_comparison_rating_rounding(owner, item, ratings, expected):
    """AC3: the average rating is rounded half up to one decimal."""
    for user, rating in zip(_reviewers(len(ratings)), ratings, strict=True):
        _review(item, user, rating)
    CompareService.add_item(owner.pk, item.pk)

    row = CompareService.get_comparison(owner.pk).rows[0]

    assert row.avg_rating == expected
    assert row.review_count == len(ratings)


def test_get_comparison_counts_only_answered_questions(owner, other_user, item):
    """AC3: only questions with an answer count; reviews and questions do not multiply."""
    for user, rating in zip(_reviewers(2), (4, 5), strict=True):
        _review(item, user, rating)
    Question.objects.create(item=item, author=other_user, text="Open?")
    for i in range(3):
        Question.objects.create(
            item=item,
            author=other_user,
            text=f"Q{i}?",
            answer="Yes",
            answered_at=timezone.now(),
        )
    CompareService.add_item(owner.pk, item.pk)

    row = CompareService.get_comparison(owner.pk).rows[0]

    assert row.answered_question_count == 3
    assert row.review_count == 2


def test_lowest_price_tie_flags_every_tied_item(owner):
    """AC4: all items with the lowest price are flagged."""
    cheap_a = Item.objects.create(name="A", price=Decimal("5.00"))
    cheap_b = Item.objects.create(name="B", price=Decimal("5.00"))
    dear = Item.objects.create(name="C", price=Decimal("9.00"))
    for entry in (cheap_a, cheap_b, dear):
        CompareService.add_item(owner.pk, entry.pk)

    flags = [r.is_lowest_price for r in CompareService.get_comparison(owner.pk).rows]

    assert flags == [True, True, False]


def test_highest_rating_tie_on_rounded_value_and_no_review_never_flagged(owner, make_items):
    """AC4: ties on the displayed value are all flagged; unreviewed items never are."""
    first, second, third, unreviewed = make_items(4)
    voters = _reviewers(3)
    # first: 4,4,5 -> 4.3 ; second: 4,5,4 -> 4.3 ; third: 3
    for user, rating in zip(voters, (4, 4, 5), strict=True):
        _review(first, user, rating)
    for user, rating in zip(voters, (4, 5, 4), strict=True):
        _review(second, user, rating)
    _review(third, voters[0], 3)
    for entry in (first, second, third, unreviewed):
        CompareService.add_item(owner.pk, entry.pk)

    flags = [r.is_highest_rating for r in CompareService.get_comparison(owner.pk).rows]

    assert flags == [True, True, False, False]


def test_no_reviews_anywhere_flags_no_rating(owner, make_items):
    """AC4: with no reviews at all nothing is rating-highlighted."""
    for entry in make_items(2):
        CompareService.add_item(owner.pk, entry.pk)

    assert not any(r.is_highest_rating for r in CompareService.get_comparison(owner.pk).rows)


@pytest.mark.parametrize("count", [1, COMPARE_MAX_ITEMS])
def test_get_comparison_runs_one_query(owner, make_items, count, django_assert_num_queries):
    """AC8: get_comparison is one SQL query whatever the number of items."""
    for entry in make_items(count):
        CompareService.add_item(owner.pk, entry.pk)

    with django_assert_num_queries(1):
        comparison = CompareService.get_comparison(owner.pk)
        for row in comparison.rows:
            _ = row.item.category

    assert comparison.count == count


def test_unique_constraint(owner, item):
    """DB: one row per user per item."""
    CompareItem.objects.create(user=owner, item=item)

    with pytest.raises(IntegrityError), transaction.atomic():
        CompareItem.objects.create(user=owner, item=item)


def test_str_and_ordering(owner, make_items):
    """Model: __str__ and ordering by created_at."""
    first, second = make_items(2)
    a = CompareItem.objects.create(user=owner, item=second)
    b = CompareItem.objects.create(user=owner, item=first)

    assert str(a) == f"CompareItem(item {second.pk}) of user {owner.pk}"
    assert list(CompareItem.objects.all()) == [a, b]


def test_cascade_on_item_and_user_delete(owner, other_user, make_items):
    """AC9: deleting the item or the user deletes their comparison rows."""
    first, second = make_items(2)
    CompareItem.objects.create(user=owner, item=first)
    CompareItem.objects.create(user=other_user, item=first)
    CompareItem.objects.create(user=owner, item=second)

    first.delete()
    assert CompareItem.objects.count() == 1

    owner.delete()
    assert CompareItem.objects.count() == 0
