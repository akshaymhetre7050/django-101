"""Shop wishlist views (DT-19): list, add and remove the logged-in user's saved items."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import TemplateView, View

from catalog.exceptions import (
    ItemNotFoundError,
    WishlistItemExistsError,
    WishlistItemNotFoundError,
)
from catalog.models import Item
from catalog.services import ItemService
from catalog.wishlist_services import WishlistService


class WishlistActionMixin:
    """Shared helpers for the POST-only add / remove wishlist views (DT-19)."""

    def _get_item(self, pk: int) -> Item:
        """Return the item in the URL.

        Raises Http404 when the item does not exist.
        """
        try:
            return ItemService.get_by_id(pk)
        except ItemNotFoundError as exc:
            raise Http404("Item not found") from exc

    def _redirect_back(self, request: HttpRequest, item: Item) -> HttpResponse:
        """Redirect to a safe ``next`` URL (POST first, then GET), else to the item page.

        Only local URLs on the request's own host are accepted (open-redirect guard).
        """
        next_url = request.POST.get("next") or request.GET.get("next")
        is_safe = url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        )
        if next_url and is_safe:
            return redirect(next_url)
        return redirect("shop-item-detail", pk=item.pk)


class WishlistView(LoginRequiredMixin, TemplateView):
    """The logged-in user's wishlist page, newest saved item first (DT-19)."""

    template_name = "catalog/wishlist.html"
    login_url = reverse_lazy("shop-login")

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add ``wishlist_items`` and ``wishlist_count`` for the current user.

        ``wishlist_count`` lets the nav bar reuse the count without an extra query.
        """
        context = super().get_context_data(**kwargs)
        wishlist_items = WishlistService.list_items(self.request.user.pk)
        context["wishlist_items"] = wishlist_items
        context["wishlist_count"] = len(wishlist_items)
        return context


class WishlistAddView(LoginRequiredMixin, WishlistActionMixin, View):
    """POST-only: save an item to the logged-in user's wishlist (DT-19)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Save the item, show a success or info message, then redirect back.

        A duplicate is an info message, not an error page. Raises Http404 for an
        unknown item.
        """
        item = self._get_item(kwargs["pk"])
        try:
            WishlistService.add_item(request.user.pk, item.pk)
        except WishlistItemExistsError:
            messages.info(request, f"“{item.name}” is already in your wishlist.")
        else:
            messages.success(request, f"“{item.name}” was added to your wishlist.")
        return self._redirect_back(request, item)


class WishlistRemoveView(LoginRequiredMixin, WishlistActionMixin, View):
    """POST-only: remove an item from the logged-in user's wishlist (DT-19)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Remove the item and show a success message, then redirect back.

        Raises Http404 when the item is not in this user's wishlist or does not exist.
        """
        item = self._get_item(kwargs["pk"])
        try:
            WishlistService.remove_item(request.user.pk, item.pk)
        except WishlistItemNotFoundError as exc:
            raise Http404("Item is not in your wishlist") from exc
        messages.success(request, f"“{item.name}” was removed from your wishlist.")
        return self._redirect_back(request, item)
