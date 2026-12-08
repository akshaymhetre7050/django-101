"""Shop question & answer views (DT-20): ask, answer, delete and list questions."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import TemplateView, View

from catalog.exceptions import (
    ANSWER_TEXT_ERROR,
    InvalidQuestionTextError,
    QuestionAlreadyAnsweredError,
    QuestionNotFoundError,
    QuestionNotOwnerError,
)
from catalog.forms import AnswerForm, QuestionForm
from catalog.models import Question
from catalog.question_services import QuestionService
from catalog.web_views import ItemDetailView

# Characters of the question text shown in the My questions table (DT-20).
MY_QUESTIONS_PREVIEW_CHARS = 80


def _item_url(item_id: int, anchor: str) -> str:
    """Return the shop item page URL with an ``#anchor``."""
    return f"{reverse('shop-item-detail', kwargs={'pk': item_id})}#{anchor}"


class QuestionActionMixin:
    """Shared helpers for the POST-only answer / delete question views (DT-20)."""

    def _get_question(self, pk: int) -> Question:
        """Return the question in the URL. Raises Http404 when it does not exist."""
        try:
            return QuestionService.get_question(pk)
        except QuestionNotFoundError as exc:
            raise Http404("Question not found") from exc

    def _redirect_to_item(self, question: Question, anchor: str) -> HttpResponse:
        """Redirect to the question's item page at the given anchor."""
        return redirect(_item_url(question.item_id, anchor))


class QuestionCreateView(LoginRequiredMixin, ItemDetailView):
    """POST a new question about an item; re-renders the item page when invalid (DT-20)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Save the question, or re-render the item page with the form errors.

        Raises Http404 for an unknown item (via ``get_object``).
        """
        self.object = self.get_object()
        form = QuestionForm(request.POST)
        if form.is_valid():
            try:
                QuestionService.ask_question(
                    self.object.pk, request.user.pk, form.cleaned_data["text"]
                )
            except InvalidQuestionTextError as exc:
                form.add_error("text", str(exc.detail))
            else:
                messages.success(request, "Your question was posted. Staff will answer it soon.")
                return redirect(_item_url(self.object.pk, "questions"))
        return self.render_to_response(self.get_context_data(question_form=form))


class QuestionAnswerView(LoginRequiredMixin, QuestionActionMixin, View):
    """POST a staff answer to a question (DT-20)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Store the staff answer and redirect back to the item page.

        Non-staff users get 403 before any lookup; an unknown question is 404. An
        invalid or duplicate answer is shown as an error message, not an error page.
        """
        if not request.user.is_staff:
            raise PermissionDenied("Only staff can answer questions")
        question = self._get_question(kwargs["pk"])
        form = AnswerForm(request.POST)
        if not form.is_valid():
            messages.error(request, ANSWER_TEXT_ERROR)
            return self._redirect_to_item(question, f"question-{question.pk}")
        try:
            QuestionService.answer_question(question.pk, request.user.pk, form.cleaned_data["text"])
        except QuestionAlreadyAnsweredError:
            messages.error(request, "This question has already been answered.")
        except InvalidQuestionTextError as exc:
            messages.error(request, str(exc.detail))
        else:
            messages.success(request, "Your answer was posted.")
        return self._redirect_to_item(question, f"question-{question.pk}")


class QuestionDeleteView(LoginRequiredMixin, QuestionActionMixin, View):
    """POST deletion of the logged-in user's own unanswered question (DT-20)."""

    http_method_names = ["post"]
    login_url = reverse_lazy("shop-login")

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        """Delete the question and redirect back to the item page.

        Another user's question is 403; an answered question is refused with an error
        message; an unknown question (or one deleted meanwhile) is 404.
        """
        question = self._get_question(kwargs["pk"])
        try:
            QuestionService.delete_question(question.pk, request.user.pk)
        except QuestionNotOwnerError as exc:
            raise PermissionDenied("You can only delete your own question") from exc
        except QuestionAlreadyAnsweredError:
            messages.error(request, "Answered questions cannot be deleted.")
        except QuestionNotFoundError as exc:
            raise Http404("Question not found") from exc
        else:
            messages.success(request, "Your question was deleted.")
        return self._redirect_to_item(question, "questions")


class MyQuestionsView(LoginRequiredMixin, TemplateView):
    """The logged-in user's questions across all items, newest first, one page at a time
    via ``?page=`` (DT-20)."""

    template_name = "catalog/my_questions.html"
    login_url = reverse_lazy("shop-login")

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        """Add ``questions`` (one page of the current user's questions) and
        ``question_preview_chars``."""
        context = super().get_context_data(**kwargs)
        context["questions"] = QuestionService.list_for_user(
            self.request.user.pk, self.request.GET.get("page")
        )
        context["question_preview_chars"] = MY_QUESTIONS_PREVIEW_CHARS
        return context
