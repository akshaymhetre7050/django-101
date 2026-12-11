"""Tests for the shop cart pages: add, update, remove, clear, auth, CSRF, queries, admin (DT-21)."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

from catalog.exceptions import CART_QUANTITY_ERROR
from catalog.models import CartItem, Item

User = get_user_model()

UNKNOWN_ID = 999_999
CART_URL = "/shop/cart/"
CHANGE_ROUTES = ["shop-cart-add", "shop-cart-update", "shop-cart-remove"]
BAD_QUANTITIES = [{"quantity": v} for v in ("0", "11", "abc", "")] + [{}]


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


def _quantity(user, entry):
    return CartItem.objects.get(user=user, item=entry).quantity


def test_item_page_add_form_for_logged_in(logged_in_client, item):
    """AC1: logged-in users get a quantity select and an Add to cart button."""
    body = logged_in_client.get(_url("shop-item-detail", item.pk)).content.decode()

    assert "Add to cart" in body
    assert 'name="quantity"' in body
    assert _url("shop-cart-add", item.pk) in body
    assert "Log in to add to cart" not in body


def test_item_page_login_link_for_anonymous(web_client, item):
    """AC6: anonymous users see the login link and no Add to cart button."""
    body = web_client.get(_url("shop-item-detail", item.pk)).content.decode()

    assert "Log in to add to cart" in body
    assert "Add to cart" not in body.replace("Log in to add to cart", "")


def test_add_twice_increments_single_line(logged_in_client, shopper, item):
    """AC1: adding 2 then 3 gives one line of 5, a success message and a redirect to the item."""
    url = _url("shop-cart-add", item.pk)

    logged_in_client.post(url, {"quantity": "2"})
    response = logged_in_client.post(url, {"quantity": "3"})

    assert response.status_code == 302
    assert response.url == _url("shop-item-detail", item.pk)
    assert any("Added 3" in m for m in _messages(response))
    assert CartItem.objects.filter(user=shopper).count() == 1
    assert _quantity(shopper, item) == 5


@pytest.mark.parametrize("data", BAD_QUANTITIES)
def test_add_invalid_quantity_shows_error(logged_in_client, shopper, item, data):
    """AC2: a bad quantity shows the error and creates nothing (no 500)."""
    response = logged_in_client.post(_url("shop-cart-add", item.pk), data)

    assert response.status_code == 302
    assert CART_QUANTITY_ERROR in _messages(response)
    assert CartItem.objects.count() == 0


@pytest.mark.parametrize("data", BAD_QUANTITIES)
def test_update_invalid_quantity_shows_error(logged_in_client, shopper, item, data):
    """AC2: a bad quantity on update shows the error and leaves the line unchanged."""
    CartItem.objects.create(user=shopper, item=item, quantity=3)

    response = logged_in_client.post(_url("shop-cart-update", item.pk), data)

    assert response.status_code == 302
    assert response.url == CART_URL
    assert CART_QUANTITY_ERROR in _messages(response)
    assert _quantity(shopper, item) == 3


def test_add_beyond_maximum_shows_error(logged_in_client, shopper, item):
    """AC10: an add pushing the line above 10 is rejected and the line stays unchanged."""
    CartItem.objects.create(user=shopper, item=item, quantity=8)

    response = logged_in_client.post(_url("shop-cart-add", item.pk), {"quantity": "3"})

    assert any("at most 10" in m for m in _messages(response))
    assert _quantity(shopper, item) == 8


def test_cart_page_shows_lines_and_totals(logged_in_client, shopper, item):
    """AC3: name link, unit price, quantity input, line total and grand total, 2 decimals."""
    cheap = Item.objects.create(name="Nail", price=Decimal("0.10"))
    CartItem.objects.create(user=shopper, item=item, quantity=3)
    CartItem.objects.create(user=shopper, item=cheap, quantity=3)

    body = logged_in_client.get(CART_URL).content.decode()

    assert _url("shop-item-detail", item.pk) in body
    assert "$9.99" in body
    assert "$29.97" in body
    assert "$0.30" in body
    assert "$30.27" in body
    assert 'value="3"' in body


def test_update_changes_quantity(logged_in_client, shopper, item):
    """AC4: update sets the quantity, shows a message and redirects to the cart."""
    CartItem.objects.create(user=shopper, item=item, quantity=1)

    response = logged_in_client.post(_url("shop-cart-update", item.pk), {"quantity": "6"})

    assert response.status_code == 302
    assert response.url == CART_URL
    assert any("quantity 6" in m for m in _messages(response))
    assert _quantity(shopper, item) == 6


def test_remove_deletes_line(logged_in_client, shopper, item):
    """AC4: remove deletes the line, shows a message and redirects to the cart."""
    CartItem.objects.create(user=shopper, item=item)

    response = logged_in_client.post(_url("shop-cart-remove", item.pk))

    assert response.url == CART_URL
    assert any("removed from your cart" in m for m in _messages(response))
    assert CartItem.objects.count() == 0


def test_clear_empties_cart_then_reports_empty(logged_in_client, shopper, item):
    """AC4: clear removes every line; clearing an empty cart is an info message."""
    CartItem.objects.create(user=shopper, item=item)

    first = logged_in_client.post(reverse("shop-cart-clear"))
    second = logged_in_client.post(reverse("shop-cart-clear"))

    assert first.url == CART_URL
    assert "Your cart was cleared." in _messages(first)
    assert "Your cart is already empty." in _messages(second)
    assert CartItem.objects.count() == 0


@pytest.mark.parametrize("name", ["shop-cart-update", "shop-cart-remove"])
def test_other_users_line_is_404_and_untouched(logged_in_client, other_shopper, item, name):
    """AC5: a line that exists only in another user's cart gives 404 and is untouched."""
    CartItem.objects.create(user=other_shopper, item=item, quantity=4)

    response = logged_in_client.post(_url(name, item.pk), {"quantity": "2"})

    assert response.status_code == 404
    assert _quantity(other_shopper, item) == 4


