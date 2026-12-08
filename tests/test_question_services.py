"""Unit tests for catalog.question_services.QuestionService and the Question model (DT-20).

Covers ask / answer / delete / list, validation, permissions, the answer-consistency
constraint, cascades and display helpers.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone

from catalog.exceptions import (
    InvalidQuestionTextError,
    ItemNotFoundError,
    QuestionAlreadyAnsweredError,
    QuestionNotFoundError,
    QuestionNotOwnerError,
)
from catalog.models import Item, Question
from catalog.question_services import QUESTIONS_PAGE_SIZE, QuestionService

User = get_user_model()

UNKNOWN_ID = 999_999
VALID_TEXT = "Does this come in blue?"


@pytest.fixture
def author():
    """The user who asks questions."""
    return User.objects.create_user("alice@example.com", "secret123")


@pytest.fixture
def other_user():
    """Another, non-staff user."""
    return User.objects.create_user("bob@example.com", "secret123")


@pytest.fixture
def staff():
    """A staff user who answers questions."""
    user = User.objects.create_user("carol@example.com", "secret123")
    user.is_staff = True
    user.save()
    return user


@pytest.fixture
def item():
    """A catalog item."""
    return Item.objects.create(name="Hammer", price=Decimal("9.99"))


def _ask(item, author, text=VALID_TEXT):
    return QuestionService.ask_question(item.pk, author.pk, text)


def test_ask_saves_stripped_unanswered_question(item, author):
    """A valid question is stripped, saved and unanswered."""
    question = _ask(item, author, f"  {VALID_TEXT}  ")

    assert question.text == VALID_TEXT
    assert question.item_id == item.pk
    assert question.author_id == author.pk
    assert question.is_answered is False
    assert Question.objects.count() == 1


@pytest.mark.parametrize("text", ["x" * 10, "x" * 500], ids=["min", "max"])
def test_ask_accepts_boundary_lengths(item, author, text):
    """Exactly 10 and 500 characters are accepted."""
    assert _ask(item, author, text).text == text


@pytest.mark.parametrize(
    "text",
    ["x" * 9, f"  {'x' * 9}  ", "x" * 501, "          ", "", None, 123],
    ids=["short", "short-padded", "long", "spaces", "empty", "none", "int"],
)
def test_ask_rejects_invalid_text(item, author, text):
    """Too short, too long, blank and non-str text raise and save nothing."""
    with pytest.raises(InvalidQuestionTextError):
        _ask(item, author, text)

    assert Question.objects.count() == 0


def test_ask_unknown_item(author):
    """An unknown item raises ItemNotFoundError."""
    with pytest.raises(ItemNotFoundError):
        QuestionService.ask_question(UNKNOWN_ID, author.pk, VALID_TEXT)


def test_get_question_unknown():
    """An unknown question raises QuestionNotFoundError."""
    with pytest.raises(QuestionNotFoundError):
        QuestionService.get_question(UNKNOWN_ID)


def test_answer_by_staff(item, author, staff):
    """A staff answer stores the text, the answerer and the time."""
    question = _ask(item, author)

    answered = QuestionService.answer_question(question.pk, staff.pk, "  Yes, in blue.  ")

    assert answered.answer == "Yes, in blue."
    assert answered.answered_by_id == staff.pk
    assert answered.answered_at is not None
    assert answered.is_answered is True


def test_answer_by_non_staff_denied(item, author, other_user):
    """A non-staff user cannot answer; the question stays unchanged."""
    question = _ask(item, author)

    with pytest.raises(PermissionDenied):
        QuestionService.answer_question(question.pk, other_user.pk, "Sure thing")

    question.refresh_from_db()
    assert question.answer == ""
    assert question.answered_at is None


def test_answer_twice_keeps_first_answer(item, author, staff):
    """Answering an answered question raises and keeps the original answer."""
    question = _ask(item, author)
    QuestionService.answer_question(question.pk, staff.pk, "First answer")

    with pytest.raises(QuestionAlreadyAnsweredError):
        QuestionService.answer_question(question.pk, staff.pk, "Second answer")

    question.refresh_from_db()
    assert question.answer == "First answer"


def test_answer_unknown_question(staff):
    """An unknown question raises QuestionNotFoundError."""
    with pytest.raises(QuestionNotFoundError):
        QuestionService.answer_question(UNKNOWN_ID, staff.pk, "Answer")


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001], ids=["empty", "spaces", "too-long"])
def test_answer_invalid_text(item, author, staff, text):
    """An empty or too long answer raises and leaves the question unanswered."""
    question = _ask(item, author)

    with pytest.raises(InvalidQuestionTextError):
        QuestionService.answer_question(question.pk, staff.pk, text)

    question.refresh_from_db()
    assert question.is_answered is False


def test_answer_accepts_max_length(item, author, staff):
    """A 1000-character answer is accepted."""
    question = _ask(item, author)

    answered = QuestionService.answer_question(question.pk, staff.pk, "x" * 1000)

    assert len(answered.answer) == 1000


def test_delete_own_unanswered(item, author):
    """The author can delete an unanswered question."""
    question = _ask(item, author)

    QuestionService.delete_question(question.pk, author.pk)

    assert Question.objects.count() == 0


def test_delete_other_users_question(item, author, other_user):
    """Another user gets QuestionNotOwnerError and the row stays."""
    question = _ask(item, author)

    with pytest.raises(QuestionNotOwnerError):
        QuestionService.delete_question(question.pk, other_user.pk)

    assert Question.objects.count() == 1


def test_delete_answered(item, author, staff):
    """An answered question cannot be deleted."""
    question = _ask(item, author)
    QuestionService.answer_question(question.pk, staff.pk, "Answer")

    with pytest.raises(QuestionAlreadyAnsweredError):
        QuestionService.delete_question(question.pk, author.pk)

    assert Question.objects.count() == 1


def test_delete_unknown(author):
    """An unknown question raises QuestionNotFoundError."""
    with pytest.raises(QuestionNotFoundError):
        QuestionService.delete_question(UNKNOWN_ID, author.pk)


def test_delete_answered_between_check_and_delete(item, author, staff, monkeypatch):
    """A question answered after the ownership check is kept (conditional delete)."""
    question = _ask(item, author)
    stale = Question.objects.get(pk=question.pk)
    QuestionService.answer_question(question.pk, staff.pk, "Answer")
    monkeypatch.setattr(QuestionService, "get_question", staticmethod(lambda _id: stale))

    with pytest.raises(QuestionAlreadyAnsweredError):
        QuestionService.delete_question(question.pk, author.pk)

    assert Question.objects.filter(pk=question.pk).exists()


def test_delete_removed_between_check_and_delete(item, author, monkeypatch):
    """A question removed after the check raises QuestionNotFoundError."""
    question = _ask(item, author)
    stale = Question.objects.get(pk=question.pk)
    Question.objects.filter(pk=question.pk).delete()
    monkeypatch.setattr(QuestionService, "get_question", staticmethod(lambda _id: stale))

    with pytest.raises(QuestionNotFoundError):
        QuestionService.delete_question(question.pk, author.pk)


def test_list_for_item_newest_first_constant_queries(
    item, author, staff, django_assert_num_queries
):
    """Only this item's questions, newest first, in two queries (count + page) with relations."""
    other_item = Item.objects.create(name="Saw", price=Decimal("5.00"))
    old = _ask(item, author, "Old question here")
    new = _ask(item, author, "New question here")
    _ask(other_item, author, "Question on saw")
    now = timezone.now()
    Question.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=2))
    Question.objects.filter(pk=new.pk).update(created_at=now - timedelta(days=1))
    QuestionService.answer_question(old.pk, staff.pk, "Old answer")

    with django_assert_num_queries(2):
        questions = QuestionService.list_for_item(item.pk)
        for q in questions:
            _ = (q.author_name, q.answerer_name)

    assert [q.pk for q in questions] == [new.pk, old.pk]


