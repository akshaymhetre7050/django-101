"""Shop review views (DT-14): write, edit and delete the logged-in user's review."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import FormView, View

from catalog.exceptions import ItemNotFoundError, ReviewExistsError, ReviewNotFoundError
from catalog.forms import ReviewForm
from catalog.review_services import ReviewService
from catalog.services import ItemService

# Notice shown when a user who already reviewed the item is sent to the edit form.
_ALREADY_REVIEWED_MESSAGE = "You have already reviewed this item. You can edit it below."


class ItemReviewMixin:
    """Load the URL's item and the logged-in user's review of it for the review views.

    Must come after ``LoginRequiredMixin`` in the bases so anonymous users are sent to
    the login page before anything is loaded.
    """

    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Set ``self.item`` / ``self.user_review``, then apply the view's state redirect.

        Disallowed HTTP methods get 405 before anything is loaded. Raises Http404 when
        the item in the URL does not exist.
        """
        method = request.method.lower()
        if method not in self.http_method_names or not hasattr(self, method):
            return self.http_method_not_allowed(request, *args, **kwargs)
        try:
            self.item = ItemService.get_by_id(kwargs["pk"])
        except ItemNotFoundError as exc:
            raise Http404("Item not found") from exc
        self.user_review = ReviewService.get_user_review(self.item.pk, request.user.pk)
        state_redirect = self.get_review_state_redirect()
        if state_redirect is not None:
            return state_redirect
        return super().dispatch(request, *args, **kwargs)

    def get_review_state_redirect(self) -> HttpResponse | None:
        """Return a response when the user's review state does not fit this view, else None.

        Overrides may raise Http404 instead.
        """
        return None

    def get_success_url(self) -> str:
        """Return the item detail URL, where every review action lands."""
        return reverse("shop-item-detail", kwargs={"pk": self.item.pk})

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add the item to the template context."""
        context = super().get_context_data(**kwargs)
        context["item"] = self.item
        return context

    def _redirect_to_edit(self) -> HttpResponse:
        """Send a user who already reviewed the item to the edit form, with a notice."""
        messages.info(self.request, _ALREADY_REVIEWED_MESSAGE)
        return redirect("shop-review-edit", pk=self.item.pk)


class ReviewCreateView(LoginRequiredMixin, ItemReviewMixin, FormView):
    """Write a review of an item (one per user) via ReviewService."""

    form_class = ReviewForm
    template_name = "catalog/review_form.html"
    login_url = reverse_lazy("shop-login")

    def get_review_state_redirect(self) -> HttpResponse | None:
        """Redirect to the edit form when the user has already reviewed the item."""
        return self._redirect_to_edit() if self.user_review else None

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add the page title and submit label for the review form."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = f"Review “{self.item.name}”"
        context["submit_label"] = "Submit review"
        return context

    def form_valid(self, form: ReviewForm) -> HttpResponse:
        """Create the review; a concurrent duplicate is sent to the edit form."""
        try:
            ReviewService.create_review(
                item_id=self.item.pk,
                user_id=self.request.user.pk,
                rating=form.cleaned_data["rating"],
                comment=form.cleaned_data["comment"],
            )
        except ReviewExistsError:
            return self._redirect_to_edit()
        messages.success(self.request, f"Thanks! Your review of “{self.item.name}” was saved.")
        return redirect(self.get_success_url())


class ReviewUpdateView(LoginRequiredMixin, ItemReviewMixin, FormView):
    """Edit the logged-in user's review of an item via ReviewService."""

    form_class = ReviewForm
    template_name = "catalog/review_form.html"
    login_url = reverse_lazy("shop-login")

    def get_review_state_redirect(self) -> HttpResponse | None:
        """Redirect to the create form when the user has not reviewed the item yet."""
        if self.user_review is not None:
            return None
        messages.info(self.request, "You have not reviewed this item yet.")
        return redirect("shop-review-create", pk=self.item.pk)

    def get_initial(self) -> dict[str, object]:
        """Prefill the form with the user's current review."""
        return ReviewForm.initial_from(self.user_review)

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add the page title and submit label for the review form."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = f"Edit your review of “{self.item.name}”"
        context["submit_label"] = "Update review"
        return context

    def form_valid(self, form: ReviewForm) -> HttpResponse:
        """Save the new rating / comment. Raises Http404 if the review was deleted meanwhile."""
        changes = {
            "rating": form.cleaned_data["rating"],
            "comment": form.cleaned_data["comment"],
        }
        try:
            ReviewService.update_review(
                self.item.pk, self.user_review.pk, self.request.user.pk, changes
            )
        except ReviewNotFoundError as exc:
            raise Http404("Review not found") from exc
        messages.success(self.request, f"Your review of “{self.item.name}” was updated.")
        return redirect(self.get_success_url())


class ReviewDeleteView(LoginRequiredMixin, ItemReviewMixin, View):
    """Delete the logged-in user's review of an item (POST only)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def get_review_state_redirect(self) -> HttpResponse | None:
        """Raise Http404 when the user has no review of the item to delete."""
        if self.user_review is None:
            raise Http404("Review not found")
        return None

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Delete the review. Raises Http404 if it was deleted meanwhile."""
        try:
            ReviewService.delete_review(self.item.pk, self.user_review.pk, request.user.pk)
        except ReviewNotFoundError as exc:
            raise Http404("Review not found") from exc
        messages.success(request, f"Your review of “{self.item.name}” was deleted.")
        return redirect(self.get_success_url())
