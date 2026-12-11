"""Shop comparison views (DT-22): compare page, add, remove and clear."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import TemplateView, View

from catalog.compare_services import CompareService
from catalog.exceptions import (
    COMPARE_LIMIT_ERROR,
    CompareItemExistsError,
    CompareItemNotFoundError,
    CompareLimitError,
)
from catalog.models import COMPARE_MAX_ITEMS
from catalog.web_views_wishlist import WishlistActionMixin


class CompareView(LoginRequiredMixin, TemplateView):
    """The logged-in shopper's comparison page (DT-22)."""

    login_url = reverse_lazy("shop-login")
    template_name = "catalog/compare.html"

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add the comparison, its count and the maximum number of items.

        ``compare_count`` overrides the lazy context-processor value, so the page runs
        no extra count query for the navbar.
        """
        context = super().get_context_data(**kwargs)
        comparison = CompareService.get_comparison(self.request.user.pk)
        context["comparison"] = comparison
        context["compare_count"] = comparison.count
        context["compare_max"] = COMPARE_MAX_ITEMS
        return context


class CompareAddView(LoginRequiredMixin, WishlistActionMixin, View):
    """POST-only: add an item to the logged-in shopper's comparison (DT-22)."""

    login_url = reverse_lazy("shop-login")
    http_method_names = ["post"]

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Add the item, then redirect back with a message.

        A duplicate is an info message and a full comparison an error message, not an
        error page.

        Raises:
            Http404: when the item does not exist.
        """
        item = self._get_item(kwargs["pk"])
        try:
            CompareService.add_item(request.user.pk, item.pk)
        except CompareItemExistsError:
            messages.info(request, f"Already in comparison: “{item.name}”.")
        except CompareLimitError:
            messages.error(request, COMPARE_LIMIT_ERROR)
        else:
            messages.success(request, f"“{item.name}” was added to your comparison.")
        return self._redirect_back(request, item)


class CompareRemoveView(LoginRequiredMixin, WishlistActionMixin, View):
    """POST-only: remove an item from the comparison (DT-22)."""

    login_url = reverse_lazy("shop-login")
    http_method_names = ["post"]

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Remove the item, then redirect back with a message.

        Raises:
            Http404: when the item does not exist or is not in this user's comparison.
        """
        item = self._get_item(kwargs["pk"])
        try:
            CompareService.remove_item(request.user.pk, item.pk)
        except CompareItemNotFoundError as exc:
            raise Http404("Item is not in your comparison") from exc
        messages.success(request, f"“{item.name}” was removed from your comparison.")
        return self._redirect_back(request, item)


class CompareClearView(LoginRequiredMixin, View):
    """POST-only: remove every item from the comparison (DT-22)."""

    login_url = reverse_lazy("shop-login")
    http_method_names = ["post"]

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Clear the comparison and redirect to the compare page (info when already empty)."""
        removed = CompareService.clear(request.user.pk)
        if removed:
            messages.success(request, "Your comparison was cleared.")
        else:
            messages.info(request, "Your comparison is already empty.")
        return redirect("shop-compare")
