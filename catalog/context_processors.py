"""Template context processors for the shop (DT-21, DT-22)."""

from functools import partial

from django.http import HttpRequest

from catalog.cart_services import CartService
from catalog.compare_services import CompareService


def cart(request: HttpRequest) -> dict[str, object]:
    """Provide a lazy ``cart_count`` for logged-in shoppers' templates (DT-21).

    The value is a callable, not a number: the template engine calls it only when
    ``{{ cart_count }}`` is rendered, so pages that do not show it (admin, API docs)
    run no query, and pages that do run one aggregate query. A view that already
    knows the count (the cart page) sets its own ``cart_count``, which overrides
    this one because view context takes precedence over context processors.
    Anonymous users (and requests without auth middleware) get no ``cart_count``.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"cart_count": partial(CartService.get_count, user.pk)}


def compare(request: HttpRequest) -> dict[str, object]:
    """Provide a lazy ``compare_count`` for logged-in shoppers' templates (DT-22).

    Same contract as ``cart``: evaluated only when rendered (one COUNT query); the
    compare page overrides it; anonymous users get nothing.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"compare_count": partial(CompareService.get_count, user.pk)}
