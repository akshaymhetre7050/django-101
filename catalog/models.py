"""Catalog models: categories, items, item reviews, wishlists, item questions,
shopping carts and item comparisons."""

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

# Star-rating bounds for Review.rating (DT-2: "rating 1-5"). Enforced both by
# field validators (forms / full_clean) and by a database CHECK constraint.
RATING_MIN = 1
RATING_MAX = 5

# Upper bound for a review comment (SEC-04 boundary check); shared by ReviewForm and
# ReviewService. The model's TextField itself has no limit.
REVIEW_COMMENT_MAX_LENGTH = 2000

# Question / answer length bounds (DT-20); shared by QuestionForm, AnswerForm and QuestionService.
QUESTION_TEXT_MIN_LENGTH = 10
QUESTION_TEXT_MAX_LENGTH = 500
ANSWER_TEXT_MAX_LENGTH = 1000

# Cart line quantity bounds (DT-21); shared by CartQuantityForm, CartService and the DB constraint.
CART_QUANTITY_MIN = 1
CART_QUANTITY_MAX = 10

# Maximum number of items in one shopper's comparison (DT-22); enforced by CompareService.
COMPARE_MAX_ITEMS = 4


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


def _display_name(user: AbstractBaseUser) -> str:
    """Public display name: the e-mail local part, so full addresses are not published."""
    return user.email.split("@", 1)[0]


class Question(models.Model):
    """A shopper's question about one catalog item, answered by staff (DT-20).

    "Answered" means ``answered_at`` is set. Integrity rules are enforced at the
    database level:

    - ``question_answer_consistent``: the answer text and ``answered_at`` are both
      set or both empty, so an answer always has a time and a time always has text;
    - deleting the item or the author deletes the question (``CASCADE``);
    - deleting the answering staff user keeps the answer and clears ``answered_by``.
    """

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="questions")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="questions"
    )
    text = models.CharField(max_length=QUESTION_TEXT_MAX_LENGTH)
    # Empty string rather than NULL for "not answered yet" (same convention as Review.comment).
    answer = models.TextField(blank=True, default="")
    answered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="answered_questions",
    )
    answered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(answer="", answered_at__isnull=True)
                    | (~models.Q(answer="") & models.Q(answered_at__isnull=False))
                ),
                name="question_answer_consistent",
            ),
        ]

    @property
    def is_answered(self) -> bool:
        """True once staff have answered the question."""
        return self.answered_at is not None

    @property
    def author_name(self) -> str:
        """Display name of the person who asked."""
        return _display_name(self.author)

    @property
    def answerer_name(self) -> str:
        """Display name of the answering staff user, or "Staff" when that account is gone."""
        if self.answered_by is None:
            return "Staff"
        return _display_name(self.answered_by)

    def __str__(self) -> str:
        return f"Question {self.pk} on item {self.item_id} by user {self.author_id}"


class CartItem(models.Model):
    """One line of a shopper's shopping cart (DT-21).

    Integrity rules are enforced at the database level:

    - one row per user per item (``uniq_cart_user_item``);
    - ``quantity`` between ``CART_QUANTITY_MIN`` and ``CART_QUANTITY_MAX``
      (``cart_quantity_range``);
    - deleting the item or the user deletes their cart lines (``CASCADE``).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart_items"
    )
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="cart_items")
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(CART_QUANTITY_MIN), MaxValueValidator(CART_QUANTITY_MAX)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "item"], name="uniq_cart_user_item"),
            models.CheckConstraint(
                condition=models.Q(
                    quantity__gte=CART_QUANTITY_MIN, quantity__lte=CART_QUANTITY_MAX
                ),
                name="cart_quantity_range",
            ),
        ]

    def __str__(self) -> str:
        return f"CartItem({self.quantity} x item {self.item_id}) of user {self.user_id}"


class CompareItem(models.Model):
    """One item in a shopper's side-by-side comparison (DT-22).

    Integrity rules are enforced at the database level:

    - one row per user per item (``uniq_compare_user_item``);
    - deleting the item or the user deletes their comparison rows (``CASCADE``).

    At most ``COMPARE_MAX_ITEMS`` rows per user is a service rule (CompareService).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="compare_items"
    )
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="compare_items")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "item"], name="uniq_compare_user_item"),
        ]

    def __str__(self) -> str:
        return f"CompareItem(item {self.item_id}) of user {self.user_id}"
