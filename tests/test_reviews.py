"""Model-level tests for catalog.models.Review (DT-3).

Proves the DT-2 integrity rules are enforced by the database itself: rating range,
one review per user per item, cascade delete from item and user, and newest-first
ordering. Service and admin behaviour (DT-4 / DT-5) are covered separately.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from catalog.models import RATING_MAX, RATING_MIN, Item, Review

User = get_user_model()


@pytest.fixture
def reviewer():
    """A registered user who writes reviews."""
    return User.objects.create_user("reviewer@example.com", "secret123")


@pytest.fixture
def item():
    """A catalog item that can be reviewed."""
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


@pytest.mark.parametrize("rating", [RATING_MIN, RATING_MAX])
def test_review_create_boundary_rating_is_saved(item, reviewer, rating):
    """Ratings on the 1 and 5 boundaries are accepted and stored with default comment."""
    review = Review.objects.create(item=item, user=reviewer, rating=rating)

    review.refresh_from_db()
    assert review.rating == rating
    assert review.comment == ""
    assert review.created_at is not None
    assert review.updated_at is not None


@pytest.mark.parametrize("rating", [RATING_MIN - 1, RATING_MAX + 1])
def test_review_create_rating_out_of_range_rejected_by_database(item, reviewer, rating):
    """The CHECK constraint rejects ratings outside 1-5 even when validation is bypassed."""
    with pytest.raises(IntegrityError), transaction.atomic():
        Review.objects.create(item=item, user=reviewer, rating=rating)


def test_review_full_clean_rating_out_of_range_raises_validation_error(item, reviewer):
    """Field validators report an out-of-range rating before it reaches the database."""
    review = Review(item=item, user=reviewer, rating=RATING_MAX + 1)

    with pytest.raises(ValidationError) as excinfo:
        review.full_clean()

    assert "rating" in excinfo.value.message_dict


def test_review_second_review_same_user_same_item_rejected(item, reviewer):
    """A user can review a given item only once (DB unique constraint)."""
    Review.objects.create(item=item, user=reviewer, rating=4)

    with pytest.raises(IntegrityError), transaction.atomic():
        Review.objects.create(item=item, user=reviewer, rating=2)


def test_review_same_user_different_items_allowed(item, reviewer):
    """The uniqueness rule is per item: one user may review several items."""
    other_item = Item.objects.create(name="Saw", price=Decimal("19.99"))
    Review.objects.create(item=item, user=reviewer, rating=4)

    Review.objects.create(item=other_item, user=reviewer, rating=3)

    assert reviewer.reviews.count() == 2


def test_review_delete_item_cascades_to_reviews(item, reviewer):
    """Deleting an item deletes its reviews."""
    Review.objects.create(item=item, user=reviewer, rating=5)

    item.delete()

    assert Review.objects.count() == 0


def test_review_delete_user_cascades_to_reviews(item, reviewer):
    """Deleting a user deletes the reviews they wrote."""
    Review.objects.create(item=item, user=reviewer, rating=5)

    reviewer.delete()

    assert Review.objects.count() == 0


def test_review_default_ordering_is_newest_first(item, reviewer):
    """Reviews are listed newest first (Meta.ordering = -created_at)."""
    other_user = User.objects.create_user("second@example.com", "secret123")
    older = Review.objects.create(item=item, user=reviewer, rating=2)
    newer = Review.objects.create(item=item, user=other_user, rating=4)
    # auto_now_add timestamps can collide at clock resolution; set them explicitly.
    Review.objects.filter(pk=older.pk).update(created_at=newer.created_at - timedelta(hours=1))

    assert list(item.reviews.all()) == [newer, older]
