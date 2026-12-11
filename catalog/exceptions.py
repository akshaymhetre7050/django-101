"""DRF exceptions with FastAPI-style error codes."""

from rest_framework.exceptions import APIException

from catalog.models import (
    ANSWER_TEXT_MAX_LENGTH,
    CART_QUANTITY_MAX,
    CART_QUANTITY_MIN,
    COMPARE_MAX_ITEMS,
    QUESTION_TEXT_MAX_LENGTH,
    QUESTION_TEXT_MIN_LENGTH,
    RATING_MAX,
    RATING_MIN,
    REVIEW_COMMENT_MAX_LENGTH,
)

# Message used when a staff answer is empty or longer than ANSWER_TEXT_MAX_LENGTH.
ANSWER_TEXT_ERROR = f"Answer must be 1-{ANSWER_TEXT_MAX_LENGTH} characters"

# Message used when a cart quantity is not a whole number in
# CART_QUANTITY_MIN..CART_QUANTITY_MAX (DT-21).
CART_QUANTITY_ERROR = (
    f"Quantity must be a whole number from {CART_QUANTITY_MIN} to {CART_QUANTITY_MAX}."
)

# Shown when an add would exceed COMPARE_MAX_ITEMS items in a comparison (DT-22).
COMPARE_LIMIT_ERROR = f"You can compare up to {COMPARE_MAX_ITEMS} items."
# Shown when the item is already in the shopper's comparison (DT-22).
COMPARE_ITEM_EXISTS_MESSAGE = "Already in comparison."


class ItemNotFoundError(APIException):
    status_code = 404
    default_detail = "Item not found"
    default_code = "ITEM_NOT_FOUND"


class CategoryNotFoundError(APIException):
    status_code = 404
    default_detail = "Category not found"
    default_code = "CATEGORY_NOT_FOUND"


class CategoryInUseError(APIException):
    status_code = 409
    default_detail = "Category has items and cannot be deleted"
    default_code = "CATEGORY_IN_USE"


class CategoryNameExistsError(APIException):
    status_code = 409
    default_detail = "Category name already exists"
    default_code = "CATEGORY_NAME_EXISTS"

    def __init__(self, name: str) -> None:
        detail = f"Category name '{name}' already exists"
        super().__init__(detail=detail)


class ReviewNotFoundError(APIException):
    """No review with that id exists for the given item."""

    status_code = 404
    default_detail = "Review not found"
    default_code = "REVIEW_NOT_FOUND"


class ReviewNotOwnerError(APIException):
    """The acting user is not the author of the review."""

    status_code = 403
    default_detail = "You can only change your own review"
    default_code = "REVIEW_NOT_OWNER"


class ReviewExistsError(APIException):
    """The user already has a review of this item (one review per user per item)."""

    status_code = 409
    default_detail = "You have already reviewed this item"
    default_code = "REVIEW_EXISTS"


class InvalidRatingError(APIException):
    """The rating is outside RATING_MIN..RATING_MAX."""

    status_code = 422
    default_detail = f"Rating must be between {RATING_MIN} and {RATING_MAX}"
    default_code = "INVALID_RATING"


class InvalidCommentError(APIException):
    """The comment is not text or is longer than REVIEW_COMMENT_MAX_LENGTH."""

    status_code = 422
    default_detail = f"Comment must be text of at most {REVIEW_COMMENT_MAX_LENGTH} characters"
    default_code = "INVALID_COMMENT"


class WishlistItemExistsError(APIException):
    """The item is already in the user's wishlist."""

    status_code = 409
    default_detail = "Item is already in your wishlist"
    default_code = "WISHLIST_ITEM_EXISTS"


class WishlistItemNotFoundError(APIException):
    """The item is not in the user's wishlist."""

    status_code = 404
    default_detail = "Item is not in your wishlist"
    default_code = "WISHLIST_ITEM_NOT_FOUND"


class CartItemNotFoundError(APIException):
    """The item is not in the user's cart."""

    status_code = 404
    default_detail = "Item is not in your cart"
    default_code = "CART_ITEM_NOT_FOUND"


class InvalidCartQuantityError(APIException):
    """The quantity is not a whole number in CART_QUANTITY_MIN..CART_QUANTITY_MAX.

    Also raised when an add would push a line above CART_QUANTITY_MAX.
    """

    status_code = 422
    default_detail = CART_QUANTITY_ERROR
    default_code = "INVALID_CART_QUANTITY"


class CompareItemExistsError(APIException):
    """The item is already in the user's comparison."""

    status_code = 409
    default_detail = COMPARE_ITEM_EXISTS_MESSAGE
    default_code = "COMPARE_ITEM_EXISTS"


class CompareItemNotFoundError(APIException):
    """The item is not in the user's comparison."""

    status_code = 404
    default_detail = "Item is not in your comparison"
    default_code = "COMPARE_ITEM_NOT_FOUND"


class CompareLimitError(APIException):
    """The comparison already holds COMPARE_MAX_ITEMS items."""

    status_code = 409
    default_detail = COMPARE_LIMIT_ERROR
    default_code = "COMPARE_LIMIT_REACHED"


class QuestionNotFoundError(APIException):
    """No question with that id exists."""

    status_code = 404
    default_detail = "Question not found"
    default_code = "QUESTION_NOT_FOUND"


class QuestionNotOwnerError(APIException):
    """The acting user did not ask the question, so may not delete it."""

    status_code = 403
    default_detail = "You can only delete your own question"
    default_code = "QUESTION_NOT_OWNER"


class QuestionAlreadyAnsweredError(APIException):
    """The question has an answer, so it can no longer be answered or deleted."""

    status_code = 409
    default_detail = "This question has already been answered"
    default_code = "QUESTION_ALREADY_ANSWERED"


class InvalidQuestionTextError(APIException):
    """The question or answer text is not text or is outside its length bounds."""

    status_code = 422
    default_detail = (
        f"Question must be {QUESTION_TEXT_MIN_LENGTH}-{QUESTION_TEXT_MAX_LENGTH} characters"
    )
    default_code = "INVALID_QUESTION_TEXT"


class UserEmailExistsError(APIException):
    status_code = 409
    default_detail = "User email already exists"
    default_code = "USER_EMAIL_EXISTS"

    def __init__(self, email: str) -> None:
        detail = f"User email '{email}' already exists"
        super().__init__(detail=detail)
