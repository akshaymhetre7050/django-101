"""Question & answer business logic (DT-20): ask, answer, delete and list item questions."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Page, Paginator
from django.utils import timezone

from catalog.exceptions import (
    ANSWER_TEXT_ERROR,
    InvalidQuestionTextError,
    QuestionAlreadyAnsweredError,
    QuestionNotFoundError,
    QuestionNotOwnerError,
)
from catalog.models import (
    ANSWER_TEXT_MAX_LENGTH,
    QUESTION_TEXT_MAX_LENGTH,
    QUESTION_TEXT_MIN_LENGTH,
    Question,
)
from catalog.services import ItemService

# Questions per page on the item page and on My questions (DT-20, CR-003); same size as
# the shop item list.
QUESTIONS_PAGE_SIZE = 10


class QuestionService:
    """Service class for question and answer business logic (DT-20)."""

    @staticmethod
    def get_question(question_id: int) -> Question:
        """Return the question with this id. Raises QuestionNotFoundError when missing."""
        try:
            return Question.objects.get(pk=question_id)
        except Question.DoesNotExist as exc:
            raise QuestionNotFoundError() from exc

    @staticmethod
    def ask_question(item_id: int, user_id: int, text: str) -> Question:
        """Save a new unanswered question about an item and return it.

        The text is stripped before it is checked and saved. Raises ItemNotFoundError
        when the item does not exist and InvalidQuestionTextError when the text is not
        a str of QUESTION_TEXT_MIN_LENGTH..QUESTION_TEXT_MAX_LENGTH characters.
        """
        ItemService.get_by_id(item_id)
        text = QuestionService._clean_text(text, QUESTION_TEXT_MIN_LENGTH, QUESTION_TEXT_MAX_LENGTH)
        return Question.objects.create(item_id=item_id, author_id=user_id, text=text)

    @staticmethod
    def answer_question(question_id: int, staff_user_id: int, text: str) -> Question:
        """Store the staff answer on an unanswered question and return it.

        Raises django's PermissionDenied unless ``staff_user_id`` is a staff user,
        QuestionNotFoundError, InvalidQuestionTextError (detail ANSWER_TEXT_ERROR) when
        the stripped answer is empty or longer than ANSWER_TEXT_MAX_LENGTH, and
        QuestionAlreadyAnsweredError when the question already has an answer.
        """
        is_staff = get_user_model().objects.filter(pk=staff_user_id, is_staff=True).exists()
        if not is_staff:
            raise PermissionDenied("Only staff can answer questions")
        QuestionService.get_question(question_id)
        text = QuestionService._clean_text(text, 1, ANSWER_TEXT_MAX_LENGTH, ANSWER_TEXT_ERROR)
        # Conditional update: of two staff answering at once only the first one wins,
        # the second gets QuestionAlreadyAnsweredError instead of overwriting it.
        updated = Question.objects.filter(pk=question_id, answered_at__isnull=True).update(
            answer=text, answered_by_id=staff_user_id, answered_at=timezone.now()
        )
        if updated == 0:
            raise QuestionAlreadyAnsweredError()
        return QuestionService.get_question(question_id)

    @staticmethod
    def delete_question(question_id: int, user_id: int) -> None:
        """Delete an unanswered question that the user asked.

        Raises QuestionNotFoundError, QuestionNotOwnerError when another user asked it
        and QuestionAlreadyAnsweredError when it has an answer (also when it is answered
        between the check and the delete).
        """
        question = QuestionService.get_question(question_id)
        if question.author_id != user_id:
            raise QuestionNotOwnerError()
        if question.is_answered:
            raise QuestionAlreadyAnsweredError()
        # Conditional delete: a question answered after the check above is kept.
        deleted, _ = Question.objects.filter(
            pk=question_id, author_id=user_id, answered_at__isnull=True
        ).delete()
        if deleted == 0:
            if Question.objects.filter(pk=question_id).exists():
                raise QuestionAlreadyAnsweredError()
            raise QuestionNotFoundError()

    @staticmethod
    def list_for_item(item_id: int, page: int | str | None = 1) -> Page:
        """Return one page of the item's questions, newest first, with author and answerer
        loaded.

        A page holds at most QUESTIONS_PAGE_SIZE questions; an invalid or missing ``page``
        gives the first page and an out-of-range one the last. Runs two queries (count +
        page, ``select_related``), whatever the number of questions. Does not check that
        the item exists; callers load the item first.
        """
        # "-id" breaks ties between questions asked within the same timestamp.
        queryset = (
            Question.objects.filter(item_id=item_id)
            .select_related("author", "answered_by")
            .order_by("-created_at", "-id")
        )
        return Paginator(queryset, QUESTIONS_PAGE_SIZE).get_page(page)

    @staticmethod
    def list_for_user(user_id: int, page: int | str | None = 1) -> Page:
        """Return one page of the questions the user asked, newest first, with the item
        loaded.

        A page holds at most QUESTIONS_PAGE_SIZE questions; an invalid or missing ``page``
        gives the first page and an out-of-range one the last. Runs two queries (count +
        page, ``select_related("item")``), whatever the number of questions.
        """
        queryset = (
            Question.objects.filter(author_id=user_id)
            .select_related("item")
            .order_by("-created_at", "-id")
        )
        return Paginator(queryset, QUESTIONS_PAGE_SIZE).get_page(page)

    @staticmethod
    def _clean_text(
        text: object,
        min_length: int,
        max_length: int,
        detail: str | None = None,
    ) -> str:
        """Return the stripped text.

        Raises InvalidQuestionTextError (with ``detail``, or its default message when
        ``detail`` is None) unless ``text`` is a str whose stripped length is within
        ``min_length``..``max_length``.
        """
        if not isinstance(text, str):
            raise InvalidQuestionTextError(detail)
        cleaned = text.strip()
        if not min_length <= len(cleaned) <= max_length:
            raise InvalidQuestionTextError(detail)
        return cleaned
