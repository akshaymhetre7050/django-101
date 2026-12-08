"""Tests for the shop question & answer pages: ask, answer, delete, my questions, auth,
CSRF, query budget and admin (DT-20)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from catalog.admin import QUESTION_ADMIN_PREVIEW_CHARS, QuestionAdmin
from catalog.models import ANSWER_TEXT_MAX_LENGTH, Item, Question
from catalog.question_services import QUESTIONS_PAGE_SIZE, QuestionService

User = get_user_model()

UNKNOWN_ID = 999_999
LOGIN_URL = "/shop/login/"
TEXT = "Does this come in blue?"


@pytest.fixture
def web_client() -> Client:
    """Anonymous browser client."""
    return Client()


@pytest.fixture
def shopper():
    """The logged-in shopper who asks questions."""
    return User.objects.create_user("shopper@example.com", "secret123")


@pytest.fixture
def other_shopper():
    """Another shopper."""
    return User.objects.create_user("other@example.com", "secret123")


@pytest.fixture
def staff_user():
    """A staff user."""
    user = User.objects.create_user("support@example.com", "secret123")
    user.is_staff = True
    user.save()
    return user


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


@pytest.fixture
def staff_client(staff_user) -> Client:
    """Client logged in as the staff user."""
    client = Client()
    client.force_login(staff_user)
    return client


def _url(name, pk):
    return reverse(name, kwargs={"pk": pk})


def _messages(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


def _ask(item, user, text=TEXT):
    return QuestionService.ask_question(item.pk, user.pk, text)


def _answered(item, user, staff_user, text=TEXT, answer="Yes, in blue."):
    question = _ask(item, user, text)
    return QuestionService.answer_question(question.pk, staff_user.pk, answer)


def test_ask_question_redirects_and_shows_awaiting(logged_in_client, item):
    """AC1: asking redirects to the item page, shows a message and the question on top."""
    _ask(item, User.objects.create_user("early@example.com", "secret123"), "An older question")
    Question.objects.update(created_at=timezone.now() - timedelta(days=1))

    response = logged_in_client.post(_url("shop-question-create", item.pk), {"text": TEXT})

    assert response.status_code == 302
    assert response["Location"] == f"{_url('shop-item-detail', item.pk)}#questions"
    page = logged_in_client.get(response["Location"])
    content = page.content.decode()
    assert TEXT in content
    assert "Awaiting answer" in content
    assert content.index(TEXT) < content.index("An older question")


def test_ask_question_success_message(logged_in_client, item):
    """AC1: the success message is shown after following the redirect."""
    response = logged_in_client.post(
        _url("shop-question-create", item.pk), {"text": TEXT}, follow=True
    )

    assert any("question was posted" in m for m in _messages(response))
    assert Question.objects.count() == 1


@pytest.mark.parametrize(
    "text", ["short", "x" * 501, "            "], ids=["short", "long", "spaces"]
)
def test_invalid_question_shows_inline_error(logged_in_client, item, text):
    """AC2: invalid text re-renders the item page with an error; nothing is saved."""
    response = logged_in_client.post(_url("shop-question-create", item.pk), {"text": text})

    assert response.status_code == 200
    assert b"errorlist" in response.content
    assert b"Questions &amp; answers" in response.content
    assert Question.objects.count() == 0


def test_ask_on_unknown_item_is_404(logged_in_client):
    """Asking about an unknown item is a 404."""
    response = logged_in_client.post(_url("shop-question-create", UNKNOWN_ID), {"text": TEXT})

    assert response.status_code == 404


def test_staff_sees_answer_form_and_answers(staff_client, shopper, staff_user, item):
    """AC3: staff see the answer form; answering shows answer, name and date, no badge."""
    question = _ask(item, shopper)
    page = staff_client.get(_url("shop-item-detail", item.pk))
    assert f'id="answer-text-{question.pk}"'.encode() in page.content

    response = staff_client.post(
        _url("shop-question-answer", question.pk), {"text": "Yes, in blue."}, follow=True
    )

    content = response.content.decode()
    assert any("answer was posted" in m for m in _messages(response))
    assert "Yes, in blue." in content
    assert "Answered by support on" in content
    assert timezone.now().strftime("%b") in content
    assert "Awaiting answer" not in content
    assert f"answer-text-{question.pk}" not in content


def test_non_staff_has_no_answer_form_and_gets_403(logged_in_client, shopper, item):
    """AC4: no answer form for non-staff; POSTing an answer is 403."""
    question = _ask(item, shopper)

    page = logged_in_client.get(_url("shop-item-detail", item.pk))
    response = logged_in_client.post(_url("shop-question-answer", question.pk), {"text": "Hi"})

    assert f"answer-text-{question.pk}".encode() not in page.content
    assert response.status_code == 403
    question.refresh_from_db()
    assert question.is_answered is False


def test_answering_answered_question_shows_message(staff_client, shopper, staff_user, item):
    """AC4: a second answer redirects with a message and keeps the first answer."""
    question = _answered(item, shopper, staff_user)

    response = staff_client.post(_url("shop-question-answer", question.pk), {"text": "Other"})

    assert response.status_code == 302
    assert any("already been answered" in m for m in _messages(response))
    question.refresh_from_db()
    assert question.answer == "Yes, in blue."


def test_answer_unknown_question_is_404(staff_client):
    """AC4: answering an unknown question is a 404."""
    response = staff_client.post(_url("shop-question-answer", UNKNOWN_ID), {"text": "Hi"})

    assert response.status_code == 404


@pytest.mark.parametrize("text", ["", "x" * 1001], ids=["empty", "too-long"])
def test_invalid_answer_shows_error_message(staff_client, shopper, item, text):
    """An invalid answer is reported as an error message after a redirect."""
    question = _ask(item, shopper)

    response = staff_client.post(_url("shop-question-answer", question.pk), {"text": text})

    assert response.status_code == 302
    assert any("Answer must be 1-1000 characters" in m for m in _messages(response))
    question.refresh_from_db()
    assert question.is_answered is False


def test_author_deletes_unanswered_question(logged_in_client, shopper, item):
    """AC5: the author can delete an unanswered question."""
    question = _ask(item, shopper)
    page = logged_in_client.get(_url("shop-item-detail", item.pk))
    assert b"Delete question" in page.content

    response = logged_in_client.post(_url("shop-question-delete", question.pk), follow=True)

    assert any("question was deleted" in m for m in _messages(response))
    assert Question.objects.count() == 0


def test_other_user_cannot_delete(logged_in_client, other_shopper, item):
    """AC5: deleting another user's question is 403 and the row stays."""
    question = _ask(item, other_shopper)

    response = logged_in_client.post(_url("shop-question-delete", question.pk))

    assert response.status_code == 403
    assert Question.objects.filter(pk=question.pk).exists()