@pytest.mark.parametrize("name", CHANGE_ROUTES)
def test_unknown_item_is_404(logged_in_client, name):
    """AC5: an unknown item id returns 404."""
    assert logged_in_client.post(_url(name, UNKNOWN_ID), {"quantity": "1"}).status_code == 404


def test_cart_page_never_lists_other_users_lines(logged_in_client, other_shopper):
    """AC5: another user's lines never appear."""
    secret = Item.objects.create(name="Secret", price=Decimal("1.00"))
    CartItem.objects.create(user=other_shopper, item=secret)

    assert "Secret" not in logged_in_client.get(CART_URL).content.decode()


@pytest.mark.parametrize(
    "name",
    ["shop-cart", "shop-cart-add", "shop-cart-update", "shop-cart-remove", "shop-cart-clear"],
)
@pytest.mark.parametrize("method", ["get", "post"])
def test_anonymous_is_redirected_to_login(web_client, item, name, method):
    """AC6: every cart URL redirects anonymous users to login and changes nothing."""
    url = reverse(name) if name in ("shop-cart", "shop-cart-clear") else _url(name, item.pk)

    response = getattr(web_client, method)(url)

    assert response.status_code == 302
    assert response.url.startswith("/shop/login/?next=")
    assert CartItem.objects.count() == 0


@pytest.mark.parametrize("name", [*CHANGE_ROUTES, "shop-cart-clear"])
def test_get_on_change_endpoints_is_405(logged_in_client, item, name):
    """AC11: change endpoints are POST-only."""
    url = reverse(name) if name == "shop-cart-clear" else _url(name, item.pk)

    assert logged_in_client.get(url).status_code == 405


@pytest.mark.parametrize("name", [*CHANGE_ROUTES, "shop-cart-clear"])
def test_post_without_csrf_token_is_403(shopper, item, name):
    """AC11: a POST without a CSRF token is rejected."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(shopper)
    url = reverse(name) if name == "shop-cart-clear" else _url(name, item.pk)

    assert client.post(url, {"quantity": "1"}).status_code == 403
    assert CartItem.objects.count() == 0


def test_navbar_shows_cart_count(logged_in_client, shopper, item):
    """AC7: Cart (n) is the total quantity; anonymous users have no Cart link."""
    other = Item.objects.create(name="Saw", price=Decimal("5.00"))
    home = reverse("shop-home")
    assert b"Cart (0)" in logged_in_client.get(home).content

    CartItem.objects.create(user=shopper, item=item, quantity=2)
    CartItem.objects.create(user=shopper, item=other, quantity=3)

    assert b"Cart (5)" in logged_in_client.get(home).content
    assert b"Cart (" not in Client().get(home).content


@pytest.mark.parametrize("count", [1, 5])
def test_cart_page_query_budget(logged_in_client, shopper, count, django_assert_max_num_queries):
    """AC7: the cart page has no N+1 (session, user, lines, navbar wishlist count, navbar compare count DT-22)."""
    for i in range(count):
        entry = Item.objects.create(name=f"Item {i}", price=Decimal("1.00"))
        CartItem.objects.create(user=shopper, item=entry, quantity=2)

    with django_assert_max_num_queries(5):
        response = logged_in_client.get(CART_URL)

    assert response.status_code == 200


def test_empty_cart_state(logged_in_client):
    """AC13: an empty cart shows the empty text and a Browse items link."""
    body = logged_in_client.get(CART_URL).content.decode()

    assert "Your cart is empty." in body
    assert "Browse items" in body
    assert reverse("shop-item-list") in body


def test_admin_changelist_search_and_change_pages(shopper, item):
    """AC12: CartItem is manageable in /admin with search by user email / item name."""
    entry = CartItem.objects.create(user=shopper, item=item)
    admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    client = Client()
    client.force_login(admin_user)

    assert client.get("/admin/catalog/cartitem/").status_code == 200
    assert client.get("/admin/catalog/cartitem/?q=shopper@example.com").status_code == 200
    assert client.get(f"/admin/catalog/cartitem/{entry.pk}/change/").status_code == 200


def test_api_delete_removes_cart_lines_and_json_unchanged(authed_client, shopper):
    """AC8: deleting an item via the API removes its cart lines; /items JSON keys unchanged."""
    keep = authed_client.post("/items", {"name": "Keep", "price": "2.00"}, format="json").data
    gone = authed_client.post("/items", {"name": "Gone", "price": "3.00"}, format="json").data
    CartItem.objects.create(user=shopper, item_id=gone["id"])

    assert set(authed_client.get(f"/items/{keep['id']}").data) == set(keep)
    assert set(authed_client.get("/items").data) == {"items", "total", "skip", "limit"}
    assert authed_client.delete(f"/items/{gone['id']}").status_code == 204
    assert CartItem.objects.count() == 0
