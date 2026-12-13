import logging

from django.contrib.auth.decorators import permission_required
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from ..access import KEEP_READING, person
from ..forms import ReviewForm
from ..models import Book, Review

logger = logging.getLogger(__name__)


@require_http_methods(["GET", "POST"])
@permission_required(KEEP_READING, raise_exception=True)
def review_save(request: HttpRequest, book_id: int, review_id: int | None = None) -> HttpResponse:
    """Add one of your reviews (no review_id) or edit one; re-render with errors if invalid."""
    book = get_object_or_404(Book, pk=book_id)
    editing = review_id is not None
    me = person(request)
    review = (
        get_object_or_404(Review.objects.of(me), pk=review_id, book=book) if editing else Review(book=book, user=me)
    )
    posted = request.method == "POST"
    form = ReviewForm(request.POST if posted else None, instance=review)
    if posted and form.is_valid():
        form.save()
        return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))

    return render(
        request,
        "library/review_form.html",
        {
            "form": form,
            "book": book,
            "page_title": "Edit Review" if editing else "Add Review",
            "form_action": (
                reverse("library:review_edit", args=(book.pk, review_id))
                if editing
                else reverse("library:review_add", args=(book.pk,))
            ),
            "submit_text": "Update Review" if editing else "Add Review",
        },
        status=422 if posted else 200,
    )
