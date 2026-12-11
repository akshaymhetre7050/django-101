"""Item comparison business logic (DT-22): add, remove, clear and compare a shopper's items
side by side."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, IntegerField, OuterRef, QuerySet, Subquery, Value
from django.db.models.functions import Coalesce

from catalog.exceptions import CompareItemExistsError, CompareItemNotFoundError, CompareLimitError
from catalog.models import COMPARE_MAX_ITEMS, CompareItem, Item, Question, Review
from catalog.services import ItemService

# Ratings are shown and compared with one decimal place (same as ReviewService).
_RATING_STEP = Decimal("0.1")


@dataclass(frozen=True)
class ComparisonRow:
    """One compared item with its review / question figures and highlight flags."""

    item: Item
    avg_rating: Decimal | None
    review_count: int
    answered_question_count: int
    is_lowest_price: bool
    is_highest_rating: bool


@dataclass(frozen=True)
class Comparison:
    """A shopper's whole comparison: its rows in the order items were added, and their number."""

    rows: list[ComparisonRow]
    count: int


class CompareService:
    """Service class for item comparison business logic (DT-22).

    Every query filters by ``user_id``, so one user can never read or change another
    user's comparison.
    """

    @staticmethod
    def add_item(user_id: int, item_id: int) -> CompareItem:
        """Add an item to the user's comparison.

        An item that is already in the comparison is reported as such even when the
        comparison is full (the duplicate check runs before the limit check).

        Raises:
            ItemNotFoundError: when the item does not exist.
            CompareItemExistsError: when the item is already in the user's comparison.
            CompareLimitError: when the comparison already holds COMPARE_MAX_ITEMS items.
        """
        ItemService.get_by_id(item_id)
        if CompareService.is_in_comparison(user_id, item_id):
            raise CompareItemExistsError()
        try:
            # Savepoint + user row lock: concurrent adds of one user are serialised, so the
            # count check and the insert cannot interleave (PostgreSQL); on SQLite the
            # database write lock serialises them.
            with transaction.atomic():
                CompareService._lock_user(user_id)
                if CompareItem.objects.filter(user_id=user_id).count() >= COMPARE_MAX_ITEMS:
                    raise CompareLimitError()
                return CompareItem.objects.create(user_id=user_id, item_id=item_id)
        except IntegrityError as exc:
            # A concurrent request added the same item first.
            if CompareService.is_in_comparison(user_id, item_id):
                raise CompareItemExistsError() from exc
            raise

    @staticmethod
    def remove_item(user_id: int, item_id: int) -> None:
        """Remove one item from the user's comparison.

        Raises:
            ItemNotFoundError: when the item does not exist.
            CompareItemNotFoundError: when the item is not in the user's comparison.
        """
        ItemService.get_by_id(item_id)
        deleted, _ = CompareItem.objects.filter(user_id=user_id, item_id=item_id).delete()
        if deleted == 0:
            raise CompareItemNotFoundError()

    @staticmethod
    def clear(user_id: int) -> int:
        """Remove every item from the user's comparison and return how many were removed."""
        _, deleted_by_model = CompareItem.objects.filter(user_id=user_id).delete()
        return deleted_by_model.get(CompareItem._meta.label, 0)

    @staticmethod
    def get_items(user_id: int) -> list[Item]:
        """Return the compared items in the order they were added (one query)."""
        rows = (
            CompareItem.objects.filter(user_id=user_id)
            .select_related("item", "item__category")
            .order_by("created_at", "id")
        )
        return [row.item for row in rows]

    @staticmethod
    def get_item_ids(user_id: int) -> set[int]:
        """Return the ids of the items in the user's comparison (one query)."""
        return set(CompareItem.objects.filter(user_id=user_id).values_list("item_id", flat=True))

    @staticmethod
    def is_in_comparison(user_id: int, item_id: int) -> bool:
        """Return True when the item is in the user's comparison."""
        return CompareItem.objects.filter(user_id=user_id, item_id=item_id).exists()

    @staticmethod
    def get_count(user_id: int) -> int:
        """Return how many items the user has in their comparison (one COUNT query)."""
        return CompareItem.objects.filter(user_id=user_id).count()

    @staticmethod
    def get_comparison(user_id: int) -> Comparison:
        """Return the user's comparison with review figures and highlight flags.

        Runs exactly one SQL query whatever the number of items; rows are in the order
        the items were added.
        """
        rows = list(CompareService._annotated_rows(user_id))
        if not rows:
            return Comparison(rows=[], count=0)
        return Comparison(rows=CompareService._build_rows(rows), count=len(rows))

    @staticmethod
    def _lock_user(user_id: int) -> None:
        """Lock the user's row for the rest of the caller's transaction.

        Serialises concurrent adds of one user; ``select_for_update`` is a no-op on SQLite.
        """
        user_model = get_user_model()
        list(user_model.objects.select_for_update().filter(pk=user_id).values_list("pk", flat=True))

    @staticmethod
    def _annotated_rows(user_id: int) -> QuerySet:
        """Return the user's comparison rows annotated with review / question figures.

        Correlated subqueries (not JOINs), so reviews and questions do not multiply each
        other's rows: ``avg_rating`` (None without reviews), ``review_count`` and
        ``answered_question_count`` (0 when none).
        """
        review_qs = Review.objects.filter(item_id=OuterRef("item_id")).values("item_id")
        answered_qs = (
            Question.objects.filter(item_id=OuterRef("item_id"), answered_at__isnull=False)
            .values("item_id")
            .annotate(v=Count("id"))
            .values("v")[:1]
        )
        review_count_qs = review_qs.annotate(v=Count("id")).values("v")[:1]
        return (
            CompareItem.objects.filter(user_id=user_id)
            .select_related("item", "item__category")
            .annotate(
                avg_rating=Subquery(review_qs.annotate(v=Avg("rating")).values("v")[:1]),
                review_count=Coalesce(
                    Subquery(review_count_qs, output_field=IntegerField()), Value(0)
                ),
                answered_question_count=Coalesce(
                    Subquery(answered_qs, output_field=IntegerField()), Value(0)
                ),
            )
            .order_by("created_at", "id")
        )

    @staticmethod
    def _round_rating(value: object) -> Decimal | None:
        """Round an average rating to one decimal place (half up), or None when there is none."""
        if value is None:
            return None
        return Decimal(str(value)).quantize(_RATING_STEP, rounding=ROUND_HALF_UP)

    @staticmethod
    def _build_rows(rows: list[CompareItem]) -> list[ComparisonRow]:
        """Turn annotated comparison rows (non-empty) into read models with highlight flags.

        Every row with the lowest price is flagged; every row whose rounded rating equals
        the highest rounded rating is flagged; rows without reviews are never flagged.
        """
        ratings = [CompareService._round_rating(row.avg_rating) for row in rows]
        lowest_price = min(row.item.price for row in rows)
        best_rating = max((rating for rating in ratings if rating is not None), default=None)
        return [
            ComparisonRow(
                item=row.item,
                avg_rating=rating,
                review_count=row.review_count,
                answered_question_count=row.answered_question_count,
                is_lowest_price=row.item.price == lowest_price,
                is_highest_rating=rating is not None and rating == best_rating,
            )
            for row, rating in zip(rows, ratings, strict=True)
        ]
