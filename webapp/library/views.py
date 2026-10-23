from datetime import date, datetime, timezone, timedelta
from collections.abc import Iterable
import logging
from typing import Any
import uuid

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Max, Prefetch
from django.shortcuts import render, get_object_or_404
from django.http import HttpRequest, HttpResponseRedirect, HttpResponse, JsonResponse, QueryDict
from django.urls import reverse
from django.core.paginator import Paginator
from django.forms.models import model_to_dict
from django.views.decorators.http import require_GET, require_http_methods
from django_htmx.middleware import HtmxDetails
from django_htmx.http import (
    HttpResponseClientRedirect,
    HttpResponseClientRefresh,
    trigger_client_event,
)
from django.utils.cache import get_conditional_response, patch_cache_control
from django.utils.http import http_date

from .models import Book, ImageData, sniff_image_content_type, List, ListAssignment, Review, Work
from .forms import NewBookForm, BookForm, ListForm, ReviewForm, WorkForm
from .services.book_embedder import embedded_values, refresh_embedding
from .services.book_events import get_book_events
from .services.book_images import refresh_cover
from .services.works_researcher import WorkCandidate
from .services.book_status import get_book_status
from .services.book_lifecycle import load_lifecycles
from .services.book_search import BookSearch, active_more_label, more_filters, quick_filters
from .services.library_stats import (
    get_completion_projection,
    get_library_summary,
    get_library_timeline,
    get_median_shelf_days,
    get_monthly_backlog_flow,
    get_monthly_pages_read,
    get_monthly_spend,
    get_projected_finish_history,
    get_yearly_purchase_stats,
    get_yearly_reading_stats,
)
from .services.book_creation import BookInfoNotFound, CreationOptions, create_book
from .services.semantic_recommender import SemanticRecommender
from .images.fetch import ImageRejected, prepare_scan_photo
from .services.works_researcher import find_works, scan_works
from .services import lists as list_service
from .services.notifications import NotificationWriter, NotificationReader


logger = logging.getLogger(__name__)


class HtmxHttpRequest(HttpRequest):
    htmx: HtmxDetails


@require_http_methods(["GET"])
def book_list(request: HtmxHttpRequest) -> HttpResponse:
    page_number = request.GET.get("page", 1)
    search_query = request.GET.get("search")

    books_list_query = Book.objects.search(search_query).with_cover().prefetch_related(
        Prefetch(
            "list_assignments",
            queryset=ListAssignment.objects.select_related("list").order_by("list__name"),
        )
    )
    page = Paginator(books_list_query, 51).get_page(page_number)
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


def book_get(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book.objects.with_cover().prefetch_related("reviews", "works"), pk=book_id)
    book_events = get_book_events(book)

    # Get recommendations for this book
    recommender = SemanticRecommender()
    recommendations = recommender.get_recommendations(book)

    works = list(book.works.all())
    works_read_pages = sum(w.number_of_pages or 0 for w in works if w.read)
    works_pages_percent = None
    if book.number_of_pages and any(w.number_of_pages for w in works):
        works_pages_percent = round(works_read_pages / book.number_of_pages * 100)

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


def book_edit(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)

    if request.method == "GET":
        return render(
            request,
            "library/book_edit.html",
            {
                "form": BookForm(initial=model_to_dict(book)),
                "book": book,
            },
        )

    book_form = BookForm(request.POST)
    if not book_form.is_valid():
        return render(
            request,
            "library/book_edit.html",
            {
                "form": book_form,
                "book": book,
            },
        )

    image_link_changed = (
        book_form.cleaned_data["image_link"] != book.image_link_failover
    )

    embedded_before = embedded_values(book)
    book.update_from_kwargs(**book_form.cleaned_data)
    book.save()
    if image_link_changed:
        refresh_cover(book)
    if embedded_values(book) != embedded_before:
        refresh_embedding(book)
    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


