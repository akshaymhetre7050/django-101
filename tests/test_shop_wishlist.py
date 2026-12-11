"""Tests for the shop wishlist pages: add, remove, list, auth, CSRF, queries, admin (DT-19)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from catalog.models import Category, Item, WishlistItem

User = get_user_model()

UNKNOWN_ID = 999_999
WISHLIST_URL = "/shop/wishlist/"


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


def test_item_page_shows_add_button_then_remove_button(logged_in_client, item):
    """AC1: add from the item page, then the button reads Remove."""
    page = logged_in_client.get(_url("shop-item-detail", item.pk))
    assert b"Add to wishlist" in page.content

    response = logged_in_client.post(_url("shop-wishlist-add", item.pk), follow=True)

    assert any("added to your wishlist" in m for m in _messages(response))
    assert b"Remove from wishlist" in response.content
    assert b"Add to wishlist" not in response.content


def test_duplicate_add_shows_info_message(logged_in_client, shopper, item):
    """AC2: a duplicate add redirects with an info message, still one row."""
    WishlistItem.objects.create(user=shopper, item=item)

    response = logged_in_client.post(_url("shop-wishlist-add", item.pk))

    assert response.status_code == 302
    assert any("already in your wishlist" in m for m in _messages(response))
    assert WishlistItem.objects.count() == 1


def test_remove_saved_item(logged_in_client, shopper, item):
    """AC3: removing a saved item deletes it and shows a message."""
    WishlistItem.objects.create(user=shopper, item=item)

    response = logged_in_client.post(_url("shop-wishlist-remove", item.pk))

    assert response.status_code == 302
    assert any("removed from your wishlist" in m for m in _messages(response))
    assert WishlistItem.objects.count() == 0


def test_remove_not_saved_is_404(logged_in_client, item):
    """AC3: removing an item that is not saved returns 404."""
    assert logged_in_client.post(_url("shop-wishlist-remove", item.pk)).status_code == 404


@pytest.mark.parametrize("name", ["shop-wishlist-add", "shop-wishlist-remove"])
def test_unknown_item_is_404(logged_in_client, name):
    """AC12: an unknown item id returns 404."""
    assert logged_in_client.post(_url(name, UNKNOWN_ID)).status_code == 404


def test_wishlist_page_lists_own_items_newest_first(logged_in_client, shopper, other_shopper, item):
    """AC4/AC5: own items only, newest first, with name, category, price and links."""
    tools = Category.objects.create(name="Tools")
    newer = Item.objects.create(name="Saw", price=Decimal("19.99"), category=tools)
    foreign = Item.objects.create(name="Secret", price=Decimal("1.00"))
    old = WishlistItem.objects.create(user=shopper, item=item)
    new = WishlistItem.objects.create(user=shopper, item=newer)
    WishlistItem.objects.create(user=other_shopper, item=foreign)
    now = timezone.now()
    WishlistItem.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=1))
    WishlistItem.objects.filter(pk=new.pk).update(created_at=now)

    body = logged_in_client.get(WISHLIST_URL).content.decode()

    assert body.index("Saw") < body.index("Hammer")
    assert "Tools" in body
    assert "Uncategorized" in body
    assert "$19.99" in body
    assert _url("shop-item-detail", newer.pk) in body
    assert _url("shop-wishlist-remove", newer.pk) in body
    assert "Secret" not in body


def test_wishlist_page_empty_state(logged_in_client):
    """AC4: an empty wishlist shows the empty text and a link to the item list."""
    body = logged_in_client.get(WISHLIST_URL).content.decode()

    assert "Your wishlist is empty" in body
    assert reverse("shop-item-list") in body


def test_other_users_remove_is_404_and_row_untouched(other_shopper, shopper, item):
    """AC5: another user cannot remove my row."""
    WishlistItem.objects.create(user=shopper, item=item)
    client = Client()
    client.force_login(other_shopper)

    assert client.post(_url("shop-wishlist-remove", item.pk)).status_code == 404
    assert WishlistItem.objects.filter(user=shopper, item=item).exists()


def test_anonymous_sees_no_link_or_button(web_client, item):
    """AC6: anonymous users get neither the nav link nor the button."""
    body = web_client.get(_url("shop-item-detail", item.pk)).content.decode()

    assert "Wishlist (" not in body
    assert "wishlist" not in body.lower()


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", WISHLIST_URL),
        ("post", "/shop/items/1/wishlist/add/"),
        ("post", "/shop/items/1/wishlist/remove/"),
    ],
)
def test_anonymous_redirected_to_login(web_client, method, path):
    """AC6: every wishlist endpoint redirects anonymous users to login."""
    response = getattr(web_client, method)(path)

    assert response.status_code == 302
    assert response["Location"].startswith("/shop/login/")


@pytest.mark.parametrize("name", ["shop-wishlist-add", "shop-wishlist-remove"])
def test_get_on_post_only_endpoints_is_405(logged_in_client, item, name):
    """AC7: GET on add / remove returns 405."""
    assert logged_in_client.get(_url(name, item.pk)).status_code == 405


def test_post_without_csrf_token_is_403(shopper, item):
    """AC7: the POST endpoints are CSRF protected."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(shopper)

    assert client.post(_url("shop-wishlist-add", item.pk)).status_code == 403


def test_next_local_url_honoured(logged_in_client, item):
    """AC7: a safe local next is followed."""
    response = logged_in_client.post(_url("shop-wishlist-add", item.pk), {"next": WISHLIST_URL})

    assert response["Location"] == WISHLIST_URL


def test_next_external_url_ignored(logged_in_client, item):
    """AC7: an external next falls back to the item page."""
    response = logged_in_client.post(
        _url("shop-wishlist-add", item.pk), {"next": "https://evil.example.com/"}
    )

    assert response["Location"] == _url("shop-item-detail", item.pk)


def test_nav_shows_wishlist_count(logged_in_client, shopper, item):
    """AC6: logged-in users see Wishlist (n) in the nav."""
    other = Item.objects.create(name="Saw", price=Decimal("19.99"))
    assert b"Wishlist (0)" in logged_in_client.get(reverse("shop-home")).content
    WishlistItem.objects.create(user=shopper, item=item)
    WishlistItem.objects.create(user=shopper, item=other)

    assert b"Wishlist (2)" in logged_in_client.get(reverse("shop-home")).content


@pytest.mark.parametrize("count", [1, 5])
def test_wishlist_page_query_budget(
    logged_in_client, shopper, count, django_assert_max_num_queries
):
    """AC9: at most 5 queries regardless of the number of items (3 + the navbar cart count, DT-21, + the navbar compare count, DT-22)."""
    category = Category.objects.create(name="Tools")
    for i in range(count):
        entry = Item.objects.create(name=f"Item {i}", price=Decimal("1.00"), category=category)
        WishlistItem.objects.create(user=shopper, item=entry)

    with django_assert_max_num_queries(5):
        response = logged_in_client.get(WISHLIST_URL)

    assert response.status_code == 200


def test_admin_changelist_and_change_pages(shopper, item):
    """AC10: WishlistItem is manageable in /admin."""
    entry = WishlistItem.objects.create(user=shopper, item=item)
    admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    client = Client()
    client.force_login(admin_user)

    assert client.get("/admin/catalog/wishlistitem/").status_code == 200
    assert client.get(f"/admin/catalog/wishlistitem/{entry.pk}/change/").status_code == 200