def test_answered_question_cannot_be_deleted(logged_in_client, shopper, staff_user, item):
    """AC5: deleting an answered question is refused with a message."""
    question = _answered(item, shopper, staff_user)
    page = logged_in_client.get(_url("shop-item-detail", item.pk))
    assert b"Delete question" not in page.content

    response = logged_in_client.post(_url("shop-question-delete", question.pk))

    assert response.status_code == 302
    assert any("cannot be deleted" in m for m in _messages(response))
    assert Question.objects.filter(pk=question.pk).exists()


def test_delete_unknown_question_is_404(logged_in_client):
    """Deleting an unknown question is a 404."""
    response = logged_in_client.post(_url("shop-question-delete", UNKNOWN_ID))

    assert response.status_code == 404


def test_anonymous_reads_but_cannot_ask(web_client, shopper, staff_user, item):
    """AC6: anonymous visitors read Q&A and get a login link instead of forms."""
    _answered(item, shopper, staff_user, "Is it durable?", "Very durable.")
    _ask(item, shopper, "Another open question")

    response = web_client.get(_url("shop-item-detail", item.pk))

    content = response.content.decode()
    assert "Is it durable?" in content
    assert "Very durable." in content
    assert "Log in to ask a question" in content
    assert f"{LOGIN_URL}?next=" in content
    assert "Post answer" not in content
    assert "Delete question" not in content
    assert 'name="text"' not in content


