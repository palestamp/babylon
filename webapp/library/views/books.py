import hashlib
import json
import logging
from typing import cast
from urllib.parse import urlencode

from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.db.models import Prefetch
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_GET, require_http_methods
from django_htmx.http import (
    HttpResponseClientRedirect,
    replace_url,
    trigger_client_event,
)

from ..access import ADD_BOOK, CHANGE_BOOK, DELETE_BOOK, person, reader
from ..forms import BookEditForm, NewBookForm
from ..models import Book, List, Review, Work
from ..services import suggestions, task_progress
from ..services.ai import ai_enabled
from ..services.book_embedder import embedded_values
from ..services.book_events import get_book_events
from ..services.book_listing import add_snippets, listing_queryset
from ..services.book_search import BookSearch, active_more_label, more_filters, quick_filters
from ..services.book_status import get_book_status
from ..services.book_updates import StaleBook, update_book
from ..services.deletion import REFUSAL, OthersDepend, delete_book
from ..services.isbn import books_with
from ..services.semantic_recommender import SemanticRecommender
from ..services.works import works_progress
from ..tasks import add_book
from ._helpers import HtmxHttpRequest

logger = logging.getLogger(__name__)

BOOKS_PER_PAGE = 51


@require_http_methods(["GET"])
def book_list(request: HtmxHttpRequest) -> HttpResponse:
    page_number = request.GET.get("page", 1)
    search_query = request.GET.get("search", "").strip()
    # htmx asks for a whole page when it restores one from history
    fragment = bool(request.htmx) and not request.htmx.history_restore_request

    own = reader(request.user)
    page = Paginator(listing_queryset(search_query, own), BOOKS_PER_PAGE).get_page(page_number)
    add_snippets(page.object_list, search_query)
    semantic_search = bool(BookSearch().semantic_terms(search_query))
    context = {
        "page": page,
        "total_count": page.paginator.count,
        "search_query": search_query,
        "semantic_search": semantic_search,
        "semantic_unavailable": semantic_search and not ai_enabled(),
    }
    first = page.number == 1
    if first or not fragment:
        more = more_filters(own)
        context["quick_filters"] = quick_filters(own)
        context["more_filters"] = more
        context["more_active"] = active_more_label(more, search_query)
        slug = BookSearch().ordering_list(search_query)
        if slug and own is not None:  # in the reader's own order: the way to the whole list, and out of the order
            context["ordered_list"] = List.objects.of(own).filter(slug=slug).first()
            context["shuffled"] = search_query.replace("#by:list", "#by:random")

    if fragment:
        context["new_search"] = (
            first  # the count and the filters change with the results; a further page adds only books
        )
        response = render(request, "library/partials/book_list.html", context)
        response = trigger_client_event(response, "partialListingLoaded", after="settle")
        if first:
            query = f"?{urlencode({'search': search_query})}" if search_query else ""
            response = replace_url(response, reverse("library:book_list") + query)
    else:
        context["search_help"] = BookSearch.__doc__
        context["lists"] = List.objects.of(own)
        response = render(request, "library/book_list.html", context)

    # one address answers with the page or with its results: Back must not find the results alone in the cache
    patch_vary_headers(response, ["HX-Request", "HX-History-Restore-Request"])
    return response


@require_GET
def book_suggestions(request: HttpRequest) -> HttpResponse:
    """For a search that found nothing: what may be it, written another way."""
    found = suggestions.for_search(reader(request.user), request.GET.get("search", ""))
    return render(request, "library/partials/search_suggestions.html", {"suggestions": found})


@require_GET
def book_get(request: HttpRequest, book_id: int) -> HttpResponse:
    own = reader(request.user)
    book = get_object_or_404(
        Book.objects.with_cover().prefetch_related(
            Prefetch("reviews", queryset=Review.objects.of(own)),
            Prefetch("works", queryset=Work.objects.with_reads(own)),
        ),
        pk=book_id,
    )
    book_events = get_book_events(book)  # the reader's reviews: prefetched above

    # Get recommendations for this book
    recommender = SemanticRecommender()
    recommendations = recommender.get_recommendations(book)

    works = list(book.works.all())
    works_read_pages, works_pages_percent = works_progress(book, works)

    return render(
        request,
        "library/book_detail.html",
        {
            "book": book,
            "works": works,
            "own_history": bool(book.reviews.all()) or any(work.read for work in works),  # type: ignore[attr-defined]
            "works_read_pages": works_read_pages,
            "works_pages_percent": works_pages_percent,
            "book_events": book_events,
            "status": get_book_status(book),
            "recommendations": recommendations,
            "lists": List.objects.of(own).filter(books=book),
            "available_lists": List.objects.of(own).exclude(books=book),
        },
    )


