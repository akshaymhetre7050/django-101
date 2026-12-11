"""Shopping cart business logic (DT-21): add, update, remove, clear and total a shopper's cart."""

from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.utils import timezone

from catalog.exceptions import CartItemNotFoundError, InvalidCartQuantityError
from catalog.models import CART_QUANTITY_MAX, CART_QUANTITY_MIN, CartItem, Item
from catalog.services import ItemService

_CENT = Decimal("0.01")

# Shown when an add would push an existing line above CART_QUANTITY_MAX.
_LINE_FULL_ERROR = f"You can have at most {CART_QUANTITY_MAX} of this item in your cart."


@dataclass(frozen=True)
class CartLine:
    """One cart line with its unit price and line total (price x quantity)."""

    item: Item
    quantity: int
    line_total: Decimal


@dataclass(frozen=True)
class Cart:
    """A shopper's whole cart: its lines, the grand total and the total quantity."""

    lines: list[CartLine]
    grand_total: Decimal
    count: int


class CartService:
    """Service class for shopping cart business logic (DT-21).

    Every query filters by ``user_id``, so one user can never read or change another
    user's cart. Money is computed with ``Decimal`` only (never float).
    """

    @staticmethod
    def _validate_quantity(quantity: object) -> int:
        """Return the quantity when it is a whole number in CART_QUANTITY_MIN..CART_QUANTITY_MAX.

        ``bool`` is rejected although it is an ``int`` subclass.

        Raises:
            InvalidCartQuantityError: when the value is not an int in range.
        """
        is_int = isinstance(quantity, int) and not isinstance(quantity, bool)
        if not is_int or not CART_QUANTITY_MIN <= quantity <= CART_QUANTITY_MAX:
            raise InvalidCartQuantityError()
        return quantity

    @staticmethod
    def _increment(user_id: int, item_id: int, quantity: int) -> bool:
        """Atomically add ``quantity`` to an existing line; return True when a row changed.

        The conditional UPDATE (``quantity <= MAX - quantity``) runs in the database, so
        concurrent adds can neither race nor push the line above CART_QUANTITY_MAX.
        """
        updated = CartItem.objects.filter(
            user_id=user_id, item_id=item_id, quantity__lte=CART_QUANTITY_MAX - quantity
        ).update(quantity=F("quantity") + quantity, updated_at=timezone.now())
        return updated == 1

    @staticmethod
    def _has_line(user_id: int, item_id: int) -> bool:
        """Return True when the item is already in the user's cart."""
        return CartItem.objects.filter(user_id=user_id, item_id=item_id).exists()

    @staticmethod
    def add_item(user_id: int, item_id: int, quantity: int = 1) -> CartItem:
        """Add quantity of an item to the user's cart, creating the line or increasing it.

        Adding an item that is already in the cart increases its line; it never creates
        a second line. A result above CART_QUANTITY_MAX changes nothing.

        Raises:
            ItemNotFoundError: when the item does not exist.
            InvalidCartQuantityError: when the quantity is invalid or the line would exceed
                the maximum.
        """
        ItemService.get_by_id(item_id)
        quantity = CartService._validate_quantity(quantity)
        if CartService._increment(user_id, item_id, quantity):
            return CartItem.objects.get(user_id=user_id, item_id=item_id)
        if CartService._has_line(user_id, item_id):
            raise InvalidCartQuantityError(detail=_LINE_FULL_ERROR)
        try:
            # Savepoint: keeps the connection usable for the follow-up queries on
            # PostgreSQL after a failed insert.
            with transaction.atomic():
                return CartItem.objects.create(user_id=user_id, item_id=item_id, quantity=quantity)
        except IntegrityError as exc:
            # A concurrent request created the line first: add to it instead.
            if CartService._increment(user_id, item_id, quantity):
                return CartItem.objects.get(user_id=user_id, item_id=item_id)
            if CartService._has_line(user_id, item_id):
                raise InvalidCartQuantityError(detail=_LINE_FULL_ERROR) from exc
            raise

    @staticmethod
    def update_quantity(user_id: int, item_id: int, quantity: int) -> CartItem:
        """Set the quantity of one of the user's cart lines.

        Raises:
            ItemNotFoundError: when the item does not exist.
            InvalidCartQuantityError: when the quantity is invalid.
            CartItemNotFoundError: when the item is not in the user's cart.
        """
        ItemService.get_by_id(item_id)
        quantity = CartService._validate_quantity(quantity)
        updated = CartItem.objects.filter(user_id=user_id, item_id=item_id).update(
            quantity=quantity, updated_at=timezone.now()
        )
        if updated == 0:
            raise CartItemNotFoundError()
        return CartItem.objects.get(user_id=user_id, item_id=item_id)

    @staticmethod
    def remove_item(user_id: int, item_id: int) -> None:
        """Remove one line from the user's cart.

        Raises:
            ItemNotFoundError: when the item does not exist.
            CartItemNotFoundError: when the item is not in the user's cart.
        """
        ItemService.get_by_id(item_id)
        deleted, _ = CartItem.objects.filter(user_id=user_id, item_id=item_id).delete()
        if deleted == 0:
            raise CartItemNotFoundError()

    @staticmethod
    def clear(user_id: int) -> int:
        """Remove every line from the user's cart and return how many lines were removed."""
        _, deleted_by_model = CartItem.objects.filter(user_id=user_id).delete()
        return deleted_by_model.get(CartItem._meta.label, 0)

    @staticmethod
    def get_cart(user_id: int) -> Cart:
        """Return the user's cart lines with line totals and the grand total.

        Runs one query (``item`` is loaded with ``select_related``); newest-updated line
        first. Totals are ``Decimal`` values with exactly two decimal places; an empty
        cart has a grand total of ``Decimal("0.00")`` and a count of 0.
        """
        # "-id" breaks ties between lines updated within the same timestamp.
        rows = (
            CartItem.objects.filter(user_id=user_id)
            .select_related("item")
            .order_by("-updated_at", "-id")
        )
        lines = [
            CartLine(
                item=row.item,
                quantity=row.quantity,
                line_total=(row.item.price * row.quantity).quantize(_CENT),
            )
            for row in rows
        ]
        grand_total = sum((line.line_total for line in lines), Decimal("0.00")).quantize(_CENT)
        count = sum(line.quantity for line in lines)
        return Cart(lines=lines, grand_total=grand_total, count=count)

    @staticmethod
    def get_count(user_id: int) -> int:
        """Return the total quantity of the user's cart (0 when empty) in one aggregate query."""
        total = CartItem.objects.filter(user_id=user_id).aggregate(total=Sum("quantity"))["total"]
        return total or 0