@require_http_methods(["GET", "POST"])
def book_new(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        notification_channel_id = uuid.uuid4().hex
        return render(request, "library/book_new.html", {
            "notification_channel_id": notification_channel_id,
            "form": NewBookForm(initial={"notification_channel_id": notification_channel_id}),
        })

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


# Covers are only shown inside the (login-protected) library, and book ids are
# sequential, so the image endpoints require login like every other view.
def _image_response(request: HttpRequest, book_id: int, field: str) -> HttpResponse:
    image = get_object_or_404(ImageData.objects.only(field, "updated_at"), book_id=book_id)
    stamp = int(image.updated_at.timestamp())
    etag = f'"{stamp}"'
    response = get_conditional_response(request, etag=etag, last_modified=stamp)
    if response is None:
        blob = bytes(getattr(image, field))
        response = HttpResponse(blob, content_type=sniff_image_content_type(blob))
    response["ETag"] = etag
    response["Last-Modified"] = http_date(stamp)
    if "v" in request.GET:
        # Versioned URL: the content behind it never changes.
        patch_cache_control(response, private=True, max_age=31536000, immutable=True)
    else:
        patch_cache_control(response, private=True, no_cache=True)
    return response


@require_GET
def serve_thumbnail(request: HttpRequest, book_id: int) -> HttpResponse:
    return _image_response(request, book_id, "thumbnail_image_blob")


@require_GET
def serve_cover(request: HttpRequest, book_id: int) -> HttpResponse:
    return _image_response(request, book_id, "original_image_blob")


@require_GET
def library_cost_graph(request: HttpRequest) -> HttpResponse:
    lifecycles = load_lifecycles()
    timeline = get_library_timeline(lifecycles)

    # The three timeline graphs show a rolling two-year window.
    cutoff = (datetime.today() - timedelta(days=2 * 365)).strftime("%Y-%m-%d")
    recent = lambda rows: [r for r in rows if r["date"] >= cutoff]

    # The remaining graphs start at a fixed year rather than a rolling window.
    start_year = 2022
    start_date = f"{start_year}-01-01"

    return render(
        request,
        "library/library_cost_graph.html",
        {
            "books_chart_data": recent(timeline.purchases),
            "unread_chart_data": recent(timeline.unread),
            "read_chart_data": recent(timeline.read),
            "monthly_spend_chart_data": [
                r for r in get_monthly_spend(lifecycles) if r["month"] >= cutoff
            ],
            "summary": get_library_summary(lifecycles),
            "yearly_chart_data": [
                r for r in get_yearly_reading_stats(lifecycles) if r["year"] >= start_year
            ],
            "yearly_purchase_chart_data": [
                r for r in get_yearly_purchase_stats(lifecycles) if r["year"] >= start_year
            ],
            "monthly_pages_chart_data": get_monthly_pages_read(start_year),
            "completion_projection": get_completion_projection(lifecycles=lifecycles),
            "median_shelf_days": get_median_shelf_days(lifecycles),
            "backlog_flow_chart_data": get_monthly_backlog_flow(start_year, lifecycles),
            "projected_finish_chart_data": [
                r for r in get_projected_finish_history(lifecycles=lifecycles) if r["date"] >= start_date
            ],
        },
    )


@require_http_methods(["GET", "POST"])
def review_save(request: HttpRequest, book_id: int, review_id: int | None = None) -> HttpResponse:
    """Add a review (no review_id) or edit one; re-render with errors if invalid."""
    book = get_object_or_404(Book, pk=book_id)
    editing = review_id is not None
    review = (
        get_object_or_404(Review, pk=review_id, book=book)
        if editing
        else Review(book=book)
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


@require_http_methods(["GET"])
def book_recommendations(request: HttpRequest, book_id: int) -> HttpResponse:
    """HTMX endpoint to load recommendations for a book."""
    book = get_object_or_404(Book, pk=book_id)
    recommender = SemanticRecommender()
    recommendations = recommender.get_recommendations(book)

    return render(
        request,
        "library/partials/book_recommendations.html",
        {
            "book": book,
            "recommendations": recommendations,
        },
    )


@require_http_methods(["POST"])
def generate_recommendations(request: HttpRequest, book_id: int) -> HttpResponse:
    """HTMX endpoint to generate new recommendations for a book."""
    book = get_object_or_404(Book, pk=book_id)
    recommender = SemanticRecommender()

    try:
        recommendations = recommender.generate_recommendations(book)
        logger.info(
            f"Generated {len(recommendations)} recommendations for {book.title}"
        )

        return render(
            request,
            "library/partials/book_recommendations.html",
            {
                "book": book,
                "recommendations": recommendations,
                "success_message": f"Generated {len(recommendations)} new recommendations",
            },
        )
    except Exception as e:
        logger.error(f"Failed to generate recommendations for book {book_id}: {e}")
        return render(
            request,
            "library/partials/book_recommendations.html",
            {
                "book": book,
                "recommendations": [],
                "error_message": "Failed to generate recommendations. Please try again.",
            },
        )


MAX_SCAN_PHOTOS = 6
MAX_SCAN_PHOTO_BYTES = 8 * 1024 * 1024


@require_http_methods(["GET"])
def works_manage(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book.objects.with_cover(), pk=book_id)
    works = book.works.all()

    return render(
        request,
        "library/works_manage.html",
        {
            "book": book,
            "works": works,
            "form": WorkForm(),
        },
    )


@require_http_methods(["POST"])
def work_add(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    work_form = WorkForm(request.POST)
    
    if work_form.is_valid():
        last_position = book.works.aggregate(last=Max("position"))["last"]
        work = Work(
            book=book,
            title=work_form.cleaned_data["title"],
            read=work_form.cleaned_data["read"],
            number_of_pages=work_form.cleaned_data["number_of_pages"],
            date_read=date.today() if work_form.cleaned_data["read"] else None,
            position=0 if last_position is None else last_position + 1,
        )
        work.save()
        
        # Return updated works list
        works = book.works.all()
        return render(
            request,
            "library/partials/works_list.html",
            {
                "book": book,
                "works": works,
                "form": WorkForm(),  # Fresh form
            },
        )
    
    # Return form with errors
    works = book.works.all()
    return render(
        request,
        "library/partials/works_list.html",
        {
            "book": book,
            "works": works,
            "form": work_form,
        },
    )


@require_http_methods(["DELETE"])
def work_delete(request: HttpRequest, book_id: int, work_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    work = get_object_or_404(Work, pk=work_id, book=book)
    work.delete()
    
    # Return updated works list
    works = book.works.all()
    return render(
        request,
        "library/partials/works_list.html",
        {
            "book": book,
            "works": works,
            "form": WorkForm(),  # Fresh form
        },
    )


@require_http_methods(["PATCH"])
def work_toggle_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    work.read = not work.read
    work.date_read = date.today() if work.read else None
    work.save()
    
    # Return updated work item
    return render(
        request,
        "library/partials/work_item.html",
        {
            "work": work,
            "allow_modify": True
        },
    )


@require_http_methods(["PATCH"])
def work_update_pages(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    raw = QueryDict(request.body).get("number_of_pages", "").strip()
    work.number_of_pages = int(raw) if raw.isdigit() and int(raw) > 0 else None
    work.save()

    return render(
        request,
        "library/partials/work_item.html",
        {"work": work, "allow_modify": True},
    )


@require_http_methods(["PATCH"])
def work_update_date_read(request: HttpRequest, work_id: int) -> HttpResponse:
    work = get_object_or_404(Work, pk=work_id)
    raw = QueryDict(request.body).get("date_read", "").strip()
    try:
        parsed = date.fromisoformat(raw) if raw else None
    except ValueError:
        return HttpResponse("Invalid date", status=400)
    work.date_read = parsed
    work.read = parsed is not None
    work.save()

    return render(
        request,
        "library/partials/work_item.html",
        {"work": work, "allow_modify": True},
    )


def _works_preview(request: HttpRequest, book: Book, candidates: list[WorkCandidate], error: str | None) -> HttpResponse:
    existing = dict(book.works.values_list("title", "number_of_pages"))
    existing = {title.lower(): pages for title, pages in existing.items()}

    return render(
        request,
        "library/partials/works_lookup_preview.html",
        {
            "book": book,
            "error": error,
            "candidates": [
                {
                    "title": c.title,
                    "number_of_pages": c.number_of_pages,
                    "exists": c.title.lower() in existing,
                    "changes": c.title.lower() not in existing
                    or (
                        c.number_of_pages is not None
                        and c.number_of_pages != existing[c.title.lower()]
                    ),
                }
                for c in candidates
            ],
        },
    )


@require_http_methods(["POST"])
def works_lookup(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    candidates, error = find_works(book)
    return _works_preview(request, book, candidates, error)


@require_http_methods(["POST"])
def works_scan(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    files = request.FILES.getlist("photos")
    error: str | None
    if not 1 <= len(files) <= MAX_SCAN_PHOTOS:
        error = f"Choose between 1 and {MAX_SCAN_PHOTOS} photos."
    elif any((f.size or 0) > MAX_SCAN_PHOTO_BYTES for f in files):
        error = "Only images up to 8 MB are supported."
    else:
        try:
            photos = [prepare_scan_photo(f.read()) for f in files]
        except ImageRejected:
            error = "Only images up to 8 MB are supported."
        else:
            candidates, error = scan_works(book, photos)
            return _works_preview(request, book, candidates, error)
    return _works_preview(request, book, [], error)


@require_http_methods(["POST"])
def works_import(request: HttpRequest, book_id: int) -> HttpResponse:
    book = get_object_or_404(Book, pk=book_id)
    titles = request.POST.getlist("title")
    pages = request.POST.getlist("pages")
    selected = set(request.POST.getlist("selected"))

    with transaction.atomic():
        saved = list(book.works.all())
        existing = {work.title.lower(): work for work in saved}
        in_order: dict[int, Work] = {}  # keyed by id(), insertion-ordered
        created: list[Work] = []
        updated: dict[int, Work] = {}
        for index, title in enumerate(titles):
            title = title.strip()
            if str(index) not in selected or not title:
                continue
            raw = pages[index].strip() if index < len(pages) else ""
            number_of_pages = int(raw) if raw.isdigit() and int(raw) > 0 else None
            work = existing.get(title.lower())
            if work:
                if number_of_pages is not None and work.number_of_pages != number_of_pages:
                    work.number_of_pages = number_of_pages
                    updated[id(work)] = work
            else:
                work = Work(book=book, title=title, number_of_pages=number_of_pages)
                existing[title.lower()] = work
                created.append(work)
            in_order.setdefault(id(work), work)

        # Saved works follow the order of the contents; the rest keep their order after them.
        rest = [w for w in saved if id(w) not in in_order]
        for position, work in enumerate([*in_order.values(), *rest]):
            if work.position != position:
                work.position = position
                if work.pk:
                    updated[id(work)] = work
        Work.objects.bulk_create(created)
        Work.objects.bulk_update(updated.values(), ["number_of_pages", "position"])

    return HttpResponseClientRedirect(reverse("library:works_manage", args=(book.pk,)))


@require_http_methods(["GET"])
def notifications(request: HttpRequest, stream_id: str) -> HttpResponse:
    reader = NotificationReader(stream_id=stream_id)
    notifications = reader.read()

    return render(
        request,
        "library/partials/notification_new_book_progress.html",
        {
            "notifications": notifications,
            "notification_channel_id": stream_id,
        },
    )

def _list_detail_context(list_: List, **extra: Any) -> dict[str, Any]:
    return {
        "list": list_,
        "assignments": list_service.assignments_with_other_lists(list_),
        "rename_form": extra.pop("rename_form", ListForm(initial={"name": list_.name})),
        **extra,
    }


def _render_list_books(request: HttpRequest, list_: List) -> HttpResponse:
    return render(
        request,
        "library/partials/list_books.html",
        _list_detail_context(list_),
    )


@require_http_methods(["GET"])
def list_index(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "library/lists.html",
        {
            "lists": list_service.lists_with_covers(),
            "form": ListForm(),
        },
    )


@require_http_methods(["POST"])
def list_create(request: HttpRequest) -> HttpResponse:
    form = ListForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "library/lists.html",
            {
                "lists": list_service.lists_with_covers(),
                "form": form,
            },
        )

    list_ = list_service.create_list(form.cleaned_data["name"])
    return HttpResponseRedirect(reverse("library:list_detail", args=(list_.pk,)))


@require_http_methods(["GET"])
def list_detail(request: HttpRequest, list_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    return render(request, "library/list_detail.html", _list_detail_context(list_))


@require_http_methods(["POST"])
def list_rename(request: HttpRequest, list_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    form = ListForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "library/list_detail.html",
            _list_detail_context(list_, rename_form=form),
        )

    list_.name = form.cleaned_data["name"]
    list_.save(update_fields=["name"])
    return HttpResponseRedirect(reverse("library:list_detail", args=(list_.pk,)))


@require_http_methods(["POST"])
def list_delete(request: HttpRequest, list_id: int) -> HttpResponse:
    # Books are untouched: only the list and its assignments are deleted.
    get_object_or_404(List, pk=list_id).delete()
    return HttpResponseClientRedirect(reverse("library:list_index"))


@require_http_methods(["POST"])
def list_add_books(request: HttpRequest, list_id: int | None = None) -> HttpResponse:
    """Add books to an existing list (from the URL or POST `list_id`), or to a
    new list when `new_list_name` is posted."""
    on_detail_page = list_id is not None
    if list_id is None and request.POST.get("list_id"):
        list_id = int(request.POST["list_id"])

    if list_id is not None:
        list_ = get_object_or_404(List, pk=list_id)
    else:
        form = ListForm({"name": request.POST.get("new_list_name", "")})
        if not form.is_valid():
            return HttpResponse("Enter a list name or pick a list.", status=400)
        list_ = list_service.create_list(form.cleaned_data["name"])

    requested = [int(i) for i in request.POST.getlist("book_ids") if i.isdigit()]
    existing = set(Book.objects.filter(pk__in=requested).values_list("pk", flat=True))
    book_ids = [i for i in dict.fromkeys(requested) if i in existing]
    added = list_service.add_books(list_, book_ids)

    if on_detail_page:
        return _render_list_books(request, list_)
    return render(
        request,
        "library/partials/list_add_result.html",
        {"list": list_, "added": added},
    )


@require_http_methods(["POST"])
def list_remove_book(request: HttpRequest, list_id: int, book_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    list_service.remove_book(list_, book_id)
    return _render_list_books(request, list_)


@require_http_methods(["POST"])
def book_add_to_list(request: HttpRequest, book_id: int) -> HttpResponse:
    """Add a book to an existing list (POST `list_id`) or to a new list
    (POST `new_list_name`) from the book page."""
    book = get_object_or_404(Book, pk=book_id)
    list_id = request.POST.get("list_id", "")
    if list_id:
        if not list_id.isdigit():
            return HttpResponse("Invalid list.", status=400)
        list_ = get_object_or_404(List, pk=int(list_id))
    else:
        form = ListForm({"name": request.POST.get("new_list_name", "")})
        if not form.is_valid():
            return HttpResponse("Enter a list name or pick a list.", status=400)
        list_ = list_service.create_list(form.cleaned_data["name"])

    list_service.add_books(list_, [book.pk])
    return HttpResponseClientRefresh()


@require_http_methods(["POST"])
def book_remove_from_list(request: HttpRequest, book_id: int, list_id: int) -> HttpResponse:
    """Remove a book from a list from the book page; refreshes the page so
    every place showing the book's lists updates."""
    list_ = get_object_or_404(List, pk=list_id)
    list_service.remove_book(list_, book_id)
    return HttpResponseClientRefresh()


@require_http_methods(["POST"])
def list_move_book(request: HttpRequest, list_id: int, book_id: int) -> HttpResponse:
    """Move a book next to a neighbour; expects exactly one of `before`/`after`."""
    list_ = get_object_or_404(List, pk=list_id)
    before, after = request.POST.get("before"), request.POST.get("after")
    try:
        list_service.move_book(
            list_,
            book_id,
            before_id=int(before) if before else None,
            after_id=int(after) if after else None,
        )
    except (ValueError, ListAssignment.DoesNotExist):
        return HttpResponse(status=400)
    return HttpResponse(status=204)


@require_http_methods(["GET"])
def list_book_search(request: HttpRequest, list_id: int) -> HttpResponse:
    list_ = get_object_or_404(List, pk=list_id)
    query = (request.GET.get("q") or "").strip()
    books: Iterable[Book] = []
    if query:
        in_list = list_.assignments.values_list("book_id", flat=True)
        books = Book.objects.search(query).exclude(pk__in=in_list)[:10]
    return render(
        request,
        "library/partials/list_search_results.html",
        {"list": list_, "books": books, "query": query},
    )
