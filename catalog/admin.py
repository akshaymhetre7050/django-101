"""Django Admin registration for the catalog app: categories, items, reviews (DT-4)
and wishlist items (DT-19)."""

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from catalog.models import Category, Item, Review, WishlistItem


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
