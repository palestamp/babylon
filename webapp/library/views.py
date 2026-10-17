from datetime import date, datetime, timezone, timedelta
import logging
import uuid
import random

from django.db.models import Count, Prefetch
from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect, HttpResponse, JsonResponse, QueryDict
from django.urls import reverse
from django.core.paginator import Paginator
from django.forms.models import model_to_dict
from django.views.decorators.http import require_GET, require_http_methods
from django_htmx.http import (
    HttpResponseClientRedirect,
    HttpResponseClientRefresh,
    trigger_client_event,
)
from django.contrib.auth.decorators import login_not_required
from django.views.decorators.cache import cache_control
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Book, ImageData, List, ListAssignment, Review, Work
from .forms import NewBookForm, BookForm, ListForm, ReviewForm, WorkForm
from .populate import BookInfoProvider
from .services.book_events import get_book_events
from .services.book_search import BookSearch
from .services.library_stats import (
    get_completion_projection,
    get_library_summary,
    get_median_shelf_days,
    get_monthly_backlog_flow,
    get_projected_finish_history,
    get_yearly_purchase_stats,
    get_yearly_reading_stats,
)
from .services.description_improver import DescriptionImprover
from .services.semantic_recommender import SemanticRecommender
from .services.book_events import BookPurchaseEvent, BookReadEvent, BookSoldEvent
from .services.works_researcher import find_works
from .services import lists as list_service
from .services.notifications import NotificationWriter, NotificationReader
from .serializers import BookSerializer


logger = logging.getLogger(__name__)


@require_http_methods(["GET"])
def book_list(request):
    page_number = request.GET.get("page", 1)
    search_query = request.GET.get("search")

    books_list_query = Book.objects.search(search_query).prefetch_related(
        Prefetch(
            "list_assignments",
            queryset=ListAssignment.objects.select_related("list").order_by("list__name"),
        )
    )
    context = {
        "page": Paginator(books_list_query, 51).get_page(page_number),
        "search_query": search_query,
        "search_help": BookSearch.__doc__,
    }

    if request.htmx:
        response = render(request, "library/partials/book_list.html", context)
        response = trigger_client_event(response, "partialListingLoaded", after="swap")
    else:
        context["lists"] = List.objects.all()
        response = render(request, "library/book_list.html", context)

    return response


def book_get(request, book_id):
    book = get_object_or_404(Book.objects.prefetch_related("reviews", "works"), pk=book_id)
    book_events = get_book_events(book)

    # Get recommendations for this book
    recommender = SemanticRecommender()
    recommendations = recommender.get_recommendations(book)
    highlight_work_id = request.GET.get("highlight_work_id")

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
            "highlight_work_id": int(highlight_work_id) if highlight_work_id else None,
            "book_events": book_events,
            "recommendations": recommendations,
            "lists": List.objects.filter(books=book),
            "available_lists": List.objects.exclude(books=book),
        },
    )