def test_anonymous_post_endpoints_redirect_to_login(web_client, shopper, item):
    """AC6: every POST endpoint and the my-questions page redirect anonymous users."""
    question = _ask(item, shopper)
    urls = [
        _url("shop-question-create", item.pk),
        _url("shop-question-answer", question.pk),
        _url("shop-question-delete", question.pk),
    ]

    for url in urls:
        response = web_client.post(url, {"text": TEXT})
        assert response.status_code == 302
        assert response["Location"].startswith(LOGIN_URL)
    response = web_client.get("/shop/questions/mine/")
    assert response.status_code == 302
    assert response["Location"].startswith(LOGIN_URL)
    assert Question.objects.count() == 1


def test_my_questions_lists_own_newest_first(logged_in_client, shopper, other_shopper, item):
    """AC7: own questions across items, newest first, with item link and status."""
    other_item = Item.objects.create(name="Saw", price=Decimal("5.00"))
    old = _ask(item, shopper, "Old question text")
    new = _ask(other_item, shopper, "New question text")
    _ask(item, other_shopper, "Not mine at all")
    Question.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))

    response = logged_in_client.get("/shop/questions/mine/")

    content = response.content.decode()
    assert response.status_code == 200
    assert content.index("New question text") < content.index("Old question text")
    assert "Not mine at all" not in content
    assert f'{_url("shop-item-detail", other_item.pk)}#question-{new.pk}' in content
    assert "Hammer" in content
    assert "Awaiting answer" in content


def test_my_questions_shows_answered_status(logged_in_client, shopper, staff_user, item):
    """AC7: an answered question shows the Answered badge."""
    _answered(item, shopper, staff_user)

    response = logged_in_client.get("/shop/questions/mine/")

    assert b"badge-answered" in response.content
    assert b"badge-awaiting" not in response.content


def test_my_questions_empty_state(logged_in_client):
    """AC7: the empty state text is shown."""
    response = logged_in_client.get("/shop/questions/mine/")

    assert b"You have not asked any questions yet" in response.content


def test_get_on_post_endpoints_is_405(logged_in_client, shopper, item):
    """AC8: GET on the three POST endpoints is 405 for a logged-in user."""
    question = _ask(item, shopper)
    urls = [
        _url("shop-question-create", item.pk),
        _url("shop-question-answer", question.pk),
        _url("shop-question-delete", question.pk),
    ]

    assert [logged_in_client.get(url).status_code for url in urls] == [405, 405, 405]


def test_post_endpoints_enforce_csrf(shopper, item):
    """AC8: POST without a CSRF token is rejected."""
    question = _ask(item, shopper)
    client = Client(enforce_csrf_checks=True)
    client.force_login(shopper)
    urls = [
        _url("shop-question-create", item.pk),
        _url("shop-question-answer", question.pk),
        _url("shop-question-delete", question.pk),
    ]

    assert [client.post(url, {"text": TEXT}).status_code for url in urls] == [403, 403, 403]
    assert Question.objects.count() == 1


def test_deleted_staff_answer_shows_staff(web_client, shopper, staff_user, item):
    """AC9: after the staff user is deleted the answer stays, shown as 'Answered by Staff'."""
    _answered(item, shopper, staff_user)
    staff_user.delete()

    response = web_client.get(_url("shop-item-detail", item.pk))

    assert b"Answered by Staff on" in response.content
    assert b"Yes, in blue." in response.content


def _item_page_queries(client, item):
    with CaptureQueriesContext(connection) as ctx:
        response = client.get(_url("shop-item-detail", item.pk))
    assert response.status_code == 200
    return len(ctx)


def test_item_page_query_count_is_constant(web_client, staff_client, shopper, staff_user, item):
    """AC10: the item page runs the same number of queries for 1 and 5 questions."""
    _ask(item, shopper, "The first question")
    anon_one = _item_page_queries(web_client, item)
    staff_one = _item_page_queries(staff_client, item)

    _answered(item, shopper, staff_user, "Second question", "Answer two")
    for n in range(3):
        _ask(item, shopper, f"Extra question {n} here")

    assert Question.objects.count() == 5
    assert _item_page_queries(web_client, item) == anon_one
    assert _item_page_queries(staff_client, item) == staff_one


