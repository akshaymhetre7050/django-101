"""Unit tests for catalog.review_services.ReviewService (DT-5 / DT-6).

Covers create / update / delete with owner checks, the domain errors that replace raw
IntegrityErrors (duplicate review, rating out of range), not-found paths and the item
rating summary. Model-level constraints are tested in tests/test_reviews.py.
"""

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError

from catalog.exceptions import (
    InvalidCommentError,
    InvalidRatingError,
    ItemNotFoundError,
    ReviewExistsError,
    ReviewNotFoundError,
    ReviewNotOwnerError,
)
from catalog.models import RATING_MAX, RATING_MIN, REVIEW_COMMENT_MAX_LENGTH, Item, Review
from catalog.review_services import ReviewService

User = get_user_model()

UNKNOWN_ID = 999_999


@pytest.fixture
def owner():
    """The user who owns the fixture review."""
    return User.objects.create_user("owner@example.com", "secret123")


@pytest.fixture
def other_user():
    """A second user who does not own the fixture review."""
    return User.objects.create_user("other@example.com", "secret123")


@pytest.fixture
def item():
    """The catalog item under review."""
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


@pytest.fixture
def other_item():
    """A second catalog item."""
    return Item.objects.create(name="Saw", price=Decimal("19.99"))


@pytest.fixture
def review(item, owner):
    """The owner's review of the item."""
    return Review.objects.create(item=item, user=owner, rating=4, comment="Solid")


@pytest.mark.parametrize("rating", [RATING_MIN, RATING_MAX])
def test_create_review_valid_rating_is_stored(item, owner, rating):
    """Boundary ratings are stored; the comment defaults to an empty string."""
    created = ReviewService.create_review(item.id, owner.id, rating)

    created.refresh_from_db()
    assert (created.item_id, created.user_id) == (item.id, owner.id)
    assert created.rating == rating
    assert created.comment == ""


def test_create_review_comment_is_stored(item, owner):
    """The supplied comment is saved with the review."""
    created = ReviewService.create_review(item.id, owner.id, RATING_MAX, "Great")

    assert Review.objects.get(pk=created.pk).comment == "Great"


def test_create_review_unknown_item_raises_item_not_found(owner):
    """An unknown item id raises ItemNotFoundError and writes nothing."""
    with pytest.raises(ItemNotFoundError):
        ReviewService.create_review(UNKNOWN_ID, owner.id, RATING_MAX)

    assert Review.objects.count() == 0


@pytest.mark.parametrize("rating", [RATING_MIN - 1, RATING_MAX + 1, True, "5", None])
def test_create_review_invalid_rating_raises_and_writes_nothing(item, owner, rating):
    """Out-of-range or non-integer ratings raise InvalidRatingError, not IntegrityError."""
    with pytest.raises(InvalidRatingError):
        ReviewService.create_review(item.id, owner.id, rating)

    assert Review.objects.count() == 0


def test_create_review_none_comment_is_stored_as_empty_string(item, owner):
    """A None comment is normalised to an empty string, never NULL."""
    created = ReviewService.create_review(item.id, owner.id, RATING_MAX, None)

    assert Review.objects.get(pk=created.pk).comment == ""


def test_create_review_comment_at_max_length_is_stored(item, owner):
    """A comment of exactly REVIEW_COMMENT_MAX_LENGTH characters is accepted."""
    comment = "x" * REVIEW_COMMENT_MAX_LENGTH

    created = ReviewService.create_review(item.id, owner.id, RATING_MAX, comment)

    assert Review.objects.get(pk=created.pk).comment == comment


@pytest.mark.parametrize("comment", ["x" * (REVIEW_COMMENT_MAX_LENGTH + 1), 123, ["a"]])
def test_create_review_invalid_comment_raises_and_writes_nothing(item, owner, comment):
    """Too long or non-text comments raise InvalidCommentError and write nothing."""
    with pytest.raises(InvalidCommentError):
        ReviewService.create_review(item.id, owner.id, RATING_MAX, comment)

    assert Review.objects.count() == 0


def test_create_review_duplicate_raises_review_exists(item, owner, review):
    """A second review by the same user for the same item raises ReviewExistsError."""
    with pytest.raises(ReviewExistsError):
        ReviewService.create_review(item.id, owner.id, RATING_MAX)

    assert Review.objects.count() == 1


def test_create_review_other_user_same_item_is_allowed(item, other_user, review):
    """A different user may review an item that already has a review."""
    ReviewService.create_review(item.id, other_user.id, RATING_MAX)

    assert Review.objects.filter(item=item).count() == 2


def test_create_review_unrelated_integrity_error_is_reraised(item, owner):
    """An IntegrityError that is not a duplicate is not mislabelled as ReviewExistsError."""
    with patch.object(Review.objects, "create", side_effect=IntegrityError):
        with pytest.raises(IntegrityError):
            ReviewService.create_review(item.id, owner.id, RATING_MAX)


def test_update_review_owner_changes_rating_and_comment(item, owner, review):
    """The owner can change rating and comment."""
    updated = ReviewService.update_review(
        item.id, review.id, owner.id, {"rating": RATING_MAX, "comment": "Better"}
    )

    review.refresh_from_db()
    assert updated.pk == review.pk
    assert (review.rating, review.comment) == (RATING_MAX, "Better")


def test_update_review_none_comment_is_stored_as_empty_string(item, owner, review):
    """A None comment on update is normalised to an empty string."""
    ReviewService.update_review(item.id, review.id, owner.id, {"comment": None})

    review.refresh_from_db()
    assert review.comment == ""


