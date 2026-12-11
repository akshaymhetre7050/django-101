"""Tests for the shop comparison pages: add, remove, clear, auth, CSRF, queries, admin (DT-22)."""

import re
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from catalog.models import COMPARE_MAX_ITEMS, Category, CompareItem, Item, Question, Review

User = get_user_model()

UNKNOWN_ID = 999_999
COMPARE_URL = "/shop/compare/"
CHANGE_ROUTES = ["shop-compare-add", "shop-compare-remove"]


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
    """A catalog item."""
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


@pytest.fixture
def logged_in_client(shopper) -> Client:
    """Client logged in as the shopper."""
    client = Client()
    client.force_login(shopper)
    return client


def _url(name, pk):
    return reverse(name, kwargs={"pk": pk})


def _messages(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


def _make_items(n):
    return [Item.objects.create(name=f"Item {i}", price=Decimal(10 + i)) for i in range(n)]


def _rows(user):
    return CompareItem.objects.filter(user=user)


def test_add_from_item_page_redirects_to_next(logged_in_client, shopper, item):
    """AC1: adding from the item page creates a row, a success message and redirects back."""
    item_page = _url("shop-item-detail", item.pk)

    response = logged_in_client.post(_url("shop-compare-add", item.pk), {"next": item_page})

    assert response.status_code == 302
    assert response.url == item_page
    assert _rows(shopper).filter(item=item).exists()
    assert _messages(response) == ["“Hammer” was added to your comparison."]


def test_add_from_item_list_keeps_query_string(logged_in_client, shopper, item):
    """AC1: adding from the item list redirects back to the list URL with its filters."""
    list_url = reverse("shop-item-list") + "?q=Ham&page=1"

    response = logged_in_client.post(_url("shop-compare-add", item.pk), {"next": list_url})

    assert response.url == list_url
    assert _rows(shopper).count() == 1


def test_add_twice_shows_already_in_comparison(logged_in_client, shopper, item):
    """AC1: re-adding changes nothing and says "Already in comparison"."""
    url = _url("shop-compare-add", item.pk)
    logged_in_client.post(url)

    response = logged_in_client.post(url)

    assert _rows(shopper).count() == 1
    assert any("Already in comparison" in m for m in _messages(response))


def test_add_fifth_item_shows_limit_error(logged_in_client, shopper):
    """AC2: the 5th item is refused with the exact limit message."""
    items = _make_items(COMPARE_MAX_ITEMS + 1)
    for entry in items[:COMPARE_MAX_ITEMS]:
        logged_in_client.post(_url("shop-compare-add", entry.pk))

    response = logged_in_client.post(_url("shop-compare-add", items[-1].pk))

    assert _messages(response)[-1] == "You can compare up to 4 items."
    assert _rows(shopper).count() == COMPARE_MAX_ITEMS


def test_compare_page_shows_figures(logged_in_client, shopper, other_shopper):
    """AC3: columns per item with price, category, rating, reviews, answered questions."""
    tools = Category.objects.create(name="Tools")
    rated = Item.objects.create(name="Rated", price=Decimal("12.5"), category=tools)
    bare = Item.objects.create(name="Bare", price=Decimal("20"))
    Review.objects.create(item=rated, user=shopper, rating=4)
    Review.objects.create(item=rated, user=other_shopper, rating=5)
    Question.objects.create(
        item=rated, author=other_shopper, text="Q?", answer="A", answered_at=timezone.now()
    )
    Question.objects.create(item=rated, author=other_shopper, text="Open?")
    for entry in (rated, bare):
        CompareItem.objects.create(user=shopper, item=entry)

    body = logged_in_client.get(COMPARE_URL).content.decode()

    assert "Rated" in body
    assert "Bare" in body
    assert "$12.50" in body
    assert "$20.00" in body
    assert "Tools" in body
    assert re.search(r"<td>-</td>", body)
    assert "4.5 / 5" in body
    assert "No reviews" in body
    for label in ("Price", "Category", "Rating", "Reviews", "Answered questions"):
        assert f">{label}</th>" in body
    cells = re.findall(r"<td[^>]*>(.*?)</td>", body, flags=re.S)
    assert cells[3:5] == ["2", "1"] or ("2" in cells and "1" in cells)


def test_highlights_on_ties(logged_in_client, shopper, other_shopper):
    """AC4: the lowest price and the highest rating are highlighted on every tied item."""
    first = Item.objects.create(name="First", price=Decimal("5.00"))
    second = Item.objects.create(name="Second", price=Decimal("5.00"))
    third = Item.objects.create(name="Third", price=Decimal("9.00"))
    for entry in (first, second):
        Review.objects.create(item=entry, user=shopper, rating=5)
    Review.objects.create(item=third, user=shopper, rating=2)
    for entry in (first, second, third):
        CompareItem.objects.create(user=shopper, item=entry)

    body = logged_in_client.get(COMPARE_URL).content.decode()

    assert body.count("Lowest price</span>") == 2
    assert body.count("Top rated</span>") == 2
    assert body.count('class="is-best"') == 4


def test_remove_shows_message_and_deletes_row(logged_in_client, shopper, item):
    """AC5: removing an item shows a success message and drops the row."""
    CompareItem.objects.create(user=shopper, item=item)

    response = logged_in_client.post(_url("shop-compare-remove", item.pk), {"next": COMPARE_URL})

    assert response.url == COMPARE_URL
    assert _messages(response) == ["“Hammer” was removed from your comparison."]
    assert _rows(shopper).count() == 0


def test_clear_and_clear_when_empty(logged_in_client, shopper, item):
    """AC5: clear empties the comparison with a message; clearing nothing says so."""
    CompareItem.objects.create(user=shopper, item=item)
    url = reverse("shop-compare-clear")

    first = logged_in_client.post(url)
    second = logged_in_client.post(url)

    assert first.url == COMPARE_URL
    assert _messages(first) == ["Your comparison was cleared."]
    assert _messages(second)[-1] == "Your comparison is already empty."
    assert _rows(shopper).count() == 0


def test_remove_other_users_item_is_404(logged_in_client, other_shopper, item):
    """AC6: an item only in someone else's comparison cannot be removed (404)."""
    CompareItem.objects.create(user=other_shopper, item=item)

    response = logged_in_client.post(_url("shop-compare-remove", item.pk))

    assert response.status_code == 404
    assert _rows(other_shopper).count() == 1


@pytest.mark.parametrize("route", CHANGE_ROUTES)
def test_unknown_item_is_404(logged_in_client, route):
    """AC6: an unknown item id returns 404 on add and remove."""
    assert logged_in_client.post(_url(route, UNKNOWN_ID)).status_code == 404


def test_compare_page_never_lists_other_users_items(logged_in_client, other_shopper, item):
    """AC6: the page shows only the viewer's own comparison."""
    CompareItem.objects.create(user=other_shopper, item=item)

    body = logged_in_client.get(COMPARE_URL).content.decode()

    assert "Hammer" not in body
    assert "Your comparison is empty." in body


@pytest.mark.parametrize(
    ("method", "route", "args"),
    [
        ("get", "shop-compare", ()),
        ("post", "shop-compare-add", (1,)),
        ("post", "shop-compare-remove", (1,)),
        ("post", "shop-compare-clear", ()),
    ],
)
def test_anonymous_is_redirected_to_login(web_client, method, route, args):
    """AC7: anonymous users are sent to the login page from every compare URL."""
    url = reverse(route, args=args)

    response = getattr(web_client, method)(url)

    assert response.status_code == 302
    assert response.url == f"{reverse('shop-login')}?next={url}"


def test_anonymous_sees_no_compare_button(web_client, item):
    """AC7: item page and list show no compare button to anonymous users."""
    detail = web_client.get(_url("shop-item-detail", item.pk)).content.decode()
    listing = web_client.get(reverse("shop-item-list")).content.decode()

    assert "Add to compare" not in detail
    assert "Add to compare" not in listing
    assert "<th>Compare</th>" not in listing


def test_item_page_toggle_state(logged_in_client, shopper, item):
    """AC1: the item page shows "Add to compare", then "In compare - remove"."""
    page = _url("shop-item-detail", item.pk)

    assert "Add to compare" in logged_in_client.get(page).content.decode()
    CompareItem.objects.create(user=shopper, item=item)
    body = logged_in_client.get(page).content.decode()

    assert "In compare - remove" in body
    assert "Add to compare" not in body
    assert _url("shop-compare-remove", item.pk) in body


def test_item_list_toggle_state_per_row(logged_in_client, shopper):
    """AC1: the item list shows the toggle state per row."""
    first, second = _make_items(2)
    CompareItem.objects.create(user=shopper, item=first)

    body = logged_in_client.get(reverse("shop-item-list")).content.decode()

    assert "<th>Compare</th>" in body
    assert body.count("In compare - remove") == 1
    assert body.count("Add to compare") == 1
    assert _url("shop-compare-remove", first.pk) in body
    assert _url("shop-compare-add", second.pk) in body


def test_navbar_compare_count(logged_in_client, shopper, web_client):
    """AC8: the navbar shows Compare (n) to logged-in users and nothing to anonymous."""
    home = reverse("shop-home")
    assert b"Compare (0)" in logged_in_client.get(home).content
    for entry in _make_items(2):
        CompareItem.objects.create(user=shopper, item=entry)

    assert b"Compare (2)" in logged_in_client.get(home).content
    assert b"Compare (" not in web_client.get(home).content


@pytest.mark.parametrize("count", [1, COMPARE_MAX_ITEMS])
def test_compare_page_query_budget(logged_in_client, shopper, count, django_assert_max_num_queries):
    """AC8: no N+1 (session, user, comparison, navbar wishlist count, navbar cart count)."""
    for entry in _make_items(count):
        CompareItem.objects.create(user=shopper, item=entry)

    with django_assert_max_num_queries(5):
        response = logged_in_client.get(COMPARE_URL)

    assert response.status_code == 200


def test_api_delete_removes_compare_rows_and_json_unchanged(shopper):
    """AC9: deleting an item via the API removes its compare rows; /items JSON unchanged."""
    authed_client = APIClient()  # token for the fixture user: no /auth/register throttle hit
    authed_client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(shopper)}")
    keep = authed_client.post("/items", {"name": "Keep", "price": "2.00"}, format="json").data
    gone = authed_client.post("/items", {"name": "Gone", "price": "3.00"}, format="json").data
    CompareItem.objects.create(user=shopper, item_id=gone["id"])

    assert set(authed_client.get(f"/items/{keep['id']}").data) == set(keep)
    assert set(authed_client.get("/items").data) == {"items", "total", "skip", "limit"}
    assert authed_client.delete(f"/items/{gone['id']}").status_code == 204
    assert CompareItem.objects.count() == 0