def test_admin_pages_and_filters(shopper, staff_user, item):
    """AC11: Question is manageable in /admin: list, filters, search, change page."""
    question = _answered(item, shopper, staff_user)
    _ask(item, shopper, "Still open question")
    admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    client = Client()
    client.force_login(admin_user)

    assert client.get("/admin/catalog/question/").status_code == 200
    yes = client.get("/admin/catalog/question/?answered=yes")
    no = client.get("/admin/catalog/question/?answered=no")
    search = client.get("/admin/catalog/question/?q=Still+open")
    assert yes.context["cl"].result_count == 1
    assert no.context["cl"].result_count == 1
    assert search.context["cl"].result_count == 1
    assert client.get(f"/admin/catalog/question/{question.pk}/change/").status_code == 200


def test_admin_saving_answer_sets_answered_at(shopper, item):
    """AC11/A9: typing an answer in admin sets answered_at and answered_by; clearing resets."""
    question = _ask(item, shopper)
    admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    client = Client()
    client.force_login(admin_user)
    url = f"/admin/catalog/question/{question.pk}/change/"
    data = {
        "item": item.pk,
        "author": shopper.pk,
        "text": question.text,
        "answer": "Answered in admin",
        "answered_by": "",
    }

    response = client.post(url, data)

    assert response.status_code == 302
    question.refresh_from_db()
    assert question.answered_at is not None
    assert question.answered_by == admin_user

    data["answer"] = ""
    data["answered_by"] = admin_user.pk
    client.post(url, data)
    question.refresh_from_db()
    assert question.answered_at is None
    assert question.answered_by is None


def test_nav_shows_my_questions_only_when_logged_in(web_client, logged_in_client):
    """The nav shows 'My questions' for logged-in users only."""
    assert b"My questions" not in web_client.get("/shop/").content
    assert b"My questions" in logged_in_client.get("/shop/").content


def _make_questions(item, user, count):
    """Create `count` questions with increasing created_at; return them oldest first."""
    base = timezone.now() - timedelta(days=count)
    questions = []
    for n in range(count):
        question = _ask(item, user, f"Pagination question {n:03d}")
        Question.objects.filter(pk=question.pk).update(created_at=base + timedelta(minutes=n))
        questions.append(question)
    return questions


def test_answer_textarea_maxlength_comes_from_constant(staff_client, shopper, item):
    """CR-001: the staff answer textarea uses ANSWER_TEXT_MAX_LENGTH, not a literal."""
    _ask(item, shopper)

    response = staff_client.get(_url("shop-item-detail", item.pk))

    assert f'maxlength="{ANSWER_TEXT_MAX_LENGTH}"'.encode() in response.content


def test_item_page_paginates_questions(web_client, shopper, item):
    """CR-003: the item page shows the newest page, the total and a next-page link."""
    questions = _make_questions(item, shopper, QUESTIONS_PAGE_SIZE + 1)
    url = _url("shop-item-detail", item.pk)

    first = web_client.get(url).content.decode()
    second = web_client.get(url, {"questions_page": 2}).content.decode()

    assert questions[-1].text in first
    assert questions[0].text not in first
    assert "?questions_page=2#questions" in first
    assert f"{QUESTIONS_PAGE_SIZE + 1} questions" in first
    assert questions[0].text in second
    assert "?questions_page=1#questions" in second


def test_item_page_invalid_and_out_of_range_page(web_client, shopper, item):
    """CR-003: an invalid page shows page 1, an out-of-range page the last page."""
    questions = _make_questions(item, shopper, QUESTIONS_PAGE_SIZE + 1)
    url = _url("shop-item-detail", item.pk)

    invalid = web_client.get(url, {"questions_page": "abc"}).content.decode()
    beyond = web_client.get(url, {"questions_page": 99}).content.decode()

    assert questions[-1].text in invalid
    assert questions[0].text not in invalid
    assert questions[0].text in beyond


