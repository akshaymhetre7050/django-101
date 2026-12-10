"""Review business logic (DT-5): create, update, delete and summarise item reviews."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Avg, Count

from catalog.exceptions import (
    InvalidCommentError,
    InvalidRatingError,
    ReviewExistsError,
    ReviewNotFoundError,
    ReviewNotOwnerError,
)
from catalog.models import RATING_MAX, RATING_MIN, REVIEW_COMMENT_MAX_LENGTH, Item, Review
from catalog.services import ItemService

_REVIEW_UPDATABLE_FIELDS = ("rating", "comment")


class ReviewService:
    """Service class for item review business logic (DT-5)."""

    @staticmethod
    def _validate_rating(rating: int) -> None:
        """Raise InvalidRatingError unless rating is an int in RATING_MIN..RATING_MAX."""
        is_int = isinstance(rating, int) and not isinstance(rating, bool)
        if not is_int or not RATING_MIN <= rating <= RATING_MAX:
            raise InvalidRatingError()

    @staticmethod
    def _clean_comment(comment: object) -> str:
        """Return the comment ready to save: None becomes "".

        Raises InvalidCommentError unless it is a str of at most
        REVIEW_COMMENT_MAX_LENGTH characters.
        """
        if comment is None:
            return ""
        if not isinstance(comment, str) or len(comment) > REVIEW_COMMENT_MAX_LENGTH:
            raise InvalidCommentError()
        return comment

    @staticmethod
    def _get_owned_review(item_id: int, review_id: int, user_id: int) -> Review:
        """Return the item's review if user_id owns it.

        Raises ItemNotFoundError, ReviewNotFoundError (also for a review of another
        item) or ReviewNotOwnerError.
        """
        ItemService.get_by_id(item_id)
        try:
            review = Review.objects.get(pk=review_id, item_id=item_id)
        except Review.DoesNotExist as exc:
            raise ReviewNotFoundError() from exc
        if review.user_id != user_id:
            raise ReviewNotOwnerError()
        return review

    @staticmethod
    def create_review(item_id: int, user_id: int, rating: int, comment: str | None = "") -> Review:
        """Create the user's review of an item (one review per user per item).

        Raises ItemNotFoundError, InvalidRatingError, InvalidCommentError or
        ReviewExistsError. Any other IntegrityError is re-raised unchanged.
        """
        ItemService.get_by_id(item_id)
        ReviewService._validate_rating(rating)
        comment = ReviewService._clean_comment(comment)
        try:
            # Savepoint: keeps the connection usable for the follow-up query on
            # PostgreSQL after a failed insert.
            with transaction.atomic():
                return Review.objects.create(
                    item_id=item_id, user_id=user_id, rating=rating, comment=comment
                )
        except IntegrityError as exc:
            if Review.objects.filter(item_id=item_id, user_id=user_id).exists():
                raise ReviewExistsError() from exc
            raise

    @staticmethod
    def update_review(item_id: int, review_id: int, user_id: int, data: dict) -> Review:
        """Update rating and/or comment of the user's own review.

        Keys other than ``rating`` and ``comment`` are ignored, so ownership and item
        cannot be changed. Raises the errors of ``_get_owned_review``,
        InvalidRatingError and InvalidCommentError.
        """
        review = ReviewService._get_owned_review(item_id, review_id, user_id)
        changes = {key: value for key, value in data.items() if key in _REVIEW_UPDATABLE_FIELDS}
        if "rating" in changes:
            ReviewService._validate_rating(changes["rating"])
        if "comment" in changes:
            changes["comment"] = ReviewService._clean_comment(changes["comment"])
        for field, value in changes.items():
            setattr(review, field, value)
        review.save()
        return review

    @staticmethod
    def delete_review(item_id: int, review_id: int, user_id: int) -> None:
        """Delete the user's own review. Raises the errors of ``_get_owned_review``."""
        ReviewService._get_owned_review(item_id, review_id, user_id).delete()

    @staticmethod
    def get_user_review(item_id: int, user_id: int) -> Review | None:
        """Return the user's review of the item, or None if they have not reviewed it.

        Does not check that the item exists; callers load the item first.
        """
        # The uniq_review_item_user constraint guarantees at most one row.
        return Review.objects.filter(item_id=item_id, user_id=user_id).first()

    @staticmethod
    def get_item_rating_summary(item: Item) -> dict:
        """Return ``{"avg_rating", "review_count"}`` for an item in one query.

        ``avg_rating`` is a Decimal rounded to 2 places, or None when the item has
        no reviews.
        """
        result = Review.objects.filter(item=item).aggregate(
            avg_rating=Avg("rating"), review_count=Count("id")
        )
        avg = result["avg_rating"]
        avg_rating = (
            None
            if avg is None
            else Decimal(str(avg)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )
        return {"avg_rating": avg_rating, "review_count": result["review_count"]}
