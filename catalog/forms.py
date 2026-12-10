"""HTML forms for the server-rendered shop frontend."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from catalog.exceptions import CART_QUANTITY_ERROR
from catalog.models import (
    ANSWER_TEXT_MAX_LENGTH,
    CART_QUANTITY_MAX,
    CART_QUANTITY_MIN,
    QUESTION_TEXT_MAX_LENGTH,
    QUESTION_TEXT_MIN_LENGTH,
    RATING_MAX,
    RATING_MIN,
    REVIEW_COMMENT_MAX_LENGTH,
    Category,
    Item,
    Review,
)

User = get_user_model()

# Choices derived from the model bounds (DT-2: rating 1-5), so the form and the model
# cannot drift apart.
RATING_CHOICES = [
    (value, f"{value} star{'s' if value > 1 else ''}")
    for value in range(RATING_MIN, RATING_MAX + 1)
]


class EmailAuthenticationForm(AuthenticationForm):
    """Session login form labelled for email-based users."""

    username = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autofocus": True}))


class UserRegistrationForm(UserCreationForm):
    """Browser signup — same rules as POST /auth/register."""

    class Meta:
        model = User
        fields = ["email", "password1", "password2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs.setdefault("autofocus", True)
        self.fields["password1"].help_text = "At least 8 characters."
        self.fields["password2"].label = "Confirm password"

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class ItemFilterForm(forms.Form):
    """GET filters for the item list page."""

    name_contains = forms.CharField(required=False, label="Name contains")
    category = forms.ModelChoiceField(
        queryset=Category.objects.all(),
        required=False,
        empty_label="All categories",
    )
    min_price = forms.DecimalField(required=False, min_value=0, decimal_places=2, label="Min price")
    max_price = forms.DecimalField(required=False, min_value=0, decimal_places=2, label="Max price")


class ItemForm(forms.ModelForm):
    """Create/edit item in the browser (uses ItemService on save)."""

    class Meta:
        model = Item
        fields = ["name", "description", "price", "category"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
        }


class ReviewForm(forms.Form):
    """Create/edit the logged-in user's review of an item (saved via ReviewService)."""

    rating = forms.TypedChoiceField(
        label="Rating",
        choices=[("", "Select a rating"), *RATING_CHOICES],
        coerce=int,
    )
    comment = forms.CharField(
        label="Comment",
        required=False,
        max_length=REVIEW_COMMENT_MAX_LENGTH,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    @staticmethod
    def initial_from(review: Review | None) -> dict[str, object]:
        """Return form initial data for an existing review, or {} when there is none."""
        if review is None:
            return {}
        return {"rating": review.rating, "comment": review.comment}


class QuestionForm(forms.Form):
    """Ask a question about an item (saved via QuestionService; DT-20)."""

    text = forms.CharField(
        label="Your question",
        min_length=QUESTION_TEXT_MIN_LENGTH,
        max_length=QUESTION_TEXT_MAX_LENGTH,
        strip=True,  # whitespace-only input counts as empty, i.e. "required"
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class AnswerForm(forms.Form):
    """Staff answer to a question (saved via QuestionService; DT-20)."""

    text = forms.CharField(
        label="Your answer",
        min_length=1,
        max_length=ANSWER_TEXT_MAX_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class CartQuantityForm(forms.Form):
    """Quantity of one cart line, 1..10 (validated again by CartService; DT-21)."""

    quantity = forms.IntegerField(
        label="Quantity",
        min_value=CART_QUANTITY_MIN,
        max_value=CART_QUANTITY_MAX,
        error_messages={
            "required": CART_QUANTITY_ERROR,
            "invalid": CART_QUANTITY_ERROR,
            "min_value": CART_QUANTITY_ERROR,
            "max_value": CART_QUANTITY_ERROR,
        },
    )