def test_list_for_user_newest_first_item_loaded(
    item, author, other_user, django_assert_num_queries
):
    """Only the user's questions, newest first, with the item loaded in the same query."""
    other_item = Item.objects.create(name="Saw", price=Decimal("5.00"))
    first = _ask(item, author, "First question here")
    second = _ask(other_item, author, "Second question here")
    _ask(item, other_user, "Someone else's question")
    now = timezone.now()
    Question.objects.filter(pk=first.pk).update(created_at=now - timedelta(days=1))

    with django_assert_num_queries(2):
        questions = QuestionService.list_for_user(author.pk)
        names = [q.item.name for q in questions]

    assert [q.pk for q in questions] == [second.pk, first.pk]
    assert names == ["Saw", "Hammer"]


def _ask_many(item, author, count):
    """Create `count` questions with strictly increasing created_at; return them oldest first."""
    base = timezone.now() - timedelta(days=count)
    questions = []
    for n in range(count):
        question = _ask(item, author, f"Question number {n:03d}")
        Question.objects.filter(pk=question.pk).update(created_at=base + timedelta(minutes=n))
        questions.append(question)
    return questions


@pytest.mark.parametrize("method", ["list_for_item", "list_for_user"])
def test_list_is_paginated_newest_first(item, author, method):
    """CR-003: a page holds at most QUESTIONS_PAGE_SIZE newest questions; page 2 the rest."""
    questions = _ask_many(item, author, QUESTIONS_PAGE_SIZE + 1)
    owner_id = item.pk if method == "list_for_item" else author.pk
    list_method = getattr(QuestionService, method)

    first = list_method(owner_id, 1)
    second = list_method(owner_id, 2)

    assert len(first) == QUESTIONS_PAGE_SIZE
    assert [q.pk for q in first] == [q.pk for q in reversed(questions[1:])]
    assert [q.pk for q in second] == [questions[0].pk]
    assert first.paginator.count == QUESTIONS_PAGE_SIZE + 1