def test_item_page_query_count_is_constant_beyond_one_page(web_client, staff_client, shopper, item):
    """AC10/CR-003: the query count is the same for 1 and QUESTIONS_PAGE_SIZE + 2 questions."""
    _ask(item, shopper, "The first question")
    anon_one = _item_page_queries(web_client, item)
    staff_one = _item_page_queries(staff_client, item)

    _make_questions(item, shopper, QUESTIONS_PAGE_SIZE + 1)

    assert _item_page_queries(web_client, item) == anon_one
    assert _item_page_queries(staff_client, item) == staff_one


def test_my_questions_paginates(logged_in_client, shopper, item):
    """CR-003: My questions shows one page, the total and previous / next links."""
    questions = _make_questions(item, shopper, QUESTIONS_PAGE_SIZE + 1)

    first = logged_in_client.get("/shop/questions/mine/").content.decode()
    second = logged_in_client.get("/shop/questions/mine/", {"page": 2}).content.decode()

    assert questions[-1].text in first
    assert questions[0].text not in first
    assert "?page=2" in first
    assert f"{QUESTIONS_PAGE_SIZE + 1} total" in first
    assert questions[0].text in second
    assert "?page=1" in second


def _admin_post(question, item, shopper, **overrides):
    """Post the admin change form as a superuser; return (response, client)."""
    admin_user = User.objects.filter(email="admin@example.com").first()
    if admin_user is None:
        admin_user = User.objects.create_superuser("admin@example.com", "secret123")
    client = Client()
    client.force_login(admin_user)
    data = {
        "item": item.pk,
        "author": shopper.pk,
        "text": question.text,
        "answer": "",
        "answered_by": "",
    }
    data.update(overrides)
    url = f"/admin/catalog/question/{question.pk}/change/"
    return client.post(url, data)


def test_admin_rejects_too_long_answer(shopper, item):
    """CR-004: an answer over ANSWER_TEXT_MAX_LENGTH is rejected and nothing is saved."""
    question = _ask(item, shopper)

    response = _admin_post(question, item, shopper, answer="x" * (ANSWER_TEXT_MAX_LENGTH + 1))

    assert response.status_code == 200
    assert response.context["adminform"].form.errors["answer"]
    question.refresh_from_db()
    assert question.answer == ""
    assert question.answered_at is None


def test_admin_accepts_max_length_answer_and_blank_clears(shopper, item):
    """CR-004: max-length answer is saved; a whitespace-only answer clears it."""
    question = _ask(item, shopper)

    response = _admin_post(question, item, shopper, answer="x" * ANSWER_TEXT_MAX_LENGTH)
    question.refresh_from_db()
    assert response.status_code == 302
    assert question.answered_at is not None

    response = _admin_post(question, item, shopper, answer="   ")
    question.refresh_from_db()
    assert response.status_code == 302
    assert question.answer == ""
    assert question.answered_at is None


def test_admin_rejects_non_staff_answerer(shopper, other_shopper, item):
    """CR-004: a non-staff user cannot be chosen as answered_by."""
    question = _ask(item, shopper)

    response = _admin_post(
        question, item, shopper, answer="An answer", answered_by=other_shopper.pk
    )

    assert response.status_code == 200
    assert response.context["adminform"].form.errors["answered_by"]
    question.refresh_from_db()
    assert question.answer == ""
    assert question.answered_by is None


def test_admin_accepts_staff_answerer(shopper, staff_user, item):
    """CR-004: a staff user is accepted as answered_by."""
    question = _ask(item, shopper)

    response = _admin_post(question, item, shopper, answer="An answer", answered_by=staff_user.pk)

    assert response.status_code == 302
    question.refresh_from_db()
    assert question.answered_by == staff_user


def test_admin_short_text_truncates_at_constant(shopper, item):
    """CR-001: the admin preview is cut at QUESTION_ADMIN_PREVIEW_CHARS."""
    question = _ask(item, shopper, "q" * (QUESTION_ADMIN_PREVIEW_CHARS + 20))
    model_admin = QuestionAdmin(Question, admin_site=None)

    assert len(model_admin.short_text(question)) == QUESTION_ADMIN_PREVIEW_CHARS
