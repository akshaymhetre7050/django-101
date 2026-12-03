"""Catalog models: categories, items, item reviews and wishlists."""

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

# Star-rating bounds for Review.rating (DT-2: "rating 1-5"). Enforced both by
# field validators (forms / full_clean) and by a database CHECK constraint.
RATING_MIN = 1
RATING_MAX = 5

# Upper bound for a review comment (SEC-04 boundary check); shared by ReviewForm and
# ReviewService. The model's TextField itself has no limit.
REVIEW_COMMENT_MAX_LENGTH = 2000


class Category(models.Model):
    """Category table (FastAPI-101 Category equivalent)."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Item(models.Model):
    """Item table (FastAPI-101 Item equivalent)."""

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="items",
        db_index=True,
    )

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.name


class Review(models.Model):
    """A user's star rating and optional comment for one catalog item (DT-2 / DT-3).

    Integrity rules are enforced at the database level so ratings stay trustworthy
    even when rows are written outside the service layer:

    - one review per user per item (``uniq_review_item_user``);
    - ``rating`` between ``RATING_MIN`` and ``RATING_MAX`` (``review_rating_range``);
    - deleting the item or the user deletes their reviews (``CASCADE``).
    """

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews"
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(RATING_MIN), MaxValueValidator(RATING_MAX)]
    )
    # Empty string rather than NULL for "no comment" (Django convention for text
    # fields): avoids two representations of the same absence.
    comment = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["item", "user"], name="uniq_review_item_user"),
            models.CheckConstraint(
                condition=models.Q(rating__gte=RATING_MIN, rating__lte=RATING_MAX),
                name="review_rating_range",
            ),
        ]

    def __str__(self) -> str:
        return f"Review({self.rating}) of item {self.item_id} by user {self.user_id}"


class WishlistItem(models.Model):
    """One item saved to a shopper's wishlist (DT-19).

    Integrity rules are enforced at the database level:

    - one row per user per item (``uniq_wishlist_user_item``);
    - deleting the item or the user deletes their wishlist rows (``CASCADE``).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlist_items"
    )
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="wishlist_items")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "item"], name="uniq_wishlist_user_item"),
        ]

    def __str__(self) -> str:
        return f"WishlistItem(item {self.item_id}) of user {self.user_id}"