@pytest.mark.parametrize("method", ["list_for_item", "list_for_user"])
@pytest.mark.parametrize("page", [None, "abc", ""])
def test_list_invalid_page_shows_first_page(item, author, method, page):
    """CR-003: a missing or invalid page value falls back to page 1."""
    _ask_many(item, author, QUESTIONS_PAGE_SIZE + 1)
    owner_id = item.pk if method == "list_for_item" else author.pk

    result = getattr(QuestionService, method)(owner_id, page)

    assert result.number == 1


@pytest.mark.parametrize("method", ["list_for_item", "list_for_user"])
def test_list_out_of_range_page_shows_last_page(item, author, method):
    """CR-003: a page beyond the end shows the last page."""
    _ask_many(item, author, QUESTIONS_PAGE_SIZE + 1)
    owner_id = item.pk if method == "list_for_item" else author.pk

    result = getattr(QuestionService, method)(owner_id, 99)

    assert result.number == 2
    assert len(result) == 1


def test_constraint_answer_without_answered_at(item, author):
    """An answer without answered_at violates question_answer_consistent."""
    with pytest.raises(IntegrityError), transaction.atomic():
        Question.objects.create(item=item, author=author, text=VALID_TEXT, answer="Hi")


def test_constraint_answered_at_without_answer(item, author):
    """answered_at with an empty answer violates question_answer_consistent."""
    with pytest.raises(IntegrityError), transaction.atomic():
        Question.objects.create(
            item=item, author=author, text=VALID_TEXT, answered_at=timezone.now()
        )


def test_cascade_on_item_delete(item, author):
    """Deleting the item deletes its questions."""
    _ask(item, author)

    item.delete()

    assert Question.objects.count() == 0


def test_cascade_on_author_delete(item, author):
    """Deleting the author deletes their questions."""
    _ask(item, author)

    author.delete()

    assert Question.objects.count() == 0


def test_staff_delete_keeps_answer(item, author, staff):
    """Deleting the staff user keeps the answer; the answerer shows as Staff."""
    question = _ask(item, author)
    QuestionService.answer_question(question.pk, staff.pk, "Answer text")

    staff.delete()

    question.refresh_from_db()
    assert question.answer == "Answer text"
    assert question.answered_by is None
    assert question.answerer_name == "Staff"


def test_display_names_are_email_local_part(item, author, staff):
    """author_name / answerer_name show the e-mail local part, never the address."""
    question = _ask(item, author)
    answered = QuestionService.answer_question(question.pk, staff.pk, "Answer text")

    assert answered.author_name == "alice"
    assert answered.answerer_name == "carol"
    assert str(answered) == f"Question {answered.pk} on item {item.pk} by user {author.pk}"