def book_delete(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    book.delete()
    return HttpResponseClientRedirect(reverse("library:book_list"))


def book_edit(request, book_id):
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

    # TODO: I do not like this, maybe change to setattr?
    book.__dict__.update(book_form.cleaned_data)
    book.save(image_link_changed=image_link_changed)
    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


def book_new(request):
    if request.method == "GET":
        notification_channel_id = uuid.uuid4().hex
        return render(request, "library/book_new.html", {
            "notification_channel_id": notification_channel_id,
            "form": NewBookForm(
                initial={
                    "notification_channel_id": notification_channel_id
                }
            )
        })

    book_form = NewBookForm(request.POST)
    if not book_form.is_valid():
        return render(request, "library/book_new.html", {"form": book_form})

    clean_data = book_form.cleaned_data
    notification_channel_id =  book_form.cleaned_data["notification_channel_id"]
    with NotificationWriter(stream_id=notification_channel_id) as notifications:
        if book_form.can_collect_missing_attributes():
            logger.info("collecting missing book attributes from external providers")
            book_enrichment_info = BookInfoProvider(notifications).get_book_info(
                isbn=book_form.cleaned_data["isbn"],
                goodreads_id=book_form.cleaned_data.get("goodreads_id"),
            )

            if not book_enrichment_info:
                return render(
                    request,
                    "library/book_new.html",
                    {"scraper_error": "failed to scrape book info"},
                )

            non_empty_form_data = {k: v for k, v in book_form.cleaned_data.items() if v}
            clean_data.update(book_enrichment_info.as_dict() | non_empty_form_data)

        book = Book.from_kwargs(**clean_data)
        improver = None
        if book_form.can_improve_description():
            notifications.write("Improving description...")
            improver = DescriptionImprover()
            book = improver.improve_description(book)
        
        book.save()

        if improver and book.author and book.title:
            for list_ in improver.suggest_lists(book.title, book.author):
                list_service.add_books(list_, [book.pk])
        
        if book_form.can_collect_works():
            notifications.write("Looking up works...")
            candidates, _error = find_works(book)
            for candidate in candidates:
                book.works.create(
                    title=candidate.title, number_of_pages=candidate.number_of_pages
                )

        return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


@require_GET
@login_not_required
@cache_control(max_age=100000)
def serve_thumbnail(request, book_id):
    image = ImageData.objects.get(book_id=book_id)
    return HttpResponse(image.thumbnail_image_blob, content_type="image/jpeg")


@require_GET
@login_not_required
@cache_control(max_age=100000)
def serve_cover(request, book_id):
    image = ImageData.objects.get(book_id=book_id)
    return HttpResponse(image.original_image_blob, content_type="image/jpeg")


@require_GET
def library_cost_graph(request):
    purchased_books = (
        Book.objects.filter(purchase_date__isnull=False, purchase_price__isnull=False)
        .prefetch_related("reviews")
        .order_by("purchase_date")
    )

    book_events = []
    for book in purchased_books:
        book_events.extend(get_book_events(book))

    # Same-day order: purchase, then read, then sale - a book read and sold on
    # the same day still counts as read.
    order = {BookPurchaseEvent: 0, BookReadEvent: 1, BookSoldEvent: 2}
    book_events.sort(key=lambda event: (event.ts, order[type(event)]))

    unread_count = 0
    unread_row = []
    read_count = 0
    read_row = []
    purchase_count = 0
    total_cost = 0
    purchase_row = []
    # Books that have left the unread pile, by being read or sold.
    resolved: set[int] = set()
    for event in book_events:
        date = event.ts.strftime("%Y-%m-%d")
        if isinstance(event, BookPurchaseEvent):
            purchase_count += 1
            total_cost += event.purchase_price / 100.0
            purchase_row.append(
                {"date": date, "count": purchase_count, "total_cost": total_cost}
            )
            unread_count += 1
            unread_row.append({"date": date, "count": unread_count})
        elif isinstance(event, BookReadEvent):
            read_count += 1
            read_row.append({"date": date, "count": read_count})

            if event.book_id not in resolved:
                resolved.add(event.book_id)
                unread_count -= 1
                unread_row.append({"date": date, "count": unread_count})
        elif isinstance(event, BookSoldEvent):
            # The graph tracks what is currently owned.
            purchase_count -= 1
            total_cost -= (event.purchase_price or 0) / 100.0
            purchase_row.append(
                {"date": date, "count": purchase_count, "total_cost": total_cost}
            )
            if event.book_id not in resolved:
                resolved.add(event.book_id)
                unread_count -= 1
                unread_row.append({"date": date, "count": unread_count})

    earliest_date = datetime.today() - timedelta(days=2 * 365)
    after = lambda l: l["date"] >= earliest_date.strftime("%Y-%m-%d")

    # The remaining graphs start at a fixed year rather than a rolling window.
    start_year = 2022
    start_date = f"{start_year}-01-01"

    return render(
        request,
        "library/library_cost_graph.html",
        {
            "books_chart_data": list(filter(after, purchase_row)),
            "unread_chart_data": list(filter(after, unread_row)),
            "read_chart_data": list(filter(after, read_row)),
            "summary": get_library_summary(),
            "yearly_chart_data": [
                r for r in get_yearly_reading_stats() if r["year"] >= start_year
            ],
            "yearly_purchase_chart_data": [
                r for r in get_yearly_purchase_stats() if r["year"] >= start_year
            ],
            "completion_projection": get_completion_projection(),
            "median_shelf_days": get_median_shelf_days(),
            "backlog_flow_chart_data": get_monthly_backlog_flow(start_year),
            "projected_finish_chart_data": [
                r for r in get_projected_finish_history() if r["date"] >= start_date
            ],
        },
    )


@require_http_methods(["GET", "POST"])
def review_add(request, book_id):
    book = get_object_or_404(Book, pk=book_id)

    if request.method == "GET":
        return render(
            request,
            "library/review_form.html",
            {
                "form": ReviewForm(),
                "book": book,
                "page_title": "Add Review",
                "form_action": reverse("library:review_add", args=(book.pk,)),
                "submit_text": "Add Review",
            },
        )

    review_form = ReviewForm(request.POST)
    if review_form.is_valid():
        review = Review(
            book=book,
            date_read=review_form.cleaned_data["date_read"],
            rating=review_form.cleaned_data["rating"],
            review=review_form.cleaned_data["review"],
        )
        review.save()

    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


@require_http_methods(["GET", "POST"])
def review_edit(request, book_id, review_id):
    book = get_object_or_404(Book, pk=book_id)
    review = get_object_or_404(Review, pk=review_id, book=book)

    if request.method == "GET":
        initial_data = {
            "date_read": review.date_read,
            "rating": review.rating,
            "review": review.review,
        }
        return render(
            request,
            "library/review_form.html",
            {
                "form": ReviewForm(initial=initial_data),
                "book": book,
                "page_title": "Edit Review",
                "form_action": reverse(
                    "library:review_edit", args=(book.pk, review.pk)
                ),
                "submit_text": "Update Review",
            },
        )

    review_form = ReviewForm(request.POST)
    if review_form.is_valid():
        review.date_read = review_form.cleaned_data["date_read"]
        review.rating = review_form.cleaned_data["rating"]
        review.review = review_form.cleaned_data["review"]
        review.save()

    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


@require_http_methods(["GET"])
def book_recommendations(request, book_id):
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
def generate_recommendations(request, book_id):
    """HTMX endpoint to generate new recommendations for a book."""
    book = get_object_or_404(Book, pk=book_id)
    recommender = SemanticRecommender()

    try:
        recommendations = recommender.generate_recommendations(book, force_refresh=True)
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


@require_http_methods(["GET"])
def works_manage(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    works = book.works.all().order_by("id")
    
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
def work_add(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    work_form = WorkForm(request.POST)
    
    if work_form.is_valid():
        work = Work(
            book=book,
            title=work_form.cleaned_data["title"],
            read=work_form.cleaned_data["read"],
            number_of_pages=work_form.cleaned_data["number_of_pages"],
            date_read=date.today() if work_form.cleaned_data["read"] else None,
        )
        work.save()
        
        # Return updated works list
        works = book.works.all().order_by("id")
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
    works = book.works.all().order_by("id")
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
def work_delete(request, book_id, work_id):
    book = get_object_or_404(Book, pk=book_id)
    work = get_object_or_404(Work, pk=work_id, book=book)
    work.delete()
    
    # Return updated works list
    works = book.works.all().order_by("id")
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
def work_toggle_read(request, work_id):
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
def work_update_pages(request, work_id):
    work = get_object_or_404(Work, pk=work_id)
    raw = QueryDict(request.body).get("number_of_pages", "").strip()
    work.number_of_pages = int(raw) if raw.isdigit() and int(raw) > 0 else None
    work.save()

    return render(
        request,
        "library/partials/work_item.html",
        {"work": work, "allow_modify": True},
    )


@require_http_methods(["POST"])
def works_lookup(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    candidates, error = find_works(book)
    existing = {title.lower() for title in book.works.values_list("title", flat=True)}

    return render(
        request,
        "library/partials/works_lookup_preview.html",
        {
            "book": book,
            "error": error,
            "candidates": [
                {"title": c.title, "number_of_pages": c.number_of_pages,
                 "exists": c.title.lower() in existing}
                for c in candidates
            ],
        },
    )


@require_http_methods(["POST"])
def works_import(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    existing = {title.lower() for title in book.works.values_list("title", flat=True)}

    titles = request.POST.getlist("title")
    pages = request.POST.getlist("pages")
    selected = set(request.POST.getlist("selected"))
    for index, title in enumerate(titles):
        title = title.strip()
        if str(index) not in selected or not title or title.lower() in existing:
            continue
        raw = pages[index].strip() if index < len(pages) else ""
        book.works.create(
            title=title,
            number_of_pages=int(raw) if raw.isdigit() and int(raw) > 0 else None,
        )
        existing.add(title.lower())

    return HttpResponseClientRedirect(reverse("library:book_detail", args=(book.pk,)))


@require_http_methods(["GET"])
def widgets(request):
    """Display the widgets dashboard page."""
    return render(request, "library/widgets.html")


@require_http_methods(["GET"])
def random_book(request):
    """Redirect to a random book detail page, optionally filtered by search."""
    try:
        search_query = request.GET.get("search")
        
        # Use BookSearch to filter books if search query provided
        book_ids = list(Book.objects.search(search_query).values_list('id', flat=True))
        
        if not book_ids:
            return HttpResponseRedirect(reverse("library:book_list"))
        
        random_book_id = random.choice(book_ids)
        return HttpResponseRedirect(reverse("library:book_detail", args=(random_book_id,)))
    except Exception as e:
        logger.error(f"Error fetching random book: {e}")
        return HttpResponseRedirect(reverse("library:book_list"))


@require_http_methods(["GET"])
def random_work(request):
    """Redirect to a random book detail page, optionally filtered by search."""
    search_query = request.GET.get("search")
    
    # Use BookSearch to filter books if search query provided
    books = (Book.objects
        .search(search_query)
        .with_works(non_read=True)
        .values_list('id', flat=True))
    
    book_ids = list(books)
    if not book_ids:
        return HttpResponseRedirect(reverse("library:book_list"))
    
    random_book_id = random.choice(book_ids)

    book = Book.objects.get(pk=random_book_id)
    non_read_works_ids = book.works.filter(read=False).all().values_list('id', flat=True)
    random_work_id = random.choice(non_read_works_ids)

    return HttpResponseRedirect(reverse("library:book_detail",
                                        args=(random_book_id,),
                                        query={"highlight_work_id": random_work_id}))


@api_view(['GET'])
@login_not_required
def books_json_api(request):
    """JSON API endpoint that returns all books with their reviews and works."""
    books = Book.objects.prefetch_related('reviews', 'works', 'list_assignments__list').all()
    serializer = BookSerializer(books, many=True)
    return Response(serializer.data)


@require_http_methods(["GET"])
def notifications(request, stream_id):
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

def _list_detail_context(list_: List, **extra):
    return {
        "list": list_,
        "assignments": list_service.assignments_with_other_lists(list_),
        "rename_form": extra.pop("rename_form", ListForm(initial={"name": list_.name})),
        **extra,
    }


def _render_list_books(request, list_: List):
    return render(
        request,
        "library/partials/list_books.html",
        _list_detail_context(list_),
    )


@require_http_methods(["GET"])
def list_index(request):
    return render(
        request,
        "library/lists.html",
        {
            "lists": List.objects.annotate(book_count=Count("assignments")),
            "form": ListForm(),
        },
    )


@require_http_methods(["POST"])
def list_create(request):
    form = ListForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "library/lists.html",
            {
                "lists": List.objects.annotate(book_count=Count("assignments")),
                "form": form,
            },
        )

    list_ = list_service.create_list(form.cleaned_data["name"])
    return HttpResponseRedirect(reverse("library:list_detail", args=(list_.pk,)))


@require_http_methods(["GET"])
def list_detail(request, list_id):
    list_ = get_object_or_404(List, pk=list_id)
    return render(request, "library/list_detail.html", _list_detail_context(list_))


@require_http_methods(["POST"])
def list_rename(request, list_id):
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
def list_delete(request, list_id):
    # Books are untouched: only the list and its assignments are deleted.
    get_object_or_404(List, pk=list_id).delete()
    return HttpResponseClientRedirect(reverse("library:list_index"))


@require_http_methods(["POST"])
def list_add_books(request, list_id=None):
    """Add books to an existing list (from the URL or POST `list_id`), or to a
    new list when `new_list_name` is posted."""
    on_detail_page = list_id is not None
    if list_id is None and request.POST.get("list_id"):
        list_id = request.POST["list_id"]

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
def list_remove_book(request, list_id, book_id):
    list_ = get_object_or_404(List, pk=list_id)
    list_service.remove_book(list_, book_id)
    return _render_list_books(request, list_)


@require_http_methods(["POST"])
def book_add_to_list(request, book_id):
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
def book_remove_from_list(request, book_id, list_id):
    """Remove a book from a list from the book page; refreshes the page so
    every place showing the book's lists updates."""
    list_ = get_object_or_404(List, pk=list_id)
    list_service.remove_book(list_, book_id)
    return HttpResponseClientRefresh()


@require_http_methods(["POST"])
def list_move_book(request, list_id, book_id):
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
def list_book_search(request, list_id):
    list_ = get_object_or_404(List, pk=list_id)
    query = (request.GET.get("q") or "").strip()
    books = []
    if query:
        in_list = list_.assignments.values_list("book_id", flat=True)
        books = Book.objects.search(query).exclude(pk__in=in_list)[:10]
    return render(
        request,
        "library/partials/list_search_results.html",
        {"list": list_, "books": books, "query": query},
    )