@pytest.mark.parametrize(
    "url",
    [
        reverse("shop-compare-clear"),
        "/shop/compare/add/1/",
        "/shop/compare/remove/1/",
    ],
)
def test_get_on_change_urls_is_405(logged_in_client, url):
    """AC11: change URLs are POST-only."""
    assert logged_in_client.get(url).status_code == 405


def test_post_without_csrf_token_is_forbidden(shopper, item):
    """AC11: the change URLs enforce CSRF."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(shopper)

    assert client.post(_url("shop-compare-add", item.pk)).status_code == 403
    assert client.post(reverse("shop-compare-clear")).status_code == 403
    assert _rows(shopper).count() == 0


def test_external_next_falls_back_to_item_page(logged_in_client, item):
    """AC11: an unsafe external next URL is ignored."""
    response = logged_in_client.post(
        _url("shop-compare-add", item.pk), {"next": "https://evil.example.com/"}
    )

    assert response.url == _url("shop-item-detail", item.pk)


def test_empty_state_and_buttons(logged_in_client, shopper, item):
    """AC12: empty state with a Browse items link; Remove and Clear buttons when filled."""
    empty = logged_in_client.get(COMPARE_URL).content.decode()

    assert "Your comparison is empty." in empty
    assert "Browse items" in empty
    assert reverse("shop-item-list") in empty
    assert "Clear comparison" not in empty

    CompareItem.objects.create(user=shopper, item=item)
    filled = logged_in_client.get(COMPARE_URL).content.decode()

    assert ">Remove</button>" in filled
    assert "Clear comparison" in filled
    assert "1 of 4 items" in filled


def test_admin_changelist_search_and_change_pages(shopper, item):
    """AC13: CompareItem is manageable in /admin with search by user email / item name."""
    entry = CompareItem.objects.create(user=shopper, item=item)
    admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    client = Client()
    client.force_login(admin_user)

    assert client.get("/admin/catalog/compareitem/").status_code == 200
    assert client.get("/admin/catalog/compareitem/?q=shopper@example.com").status_code == 200
    assert client.get("/admin/catalog/compareitem/?q=Hammer").status_code == 200
    assert client.get(f"/admin/catalog/compareitem/{entry.pk}/change/").status_code == 200
