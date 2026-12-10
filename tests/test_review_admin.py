"""Django Admin tests for Review (DT-4).

Proves staff can manage reviews in /admin: the Review changelist shows item, user,
rating and created date, filters by rating and item (DT-2), searches by item name and
user email, and reviews are edited inline on the item page with the DT-2 integrity
rules (one review per user per item, rating 1-5) reported as form errors.
"""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from catalog.models import RATING_MAX, RATING_MIN, Item, Review

User = get_user_model()

REVIEW_CHANGELIST_URL = "/admin/catalog/review/"


@pytest.fixture
def staff_client() -> Client:
    """A browser session logged in as a superuser (admin site access)."""
    admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    web_client = Client()
    web_client.force_login(admin_user)
    return web_client


@pytest.fixture
def hammer() -> Item:
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


@pytest.fixture
def wrench() -> Item:
    return Item.objects.create(name="Wrench", price=Decimal("14.50"))


@pytest.fixture
def alice() -> User:
    return User.objects.create_user("alice@example.com", "secret123")


@pytest.fixture
def bob() -> User:
    return User.objects.create_user("bob@example.com", "secret123")


@pytest.fixture
def reviews(hammer, wrench, alice, bob) -> dict[str, Review]:
    """Two reviews on different items, by different users, with different ratings."""
    return {
        "alice_hammer": Review.objects.create(item=hammer, user=alice, rating=RATING_MAX),
        "bob_wrench": Review.objects.create(item=wrench, user=bob, rating=RATING_MIN),
    }


def _changelist_reviews(response) -> set[Review]:
    """Rows shown on an admin changelist page."""
    assert response.status_code == 200
    return set(response.context["cl"].result_list)


def _item_change_url(item: Item) -> str:
    return f"/admin/catalog/item/{item.pk}/change/"


def _item_form_with_new_review(item: Item, user: User, rating: int) -> dict[str, str]:
    """POST data for the item change form adding one review through the inline."""
    return {
        "name": item.name,
        "description": "",
        "price": str(item.price),
        "category": "",
        "reviews-TOTAL_FORMS": "1",
        "reviews-INITIAL_FORMS": "0",
        "reviews-MIN_NUM_FORMS": "0",
        "reviews-MAX_NUM_FORMS": "1000",
        "reviews-0-id": "",
        "reviews-0-item": str(item.pk),
        "reviews-0-user": str(user.pk),
        "reviews-0-rating": str(rating),
        "reviews-0-comment": "Solid grip",
    }


def test_review_admin_changelist_shows_item_user_rating_and_date(staff_client, reviews):
    """The Review list page renders one row per review with the DT-4 columns."""
    response = staff_client.get(REVIEW_CHANGELIST_URL)

    assert _changelist_reviews(response) == set(reviews.values())
    content = response.content.decode()
    for text in ("Hammer", "alice@example.com", "Rating", "Created at"):
        assert text in content, f"{text!r} missing from the Review changelist"


def test_review_admin_filter_by_rating_returns_matching_reviews(staff_client, reviews):
    """Filtering by rating shows only reviews with that rating."""
    response = staff_client.get(REVIEW_CHANGELIST_URL, {"rating__exact": RATING_MAX})

    assert _changelist_reviews(response) == {reviews["alice_hammer"]}


def test_review_admin_filter_by_item_returns_that_items_reviews(staff_client, reviews, wrench):
    """Filtering by item shows only that item's reviews (DT-2 "filters by rating and item")."""
    response = staff_client.get(REVIEW_CHANGELIST_URL, {"item__id__exact": wrench.pk})

    assert _changelist_reviews(response) == {reviews["bob_wrench"]}


@pytest.mark.parametrize(
    ("query", "expected_key"),
    [("Wrench", "bob_wrench"), ("alice@example", "alice_hammer")],
    ids=["item-name", "user-email"],
)
def test_review_admin_search_matches_item_name_or_user_email(
    staff_client, reviews, query, expected_key
):
    """Search finds reviews by the item's name or the reviewer's email."""
    response = staff_client.get(REVIEW_CHANGELIST_URL, {"q": query})

    assert _changelist_reviews(response) == {reviews[expected_key]}


def test_review_admin_changelist_requires_staff_login(alice):
    """A non-staff user is redirected to the admin login instead of seeing reviews."""
    web_client = Client()
    web_client.force_login(alice)

    response = web_client.get(REVIEW_CHANGELIST_URL)

    assert response.status_code == 302
    assert response["Location"].startswith("/admin/login/")


def test_item_admin_change_page_shows_review_inline(staff_client, reviews, hammer):
    """The item page lists the item's reviews in the Review inline."""
    reviews["alice_hammer"].comment = "Solid grip"
    reviews["alice_hammer"].save()

    response = staff_client.get(_item_change_url(hammer))

    assert response.status_code == 200
    content = response.content.decode()
    assert 'name="reviews-TOTAL_FORMS"' in content
    assert "Solid grip" in content


def test_item_admin_inline_add_review_is_saved(staff_client, hammer, alice):
    """Adding a valid review through the item inline stores it for that item."""
    data = _item_form_with_new_review(hammer, alice, rating=4)

    response = staff_client.post(_item_change_url(hammer), data)

    assert response.status_code == 302
    review = Review.objects.get(item=hammer, user=alice)
    assert (review.rating, review.comment) == (4, "Solid grip")


def test_item_admin_inline_duplicate_review_shows_error(staff_client, reviews, hammer, alice):
    """A second review by the same user on the same item is a form error, not a crash."""
    data = _item_form_with_new_review(hammer, alice, rating=3)

    response = staff_client.post(_item_change_url(hammer), data)

    assert response.status_code == 200
    form_errors = response.context["inline_admin_formsets"][0].formset.errors[0]
    assert "already exists" in str(form_errors.get("__all__")), form_errors
    assert Review.objects.filter(item=hammer, user=alice).count() == 1


def test_review_admin_add_duplicate_review_shows_error(staff_client, reviews, hammer, alice):
    """The standalone Review add form also rejects a second review by the same user."""
    data = {"item": hammer.pk, "user": alice.pk, "rating": 3, "comment": ""}

    response = staff_client.post(f"{REVIEW_CHANGELIST_URL}add/", data)

    assert response.status_code == 200
    assert "already exists" in str(response.context["adminform"].form.non_field_errors())
    assert Review.objects.filter(item=hammer, user=alice).count() == 1


@pytest.mark.parametrize("rating", [RATING_MIN - 1, RATING_MAX + 1])
def test_item_admin_inline_out_of_range_rating_shows_error(staff_client, hammer, alice, rating):
    """A rating outside 1-5 is rejected with a rating field error and nothing is saved."""
    data = _item_form_with_new_review(hammer, alice, rating=rating)

    response = staff_client.post(_item_change_url(hammer), data)

    assert response.status_code == 200
    formset = response.context["inline_admin_formsets"][0].formset
    assert "rating" in formset.errors[0]
    assert not Review.objects.exists()
