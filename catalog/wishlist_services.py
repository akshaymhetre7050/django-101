"""Wishlist business logic (DT-19): add, remove and list a shopper's saved items."""

from django.db import IntegrityError, transaction

from catalog.exceptions import WishlistItemExistsError, WishlistItemNotFoundError
from catalog.models import WishlistItem
from catalog.services import ItemService


class WishlistService:
    """Service class for wishlist business logic (DT-19)."""

    @staticmethod
    def add_item(user_id: int, item_id: int) -> WishlistItem:
        """Save an item to the user's wishlist and return the new row.

        Raises ItemNotFoundError when the item does not exist and
        WishlistItemExistsError when it is already saved. A concurrent duplicate that
        slips past the existence check is reported as WishlistItemExistsError too,
        because the database constraint ``uniq_wishlist_user_item`` rejects it.
        """
        ItemService.get_by_id(item_id)
        if WishlistService.is_in_wishlist(user_id, item_id):
            raise WishlistItemExistsError()
        try:
            # Savepoint: keeps the connection usable for the follow-up query on
            # PostgreSQL after a failed insert.
            with transaction.atomic():
                return WishlistItem.objects.create(user_id=user_id, item_id=item_id)
        except IntegrityError as exc:
            if WishlistService.is_in_wishlist(user_id, item_id):
                raise WishlistItemExistsError() from exc
            raise

    @staticmethod
    def remove_item(user_id: int, item_id: int) -> None:
        """Remove an item from the user's wishlist.

        Only rows of ``user_id`` are touched, so one user can never change another
        user's wishlist. Raises ItemNotFoundError when the item does not exist and
        WishlistItemNotFoundError when it is not in this user's wishlist.
        """
        ItemService.get_by_id(item_id)
        deleted, _ = WishlistItem.objects.filter(user_id=user_id, item_id=item_id).delete()
        if deleted == 0:
            raise WishlistItemNotFoundError()

    @staticmethod
    def list_items(user_id: int) -> list[WishlistItem]:
        """Return the user's saved items, newest first, with item and category loaded.

        Runs one query: ``item`` and ``item__category`` are fetched with
        ``select_related`` so templates can read them without extra queries.
        """
        # "-id" breaks ties between rows saved within the same timestamp.
        return list(
            WishlistItem.objects.filter(user_id=user_id)
            .select_related("item", "item__category")
            .order_by("-created_at", "-id")
        )

    @staticmethod
    def is_in_wishlist(user_id: int, item_id: int) -> bool:
        """Return True when the item is saved in the user's wishlist."""
        return WishlistItem.objects.filter(user_id=user_id, item_id=item_id).exists()