@require_http_methods(["DELETE"])
@permission_required(DELETE_BOOK, raise_exception=True)
def book_delete(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    try:
        delete_book(book, person(request).pk)
    except OthersDepend:
        return HttpResponse(REFUSAL, status=409, content_type="text/plain")
    return HttpResponseClientRedirect(reverse("library:book_list"))


@require_http_methods(["GET", "POST"])
@permission_required(CHANGE_BOOK, raise_exception=True)
def book_edit(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)

    if request.method == "GET":
        return _edit_page(request, book, BookEditForm.opened(book))

    image_link_before = book.image_link_failover
    embedded_before = embedded_values(book)
    book_form = BookEditForm(request.POST, instance=book)
    if not book_form.is_valid():
        return _edit_page(request, book, book_form)

    try:
        update_book(book_form, image_link_before=image_link_before, embedded_before=embedded_before)
    except StaleBook:
        book = get_object_or_404(Book, pk=book_id)  # the saved one: validation wrote the draft onto the other
        book_form, differing = BookEditForm.reconciled(book, request.POST)
        return _edit_page(request, book, book_form, differing=differing, status=409)
    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


def _edit_page(
    request: HttpRequest,
    book: Book,
    form: BookEditForm,
    *,
    differing: dict[str, str] | None = None,
    status: int = 200,
) -> HttpResponse:
    context = {
        "form": form,
        "book": book,
        "conflict": differing is not None,
        "fields": [
            (field, differing is not None and field.name in differing, (differing or {}).get(field.name, ""))
            for field in form.visible_fields()
        ],
    }
    return render(request, "library/book_edit.html", context, status=status)


@require_http_methods(["GET", "POST"])
@permission_required(ADD_BOOK, raise_exception=True)
def book_new(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        return render(request, "library/book_new.html", {"form": _draft(request) or NewBookForm()})

    form = NewBookForm(request.POST)
    if not form.is_valid():
        form.focus_first_error()
        return render(request, "library/book_new.html", {"form": form})

    user = cast(User, request.user)
    submitted = {name: request.POST[name] for name in form.fields if name in request.POST}
    key = _submission_key(user, submitted)
    if key and task_progress.started(user, key):  # a double tap, or Back and submit again
        return HttpResponseRedirect(reverse("library:task_detail", args=(key,)))

    if not form.cleaned_data["another_copy"] and (copies := books_with(form.cleaned_data["isbn"])):
        return render(request, "library/book_new.html", {"form": form, "copies": copies})
    if not form.cleaned_data["another_copy"]:
        author, title = form.cleaned_data["author"], form.cleaned_data["title"]
        if found := suggestions.for_title(reader(user), author, title):
            return render(request, "library/book_new.html", {"form": form, "suggestions": found})

    progress = task_progress.start(user, add_book, submitted, reader(user), key=key)
    return HttpResponseRedirect(reverse("library:task_detail", args=(progress.pk,)))


def _submission_key(user: User, submitted: dict[str, str]) -> str | None:
    """The progress id of this form as filled in: changed fields are another submission."""
    if not submitted.get("submission"):
        return None
    return hashlib.sha256(json.dumps([user.pk, submitted], sort_keys=True).encode()).hexdigest()[:32]


def _draft(request: HttpRequest) -> NewBookForm | None:
    """The form as it was posted for a task of this person's that failed (`?draft=<progress id>`)."""
    state = task_progress.state_of(request.GET.get("draft", ""), request.user)
    if state is None or not state.error or state.progress.book_id is not None:
        return None
    return NewBookForm(state.result.args[1])


@require_http_methods(["GET"])
def book_recommendations(request: HttpRequest, book_id: int) -> HttpResponse:
    """HTMX endpoint to load recommendations for a book."""
    book = get_object_or_404(Book, pk=book_id)
    recommender = SemanticRecommender()
    recommendations = recommender.get_recommendations(book)

    return render(
        request,
        "library/partials/book_recommendations.html",
        {"book": book, "recommendations": recommendations},
    )


@require_http_methods(["POST"])
@permission_required(CHANGE_BOOK, raise_exception=True)
def generate_recommendations(request: HttpRequest, book_id: int) -> HttpResponse:
    """HTMX endpoint to generate new recommendations for a book."""
    book = get_object_or_404(Book, pk=book_id)
    recommender = SemanticRecommender()

    context: dict[str, object] = {"book": book}
    try:
        recommendations = recommender.generate_recommendations(book)
    except DatabaseError:
        logger.exception("Failed to generate recommendations for book %s", book_id)
        context |= {
            "recommendations": [],
            "error_message": "Failed to generate recommendations. Please try again.",
        }
    else:
        context |= {
            "recommendations": recommendations,
            "success_message": f"Generated {len(recommendations)} new recommendations",
        }
    return render(request, "library/partials/book_recommendations.html", context)
