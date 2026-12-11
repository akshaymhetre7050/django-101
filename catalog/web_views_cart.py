"""Shop cart views (DT-21): cart page, add, update quantity, remove and clear."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import TemplateView, View

from catalog.cart_services import CartService
from catalog.exceptions import (
    CART_QUANTITY_ERROR,
    CartItemNotFoundError,
    InvalidCartQuantityError,
    ItemNotFoundError,
)
from catalog.forms import CartQuantityForm
from catalog.models import CART_QUANTITY_MAX, CART_QUANTITY_MIN, Item
from catalog.services import ItemService


class CartActionMixin:
    """Shared helpers for the cart change views (DT-21)."""

    def _get_item(self, pk: int) -> Item:
        """Return the catalog item with this id.

        Raises:
            Http404: when the item does not exist.
        """
        try:
            return ItemService.get_by_id(pk)
        except ItemNotFoundError as exc:
            raise Http404("Item not found") from exc

    def _quantity_or_none(self, request: HttpRequest) -> int | None:
        """Return the posted quantity, or None when it is not a valid cart quantity."""
        form = CartQuantityForm(request.POST)
        if form.is_valid():
            return form.cleaned_data["quantity"]
        return None


class CartView(LoginRequiredMixin, TemplateView):
    """The logged-in shopper's cart page (DT-21)."""

    template_name = "catalog/cart.html"
    login_url = reverse_lazy("shop-login")

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add the cart lines, grand total and cart count to the template context.

        ``cart_count`` overrides the lazy context-processor value, so the nav bar
        reuses the loaded cart and the page runs no extra count query.
        """
        context = super().get_context_data(**kwargs)
        cart = CartService.get_cart(self.request.user.pk)
        context["cart"] = cart
        context["cart_count"] = cart.count
        context["quantity_min"] = CART_QUANTITY_MIN
        context["quantity_max"] = CART_QUANTITY_MAX
        return context


class CartAddView(LoginRequiredMixin, CartActionMixin, View):
    """POST: add an item to the cart, or increase its quantity (DT-21)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Add the posted quantity of the item and redirect back to the item page.

        An invalid quantity, or one that would push the line above the maximum, is an
        error message and leaves the cart unchanged.

        Raises:
            Http404: when the item does not exist.
        """
        item = self._get_item(kwargs["pk"])
        quantity = self._quantity_or_none(request)
        if quantity is None:
            messages.error(request, CART_QUANTITY_ERROR)
            return redirect("shop-item-detail", pk=item.pk)
        try:
            CartService.add_item(request.user.pk, item.pk, quantity)
        except InvalidCartQuantityError as exc:
            messages.error(request, str(exc.detail))
        else:
            messages.success(request, f"Added {quantity} × “{item.name}” to your cart.")
        return redirect("shop-item-detail", pk=item.pk)


class CartUpdateView(LoginRequiredMixin, CartActionMixin, View):
    """POST: set the quantity of one cart line (DT-21)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Set the posted quantity of the line and redirect to the cart page.

        An invalid quantity is an error message and leaves the cart unchanged.

        Raises:
            Http404: when the item does not exist or is not in this user's cart.
        """
        item = self._get_item(kwargs["pk"])
        quantity = self._quantity_or_none(request)
        if quantity is None:
            messages.error(request, CART_QUANTITY_ERROR)
            return redirect("shop-cart")
        try:
            CartService.update_quantity(request.user.pk, item.pk, quantity)
        except CartItemNotFoundError as exc:
            raise Http404("Item is not in your cart") from exc
        messages.success(request, f"Updated “{item.name}” to quantity {quantity}.")
        return redirect("shop-cart")


class CartRemoveView(LoginRequiredMixin, CartActionMixin, View):
    """POST: remove one line from the cart (DT-21)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Remove the line and redirect to the cart page.

        Raises:
            Http404: when the item does not exist or is not in this user's cart.
        """
        item = self._get_item(kwargs["pk"])
        try:
            CartService.remove_item(request.user.pk, item.pk)
        except CartItemNotFoundError as exc:
            raise Http404("Item is not in your cart") from exc
        messages.success(request, f"“{item.name}” was removed from your cart.")
        return redirect("shop-cart")


class CartClearView(LoginRequiredMixin, View):
    """POST: remove every line from the cart (DT-21)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Clear the cart and redirect to the cart page (info message when already empty)."""
        removed = CartService.clear(request.user.pk)
        if removed:
            messages.success(request, "Your cart was cleared.")
        else:
            messages.info(request, "Your cart is already empty.")
        return redirect("shop-cart")
