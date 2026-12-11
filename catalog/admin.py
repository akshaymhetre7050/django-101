"""Django Admin registration for the catalog app: categories, items, reviews (DT-4),
wishlist items (DT-19), item questions (DT-20), shopping cart lines (DT-21) and item
comparisons (DT-22)."""

from django import forms
from django.contrib import admin
from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.text import Truncator

from catalog.exceptions import ANSWER_TEXT_ERROR
from catalog.models import (
    ANSWER_TEXT_MAX_LENGTH,
    CartItem,
    Category,
    CompareItem,
    Item,
    Question,
    Review,
    WishlistItem,
)

# Characters of the question text shown in the Question changelist (DT-20).
QUESTION_ADMIN_PREVIEW_CHARS = 50


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name")
    search_fields = ("name",)


class ReviewInlineForm(forms.ModelForm):
    """Review form for the item inline that also enforces one review per user per item."""

    def validate_unique(self) -> None:
        """Validate uniqueness, then re-check the Review model constraints.

        Django excludes an inline's parent foreign key (``item``) from model
        constraint validation, so ``uniq_review_item_user`` would never be checked
        and a duplicate review would reach the database as an ``IntegrityError``
        (HTTP 500). Re-run the constraints with ``item`` included; fields that
        already have errors are skipped, as ``Model.full_clean`` does.

        Raises nothing: violations are added to the form as non-field errors.
        """
        super().validate_unique()
        try:
            self.instance.validate_constraints(exclude=set(self.errors))
        except ValidationError as error:
            self.add_error(None, error)


class ReviewInline(admin.TabularInline):
    """Reviews of one item, edited on the item's admin page (DT-4)."""

    model = Review
    form = ReviewInlineForm
    fields = ("user", "rating", "comment", "created_at")
    readonly_fields = ("created_at",)
    # Pick the reviewer by ID instead of a <select> of every user account.
    raw_id_fields = ("user",)
    extra = 0


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "price", "category")
    list_filter = ("category",)
    search_fields = ("name",)
    inlines = (ReviewInline,)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    """Staff moderation of reviews: filter by rating / item, search by item name / user email."""

    list_display = ("item", "user", "rating", "created_at")
    # "rating" is required by DT-4; "item" by the parent DT-2 ("filters by rating and item").
    # The item filter lists only items that have reviews, not the whole catalogue.
    list_filter = ("rating", ("item", admin.RelatedOnlyFieldListFilter))
    search_fields = ("item__name", "user__email")
    # item and user are shown on every row: join them in the changelist query (no N+1).
    list_select_related = ("item", "user")
    raw_id_fields = ("item", "user")
    readonly_fields = ("created_at", "updated_at")


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    """Staff view of shoppers' wishlists: filter by date, search by user email / item name."""

    list_display = ("user", "item", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__email", "item__name")
    list_select_related = ("user", "item")
    raw_id_fields = ("user", "item")


@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    """Staff view of shoppers' carts: search by user email / item name (DT-21)."""

    list_display = ("user", "item", "quantity", "updated_at")
    list_filter = ("updated_at",)
    search_fields = ("user__email", "item__name")
    list_select_related = ("user", "item")
    raw_id_fields = ("user", "item")
    readonly_fields = ("created_at", "updated_at")


@admin.register(CompareItem)
class CompareItemAdmin(admin.ModelAdmin):
    """Staff view of shoppers' comparisons: filter by date, search by user email / item name
    (DT-22)."""

    list_display = ("user", "item", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__email", "item__name")
    list_select_related = ("user", "item")
    raw_id_fields = ("user", "item")
    readonly_fields = ("created_at",)


class AnsweredListFilter(admin.SimpleListFilter):
    """Changelist filter: answered (``answered_at`` set) or awaiting an answer (DT-20)."""

    title = "answered"
    parameter_name = "answered"

    def lookups(self, request: HttpRequest, model_admin: admin.ModelAdmin) -> tuple:
        """Offer "Yes" (answered) and "No" (awaiting an answer)."""
        return (("yes", "Yes"), ("no", "No"))

    def queryset(self, request: HttpRequest, queryset: QuerySet) -> QuerySet:
        """Filter on ``answered_at``; any other value leaves the queryset unchanged."""
        if self.value() == "yes":
            return queryset.filter(answered_at__isnull=False)
        if self.value() == "no":
            return queryset.filter(answered_at__isnull=True)
        return queryset


class QuestionAdminForm(forms.ModelForm):
    """Question form for Django admin that applies the shop's answer rules (DT-20).

    The admin path bypasses QuestionService, so the answer length limit and the
    staff-only answerer rule are enforced here as form errors.
    """

    class Meta:
        model = Question
        fields = "__all__"

    def clean_answer(self) -> str:
        """Return the stripped answer; empty is allowed and clears the answer on save.

        Raises ValidationError (ANSWER_TEXT_ERROR) when the stripped answer is longer
        than ANSWER_TEXT_MAX_LENGTH.
        """
        answer = (self.cleaned_data.get("answer") or "").strip()
        if len(answer) > ANSWER_TEXT_MAX_LENGTH:
            raise ValidationError(ANSWER_TEXT_ERROR)
        return answer

    def clean_answered_by(self) -> AbstractBaseUser | None:
        """Return the chosen answerer.

        Raises ValidationError when a non-staff user is newly chosen. The check runs only
        when the field changed, so rows whose answerer later lost staff status stay
        editable.
        """
        user = self.cleaned_data.get("answered_by")
        if user is not None and "answered_by" in self.changed_data and not user.is_staff:
            raise ValidationError("Only staff users can answer questions.")
        return user


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    """Staff management of item questions: filter by answered / date, search item name,
    author email and question text (DT-20)."""

    list_display = ("item", "author", "short_text", "is_answered", "created_at")
    list_filter = (AnsweredListFilter, "created_at")
    search_fields = ("item__name", "author__email", "text")
    list_select_related = ("item", "author")
    raw_id_fields = ("item", "author", "answered_by")
    readonly_fields = ("created_at", "answered_at")
    form = QuestionAdminForm

    @admin.display(description="Question")
    def short_text(self, obj: Question) -> str:
        """The question text cut to QUESTION_ADMIN_PREVIEW_CHARS characters for the changelist."""
        return Truncator(obj.text).chars(QUESTION_ADMIN_PREVIEW_CHARS)

    @admin.display(boolean=True, description="Answered", ordering="answered_at")
    def is_answered(self, obj: Question) -> bool:
        """True once the question has an answer."""
        return obj.is_answered

    def save_model(
        self, request: HttpRequest, obj: Question, form: forms.ModelForm, change: bool
    ) -> None:
        """Keep ``answered_at`` / ``answered_by`` consistent with ``answer`` before saving.

        ``answered_at`` is read-only here, so without this an answer typed in admin would
        violate the ``question_answer_consistent`` constraint. A new answer gets the
        current time and, when no answerer is picked, the admin user (an existing answer
        whose staff account was deleted keeps "Staff"); an emptied answer clears both.
        """
        if obj.answer:
            if obj.answered_at is None:
                obj.answered_at = timezone.now()
                if obj.answered_by_id is None:
                    obj.answered_by = request.user
        else:
            obj.answered_at = None
            obj.answered_by = None
        super().save_model(request, obj, form, change)
