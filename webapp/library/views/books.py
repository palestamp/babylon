import logging
import uuid

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods
from django_htmx.http import (
    HttpResponseClientRedirect,
    trigger_client_event,
)

from ..forms import BookForm, NewBookForm
from ..models import Book, List
from ..services.book_creation import BookInfoNotFound, CreationOptions, create_book
from ..services.book_embedder import embedded_values
from ..services.book_events import get_book_events
from ..services.book_listing import listing_queryset
from ..services.book_search import BookSearch, active_more_label, more_filters, quick_filters
from ..services.book_status import get_book_status
from ..services.book_updates import update_book
from ..services.notifications import NotificationWriter
from ..services.semantic_recommender import SemanticRecommender
from ..services.works import works_progress
from ._helpers import HtmxHttpRequest

logger = logging.getLogger(__name__)

BOOKS_PER_PAGE = 51


@require_http_methods(["GET"])
def book_list(request: HtmxHttpRequest) -> HttpResponse:
    page_number = request.GET.get("page", 1)
    search_query = request.GET.get("search")

    page = Paginator(listing_queryset(search_query), BOOKS_PER_PAGE).get_page(page_number)
    more = more_filters()
    context = {
        "page": page,
        "total_count": page.paginator.count,
        "search_query": search_query,
        "search_help": BookSearch.__doc__,
        "quick_filters": quick_filters(),
        "more_filters": more,
        "more_active": active_more_label(more, search_query),
    }

    if request.htmx:
        context["count_oob"] = page.number == 1
        response = render(request, "library/partials/book_list.html", context)
        response = trigger_client_event(response, "partialListingLoaded", after="swap")
    else:
        context["lists"] = List.objects.all()
        response = render(request, "library/book_list.html", context)

    return response


@require_GET
def book_get(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book.objects.with_cover().prefetch_related("reviews", "works"), pk=book_id)
    book_events = get_book_events(book)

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
            "works_read_pages": works_read_pages,
            "works_pages_percent": works_pages_percent,
            "book_events": book_events,
            "status": get_book_status(book),
            "recommendations": recommendations,
            "lists": List.objects.filter(books=book),
            "available_lists": List.objects.exclude(books=book),
        },
    )


@require_http_methods(["DELETE"])
def book_delete(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    book.delete()
    return HttpResponseClientRedirect(reverse("library:book_list"))


@require_http_methods(["GET", "POST"])
def book_edit(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)

    if request.method == "GET":
        return render(request, "library/book_edit.html", {"form": BookForm(instance=book), "book": book})

    image_link_before = book.image_link_failover
    embedded_before = embedded_values(book)
    book_form = BookForm(request.POST, instance=book)
    if not book_form.is_valid():
        return render(request, "library/book_edit.html", {"form": book_form, "book": book})

    update_book(book_form, image_link_before=image_link_before, embedded_before=embedded_before)
    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


@require_http_methods(["GET", "POST"])
def book_new(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        notification_channel_id = uuid.uuid4().hex
        return render(
            request,
            "library/book_new.html",
            {
                "notification_channel_id": notification_channel_id,
                "form": NewBookForm(initial={"notification_channel_id": notification_channel_id}),
            },
        )

    form = NewBookForm(request.POST)
    channel_id = form.data.get("notification_channel_id") or uuid.uuid4().hex
    context = {"form": form, "notification_channel_id": channel_id}
    if not form.is_valid():
        return render(request, "library/book_new.html", context)

    options = CreationOptions(
        collect_missing_attributes=bool(form.can_collect_missing_attributes()),
        improve_description=form.can_improve_description(),
        collect_works=form.can_collect_works(),
    )
    with NotificationWriter(stream_id=channel_id) as notifications:
        try:
            result = create_book(form.cleaned_data, options, notifications)
        except BookInfoNotFound as e:
            return render(request, "library/book_new.html", {**context, "scraper_error": str(e)})
    for warning in result.warnings:
        messages.warning(request, warning)
    return HttpResponseRedirect(reverse("library:book_detail", args=(result.book.pk,)))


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