@pytest.mark.parametrize("comment", ["x" * (REVIEW_COMMENT_MAX_LENGTH + 1), 123, ["a"]])
def test_update_review_invalid_comment_raises_and_row_unchanged(item, owner, review, comment):
    """Too long or non-text comments raise InvalidCommentError and leave the row unchanged."""
    with pytest.raises(InvalidCommentError):
        ReviewService.update_review(item.id, review.id, owner.id, {"comment": comment})

    review.refresh_from_db()
    assert review.comment == "Solid"


def test_update_review_ignores_ownership_fields(item, other_item, other_user, owner, review):
    """Keys other than rating and comment cannot move the review to another user or item."""
    ReviewService.update_review(
        item.id,
        review.id,
        owner.id,
        {"user_id": other_user.id, "item_id": other_item.id, "comment": "Same"},
    )

    review.refresh_from_db()
    assert (review.user_id, review.item_id) == (owner.id, item.id)
    assert review.comment == "Same"


def test_update_review_other_user_raises_not_owner_and_row_unchanged(item, other_user, review):
    """A non-owner gets ReviewNotOwnerError and the review is not modified."""
    with pytest.raises(ReviewNotOwnerError):
        ReviewService.update_review(item.id, review.id, other_user.id, {"rating": RATING_MIN})

    review.refresh_from_db()
    assert (review.rating, review.comment) == (4, "Solid")


@pytest.mark.parametrize("rating", [RATING_MIN - 1, RATING_MAX + 1])
def test_update_review_invalid_rating_raises_and_row_unchanged(item, owner, review, rating):
    """An out-of-range rating raises InvalidRatingError and nothing is saved."""
    with pytest.raises(InvalidRatingError):
        ReviewService.update_review(item.id, review.id, owner.id, {"rating": rating})

    review.refresh_from_db()
    assert review.rating == 4


@pytest.mark.parametrize("action", ["update", "delete"])
@pytest.mark.parametrize("where", ["unknown_review", "review_of_other_item"])
def test_change_review_not_found_raises_review_not_found(
    action, where, item, other_item, owner, review
):
    """An unknown review id, or a review id under a different item, is not found."""
    review_id = UNKNOWN_ID if where == "unknown_review" else review.id
    item_id = item.id if where == "unknown_review" else other_item.id

    with pytest.raises(ReviewNotFoundError):
        if action == "update":
            ReviewService.update_review(item_id, review_id, owner.id, {"rating": RATING_MAX})
        else:
            ReviewService.delete_review(item_id, review_id, owner.id)

    assert Review.objects.filter(pk=review.pk).exists()


@pytest.mark.parametrize("action", ["update", "delete"])
def test_change_review_unknown_item_raises_item_not_found(action, owner, review):
    """An unknown item id raises ItemNotFoundError before the review is looked up."""
    with pytest.raises(ItemNotFoundError):
        if action == "update":
            ReviewService.update_review(UNKNOWN_ID, review.id, owner.id, {"rating": RATING_MAX})
        else:
            ReviewService.delete_review(UNKNOWN_ID, review.id, owner.id)


def test_delete_review_owner_removes_row(item, owner, review):
    """The owner can delete their review."""
    ReviewService.delete_review(item.id, review.id, owner.id)

    assert not Review.objects.filter(pk=review.pk).exists()


def test_delete_review_other_user_raises_not_owner_and_row_remains(item, other_user, review):
    """A non-owner gets ReviewNotOwnerError and the review is kept."""
    with pytest.raises(ReviewNotOwnerError):
        ReviewService.delete_review(item.id, review.id, other_user.id)

    assert Review.objects.filter(pk=review.pk).exists()


def test_get_item_rating_summary_no_reviews_returns_none_and_zero(item):
    """An item without reviews has no average and a count of 0."""
    summary = ReviewService.get_item_rating_summary(item)

    assert summary == {"avg_rating": None, "review_count": 0}


def test_get_item_rating_summary_averages_only_this_item(item, other_item, owner, other_user):
    """The average is rounded to 2 places and ignores reviews of other items."""
    third = User.objects.create_user("third@example.com", "secret123")
    # 4 + 5 + 5 = 14 / 3 = 4.666... -> 4.67 proves rounding.
    for user, rating in [(owner, 4), (other_user, 5), (third, 5)]:
        Review.objects.create(item=item, user=user, rating=rating)
    Review.objects.create(item=other_item, user=owner, rating=RATING_MIN)

    summary = ReviewService.get_item_rating_summary(item)

    assert summary == {"avg_rating": Decimal("4.67"), "review_count": 3}


def test_get_item_rating_summary_uses_one_query(item, owner, django_assert_num_queries):
    """The summary is computed with a single aggregate query."""
    Review.objects.create(item=item, user=owner, rating=RATING_MAX)

    with django_assert_num_queries(1):
        ReviewService.get_item_rating_summary(item)


def test_get_user_review_existing_returns_review(item, owner, review):
    """DT-14: the user's own review of the item is returned."""
    assert ReviewService.get_user_review(item.id, owner.id) == review


def test_get_user_review_other_user_returns_none(item, other_user, review):
    """DT-14: a user who has not reviewed the item gets None."""
    assert ReviewService.get_user_review(item.id, other_user.id) is None


def test_get_user_review_other_item_returns_none(other_item, owner, review):
    """DT-14: a review of a different item is not returned."""
    assert ReviewService.get_user_review(other_item.id, owner.id) is None
