from datetime import datetime, timezone, timedelta
import logging
import json

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect, HttpResponse
from django.urls import reverse
from django.core.paginator import Paginator
from django.forms.models import model_to_dict
from django.views import View
from django.views.decorators.http import require_GET, require_http_methods
from django_htmx.http import HttpResponseClientRedirect, trigger_client_event
from django.contrib.auth.decorators import login_not_required
from django.views.decorators.cache import cache_control
from django.db.models import Max, Subquery, OuterRef

from .models import Book, PriceUpdate, ImageData, Review
from .forms import NewBookForm, BookForm, NewPriceUpdateForm, ReviewForm
from .populate import BookInfoProvider
from .services import PriceUpdater, get_book_events, BookSearch, DescriptionImprover
from .services.book_events import BookPurchaseEvent, BookReadEvent

logger = logging.getLogger(__name__)


@require_http_methods(["GET"])
def book_list(request):
    page_number = request.GET.get("page", 1)
    search_query = request.GET.get("search")

    books_list_query = BookSearch().query(search_query)
    context = {
        "page": Paginator(books_list_query, 51).get_page(page_number),
        "search_query": search_query,
    }

    if request.htmx:
        response = render(request, "library/partials/book_list.html", context)
        response = trigger_client_event(response, "partialListingLoaded", after="swap")
    else:
        response = render(request, "library/book_list.html", context)

    return response


def book_get(request, book_id):
    book = get_object_or_404(Book.objects.prefetch_related("reviews"), pk=book_id)
    book_events = get_book_events(book)

    return render(
        request,
        "library/book_detail.html",
        {
            "book": book,
            "book_events": book_events,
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
        return render(request, "library/book_new.html", {"form": NewBookForm()})

    book_form = NewBookForm(request.POST)
    if not book_form.is_valid():
        return render(request, "library/book_new.html", {"form": book_form})

    clean_data = book_form.cleaned_data
    if book_form.can_collect_missing_attributes():
        logger.info("collecting missing book attributes from external providers")
        book_enrichment_info = BookInfoProvider().get_book_info(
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
    book = DescriptionImprover().improve_description(book)
    book.save()

    if book_form.can_trigger_price_update():
        logger.info("triggering price update")
        success = PriceUpdater().update_price(book, max_attempts=1)
        logger.debug("price update status: %s", success)

    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


def book_update_price(request, book_id):
    book = get_object_or_404(Book, pk=book_id)

    success = PriceUpdater().update_price(book)
    if not success:
        return render(
            request,
            "library/book_detail.html",
            {
                "error": "failed to scrape book prices",
                "book": book,
            },
        )

    return HttpResponseRedirect(reverse("library:book_detail", args=(book.pk,)))


class PriceUpdateModifyView(View):
    def get(self, request, book_id):
        book = get_object_or_404(Book, pk=book_id)
        return render(
            request,
            "library/price_update_new.html",
            {"book": book, "form": NewPriceUpdateForm()},
        )

    def post(self, request, book_id):
        book = get_object_or_404(Book, pk=book_id)

        price_update_form = NewPriceUpdateForm(request.POST)
        if not price_update_form.is_valid():
            return render(request, "library/book_new.html", {"form": price_update_form})

        pu = PriceUpdate(
            book=book,
            timestamp=datetime.now(timezone.utc),
            min_price=price_update_form.cleaned_data["min_total_price"],
            avg_price=price_update_form.cleaned_data["avg_total_price"],
        )
        pu.save()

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

    # Get books with price updates for market value calculation (REQ-NF-002: optimize database queries)
    # Use subquery to efficiently get the latest price update per book
    latest_price_subquery = (
        PriceUpdate.objects.filter(book=OuterRef("pk"))
        .order_by("-timestamp")
        .values("min_price", "timestamp")[:1]
    )

    books_with_latest_prices = (
        Book.objects.filter(priceupdate__isnull=False)
        .annotate(
            latest_price=Subquery(latest_price_subquery.values("min_price")),
            latest_timestamp=Subquery(latest_price_subquery.values("timestamp")),
        )
        .distinct()
    )

    print(books_with_latest_prices.query)
    # Build dictionary for O(1) lookup during event processing
    latest_price_updates = {}
    for book in books_with_latest_prices:
        if book.latest_price is not None:
            latest_price_updates[book.id] = {
                "book": book,
                "price": book.latest_price,  # min_price stored in cents
                "timestamp": book.latest_timestamp,
            }

    book_events = []
    for book in purchased_books:
        book_events.extend(get_book_events(book, skip_price_updates=True))

    book_events.sort(key=lambda event: event.ts)

    unread_count = 0
    unread_row = []
    read_count = 0
    read_row = []
    purchase_count = 0
    total_cost = 0
    purchase_row = []
    market_value_row = []

    # Track books purchased for cumulative market value calculation
    purchased_book_ids = set()
    cumulative_market_value = 0.0

    for event in book_events:
        if isinstance(event, BookPurchaseEvent):
            purchase_count += 1
            total_cost += event.purchase_price / 100.0
            purchase_row.append(
                {
                    "date": event.ts.strftime("%Y-%m-%d"),
                    "count": purchase_count,
                    "total_cost": total_cost,
                }
            )

            # Add this book to purchased books and update cumulative market value
            purchased_book_ids.add(event.book_id)

            # Calculate market value only for purchased books that have price updates
            # REQ-013: Convert cents to euros for display consistency
            cumulative_market_value = sum(
                latest_price_updates[book_id]["price"] / 100.0
                for book_id in purchased_book_ids
                if book_id in latest_price_updates
            )

            market_value_row.append(
                {
                    "date": event.ts.strftime("%Y-%m-%d"),
                    "market_value": cumulative_market_value,
                }
            )

            unread_count += 1
            unread_row.append(
                {
                    "date": event.ts.strftime("%Y-%m-%d"),
                    "count": unread_count,
                }
            )
        elif isinstance(event, BookReadEvent):
            read_count += 1
            read_row.append(
                {
                    "date": event.ts.strftime("%Y-%m-%d"),
                    "count": read_count,
                }
            )

            unread_count -= 1
            unread_row.append(
                {
                    "date": event.ts.strftime("%Y-%m-%d"),
                    "count": unread_count,
                }
            )

    earliest_date = datetime.today() - timedelta(days=2 * 365)
    after = lambda l: l["date"] >= earliest_date.strftime("%Y-%m-%d")

    return render(
        request,
        "library/library_cost_graph.html",
        {
            "books_chart_data": list(filter(after, purchase_row)),
            "market_value_chart_data": list(filter(after, market_value_row)),
            "unread_chart_data": list(filter(after, unread_row)),
            "read_chart_data": list(filter(after, read_row)),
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
