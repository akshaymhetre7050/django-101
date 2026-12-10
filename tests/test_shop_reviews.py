"""Tests for the shop review form views: submit, edit and delete (DT-14)."""

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

from catalog.exceptions import ReviewExistsError
from catalog.forms import REVIEW_COMMENT_MAX_LENGTH
from catalog.models import Item, Review
from catalog.review_services import ReviewService

User = get_user_model()

UNKNOWN_ID = 999_999


@pytest.fixture
def web_client() -> Client:
    """Anonymous browser client."""
    return Client()


@pytest.fixture
def shopper():
    """The logged-in shopper."""
    return User.objects.create_user("shopper@example.com", "secret123")


@pytest.fixture
def other_shopper():
    """Another shopper."""
    return User.objects.create_user("other@example.com", "secret123")


@pytest.fixture
def item():
    """The reviewed item."""
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


@pytest.fixture
def own_review(item, shopper):
    """The shopper's existing review."""
    return Review.objects.create(item=item, user=shopper, rating=4, comment="Solid")


@pytest.fixture
def logged_in_client(shopper) -> Client:
    """Client logged in as the shopper."""
    client = Client()
    client.force_login(shopper)
    return client


def _url(name, item_id):
    return reverse(name, kwargs={"pk": item_id})


def _messages(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


def test_detail_anonymous_shows_login_link_and_no_form(web_client, item):
    """Anonymous visitors see a login link back to the item and no review form."""
    response = web_client.get(_url("shop-item-detail", item.pk))

    assert response.status_code == 200
    assert f"next=/shop/items/{item.pk}/".encode() in response.content
    assert b'name="rating"' not in response.content


def test_detail_logged_in_without_review_shows_create_form(logged_in_client, item):
    """A user without a review gets the create form with a CSRF token."""
    response = logged_in_client.get(_url("shop-item-detail", item.pk))
    body = response.content.decode()

    assert _url("shop-review-create", item.pk) in body
    assert "csrfmiddlewaretoken" in body
    assert "Delete review" not in body


def test_detail_with_review_shows_prefilled_edit_form_and_delete(
    logged_in_client, item, own_review
):
    """A user with a review gets the edit form pre-filled plus a delete button."""
    response = logged_in_client.get(_url("shop-item-detail", item.pk))
    body = response.content.decode()

    assert _url("shop-review-edit", item.pk) in body
    assert _url("shop-review-delete", item.pk) in body
    assert response.context["review_form"].initial == {"rating": 4, "comment": "Solid"}
    assert "Solid" in body


@pytest.mark.parametrize("name", ["shop-review-create", "shop-review-edit", "shop-review-delete"])
@pytest.mark.parametrize("method", ["get", "post"])
def test_review_views_anonymous_redirect_to_login(web_client, item, own_review, name, method):
    """Anonymous requests are sent to login and change nothing."""
    url = _url(name, item.pk)

    data = {"rating": 1} if method == "post" else {}

    response = getattr(web_client, method)(url, data)

    assert response.status_code == 302
    assert response["Location"] == f"/shop/login/?next={url}"
    assert Review.objects.get().rating == 4


def test_create_get_renders_form(logged_in_client, item):
    """GET of the create URL renders the review form page."""
    response = logged_in_client.get(_url("shop-review-create", item.pk))

    assert response.status_code == 200
    assert "catalog/review_form.html" in [t.name for t in response.templates]
    assert b"Hammer" in response.content


def test_create_post_valid_saves_review_and_redirects(logged_in_client, shopper, item):
    """A valid POST stores one review (int rating, stripped comment) and flashes success."""
    response = logged_in_client.post(
        _url("shop-review-create", item.pk), {"rating": "5", "comment": "  Great  "}
    )

    review = Review.objects.get()
    assert (review.user, review.item, review.rating, review.comment) == (shopper, item, 5, "Great")
    assert response.status_code == 302
    assert response["Location"] == _url("shop-item-detail", item.pk)
    assert any("saved" in m for m in _messages(response))


def test_create_post_empty_comment_is_allowed(logged_in_client, item):
    """The comment is optional."""
    logged_in_client.post(_url("shop-review-create", item.pk), {"rating": "3"})

    assert Review.objects.get().comment == ""


@pytest.mark.parametrize("rating", ["", "0", "6", "abc"])
def test_create_post_invalid_rating_shows_error_and_writes_nothing(logged_in_client, item, rating):
    """A missing / out-of-range / non-numeric rating re-renders with an inline error."""
    response = logged_in_client.post(_url("shop-review-create", item.pk), {"rating": rating})

    assert response.status_code == 200
    assert response.context["form"].errors["rating"]
    assert not Review.objects.exists()


def test_create_post_comment_too_long_shows_error_and_writes_nothing(logged_in_client, item):
    """A comment over the limit is rejected."""
    response = logged_in_client.post(
        _url("shop-review-create", item.pk),
        {"rating": "4", "comment": "x" * (REVIEW_COMMENT_MAX_LENGTH + 1)},
    )

    assert response.status_code == 200
    assert response.context["form"].errors["comment"]
    assert not Review.objects.exists()


@pytest.mark.parametrize("method", ["get", "post"])
def test_create_when_already_reviewed_redirects_to_edit(logged_in_client, item, own_review, method):
    """A second review is never created; the user lands on the edit form."""
    response = getattr(logged_in_client, method)(
        _url("shop-review-create", item.pk), {"rating": "1", "comment": "again"}
    )

    assert response.status_code == 302
    assert response["Location"] == _url("shop-review-edit", item.pk)
    assert Review.objects.count() == 1
    own_review.refresh_from_db()
    assert (own_review.rating, own_review.comment) == (4, "Solid")
    assert _messages(response)


def test_create_post_race_review_exists_redirects_to_edit(logged_in_client, item):
    """A ReviewExistsError from the service (race) redirects to edit instead of a 500."""
    with patch.object(ReviewService, "create_review", side_effect=ReviewExistsError()):
        response = logged_in_client.post(_url("shop-review-create", item.pk), {"rating": "4"})

    assert response.status_code == 302
    assert response["Location"] == _url("shop-review-edit", item.pk)


@pytest.mark.parametrize("name", ["shop-review-create", "shop-review-edit"])
def test_form_views_unknown_item_return_404(logged_in_client, name):
    """An unknown item id is a 404."""
    assert logged_in_client.get(_url(name, UNKNOWN_ID)).status_code == 404


def test_delete_unknown_item_returns_404(logged_in_client):
    """Deleting a review of an unknown item is a 404."""
    assert logged_in_client.post(_url("shop-review-delete", UNKNOWN_ID)).status_code == 404


def test_edit_get_prefills_form(logged_in_client, item, own_review):
    """The edit form starts with the stored rating and comment."""
    response = logged_in_client.get(_url("shop-review-edit", item.pk))

    assert response.status_code == 200
    assert response.context["form"].initial == {"rating": 4, "comment": "Solid"}


def test_edit_post_valid_updates_review(logged_in_client, item, own_review):
    """A valid edit updates the row and flashes success."""
    response = logged_in_client.post(
        _url("shop-review-edit", item.pk), {"rating": "2", "comment": "Meh"}
    )

    own_review.refresh_from_db()
    assert (own_review.rating, own_review.comment) == (2, "Meh")
    assert response.status_code == 302
    assert response["Location"] == _url("shop-item-detail", item.pk)
    assert any("updated" in m for m in _messages(response))


def test_edit_post_invalid_shows_error_and_row_unchanged(logged_in_client, item, own_review):
    """An invalid edit re-renders with an error and keeps the row."""
    response = logged_in_client.post(_url("shop-review-edit", item.pk), {"rating": "9"})

    assert response.status_code == 200
    assert response.context["form"].errors["rating"]
    own_review.refresh_from_db()
    assert own_review.rating == 4


def test_edit_without_review_redirects_to_create(logged_in_client, item):
    """Editing before reviewing sends the user to the create form."""
    response = logged_in_client.get(_url("shop-review-edit", item.pk))

    assert response.status_code == 302
    assert response["Location"] == _url("shop-review-create", item.pk)
    assert _messages(response)


def test_other_shopper_cannot_edit_or_delete_review(other_shopper, item, own_review):
    """Reviews are resolved from the logged-in user, so another user never touches them."""
    client = Client()
    client.force_login(other_shopper)

    edit = client.post(_url("shop-review-edit", item.pk), {"rating": "1"})
    delete = client.post(_url("shop-review-delete", item.pk))

    assert edit["Location"] == _url("shop-review-create", item.pk)
    assert delete.status_code == 404
    own_review.refresh_from_db()
    assert own_review.rating == 4


def test_delete_post_removes_review(logged_in_client, item, own_review):
    """POST deletes the review and flashes success."""
    response = logged_in_client.post(_url("shop-review-delete", item.pk))

    assert response.status_code == 302
    assert response["Location"] == _url("shop-item-detail", item.pk)
    assert not Review.objects.exists()
    assert any("deleted" in m for m in _messages(response))


def test_delete_get_is_not_allowed(logged_in_client, item, own_review):
    """Delete is POST-only; GET returns 405 and keeps the row."""
    response = logged_in_client.get(_url("shop-review-delete", item.pk))

    assert response.status_code == 405
    assert Review.objects.exists()


def test_delete_get_without_review_is_not_allowed(logged_in_client, item):
    """The method check runs first: GET on delete is 405 even when there is no review."""
    assert logged_in_client.get(_url("shop-review-delete", item.pk)).status_code == 405


def test_delete_without_review_returns_404(logged_in_client, item):
    """Nothing to delete is a 404."""
    assert logged_in_client.post(_url("shop-review-delete", item.pk)).status_code == 404


def test_post_without_csrf_token_is_rejected(shopper, item, own_review):
    """State-changing requests need a CSRF token."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(shopper)

    delete = client.post(_url("shop-review-delete", item.pk))
    edit = client.post(_url("shop-review-edit", item.pk), {"rating": "1"})

    assert delete.status_code == 403
    assert edit.status_code == 403
    own_review.refresh_from_db()
    assert own_review.rating == 4
