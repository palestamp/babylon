import logging

from django.contrib.auth.decorators import permission_required
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST
from django_htmx.http import HttpResponseClientRedirect

from ..access import KEEP_READING, person
from ..forms import NewReviewForm, ReviewForm
from ..models import Book, Review
from ..services.reviews import log_read
from ._helpers import parse_iso_date

logger = logging.getLogger(__name__)


@require_http_methods(["GET", "POST"])
@permission_required(KEEP_READING, raise_exception=True)
def review_add(request: HttpRequest, book_id: int) -> HttpResponse:
    """Log that you finished a book: the date is enough, a rating and notes are optional."""
    book = get_object_or_404(Book, pk=book_id)
    me = person(request)
    try:  # "finish the book" proposes the day its last work was read
        finished = parse_iso_date(request.GET.get("date_read"))
    except ValueError:
        finished = None
    form = NewReviewForm(
        request.POST if request.method == "POST" else None,
        instance=Review(book=book, user=me),
        initial={"date_read": finished},
    )
    if form.is_bound and form.is_valid():
        log_read(form.save(commit=False), form.cleaned_data["submission"])
        return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))
    again = Review.objects.of(me).filter(book=book).exists()
    return _form_page(request, book, form, "Log a reread" if again else "Log a read", "log it")


@require_http_methods(["GET", "POST"])
@permission_required(KEEP_READING, raise_exception=True)
def review_edit(request: HttpRequest, book_id: int, review_id: int) -> HttpResponse:
    """Correct one of your reads."""
    review = _own_review(request, book_id, review_id)
    form = ReviewForm(request.POST if request.method == "POST" else None, instance=review)
    if form.is_bound and form.is_valid():
        form.save()
        return HttpResponseRedirect(reverse("library:book_detail", args=(book_id,)))
    return _form_page(request, review.book, form, "Edit this read", "save")


@require_POST
@permission_required(KEEP_READING, raise_exception=True)
def review_delete(request: HttpRequest, book_id: int, review_id: int) -> HttpResponse:
    """Remove one of your reads, with its rating and notes: totals and the budget are recomputed from what is left."""
    _own_review(request, book_id, review_id).delete()
    return HttpResponseClientRedirect(reverse("library:book_detail", args=(book_id,)))


def _own_review(request: HttpRequest, book_id: int, review_id: int) -> Review:
    return get_object_or_404(Review.objects.of(person(request)).select_related("book"), pk=review_id, book=book_id)


def _form_page(request: HttpRequest, book: Book, form: ReviewForm, title: str, submit_text: str) -> HttpResponse:
    context = {"form": form, "book": book, "page_title": title, "submit_text": submit_text}
    return render(request, "library/review_form.html", context, status=422 if form.is_bound else 200)
