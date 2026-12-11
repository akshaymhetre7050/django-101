"""URLs for the server-rendered shop frontend."""

from django.urls import path

from catalog.web_views import (
    ItemCreateView,
    ItemDetailView,
    ItemListView,
    ShopHomeView,
    ShopLoginView,
    ShopLogoutView,
    ShopRegisterView,
)
from catalog.web_views_cart import (
    CartAddView,
    CartClearView,
    CartRemoveView,
    CartUpdateView,
    CartView,
)
from catalog.web_views_compare import (
    CompareAddView,
    CompareClearView,
    CompareRemoveView,
    CompareView,
)
from catalog.web_views_questions import (
    MyQuestionsView,
    QuestionAnswerView,
    QuestionCreateView,
    QuestionDeleteView,
)
from catalog.web_views_reviews import ReviewCreateView, ReviewDeleteView, ReviewUpdateView
from catalog.web_views_wishlist import WishlistAddView, WishlistRemoveView, WishlistView

urlpatterns = [
    path("", ShopHomeView.as_view(), name="shop-home"),
    path("items/", ItemListView.as_view(), name="shop-item-list"),
    path("items/new/", ItemCreateView.as_view(), name="shop-item-create"),
    path("items/<int:pk>/", ItemDetailView.as_view(), name="shop-item-detail"),
    path("items/<int:pk>/review/new/", ReviewCreateView.as_view(), name="shop-review-create"),
    path("items/<int:pk>/review/edit/", ReviewUpdateView.as_view(), name="shop-review-edit"),
    path("items/<int:pk>/review/delete/", ReviewDeleteView.as_view(), name="shop-review-delete"),
    path("items/<int:pk>/wishlist/add/", WishlistAddView.as_view(), name="shop-wishlist-add"),
    path(
        "items/<int:pk>/wishlist/remove/",
        WishlistRemoveView.as_view(),
        name="shop-wishlist-remove",
    ),
    path("wishlist/", WishlistView.as_view(), name="shop-wishlist"),
    path("cart/", CartView.as_view(), name="shop-cart"),
    path("cart/add/<int:pk>/", CartAddView.as_view(), name="shop-cart-add"),
    path("cart/update/<int:pk>/", CartUpdateView.as_view(), name="shop-cart-update"),
    path("cart/remove/<int:pk>/", CartRemoveView.as_view(), name="shop-cart-remove"),
    path("cart/clear/", CartClearView.as_view(), name="shop-cart-clear"),
    path("compare/", CompareView.as_view(), name="shop-compare"),
    path("compare/add/<int:pk>/", CompareAddView.as_view(), name="shop-compare-add"),
    path("compare/remove/<int:pk>/", CompareRemoveView.as_view(), name="shop-compare-remove"),
    path("compare/clear/", CompareClearView.as_view(), name="shop-compare-clear"),
    path(
        "items/<int:pk>/questions/new/",
        QuestionCreateView.as_view(),
        name="shop-question-create",
    ),
    path("questions/mine/", MyQuestionsView.as_view(), name="shop-my-questions"),
    path(
        "questions/<int:pk>/answer/",
        QuestionAnswerView.as_view(),
        name="shop-question-answer",
    ),
    path(
        "questions/<int:pk>/delete/",
        QuestionDeleteView.as_view(),
        name="shop-question-delete",
    ),
    path("login/", ShopLoginView.as_view(), name="shop-login"),
    path("logout/", ShopLogoutView.as_view(), name="shop-logout"),
    path("register/", ShopRegisterView.as_view(), name="shop-register"),
]
