from datetime import datetime, timezone
import logging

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

from .models import Book, PriceUpdate, ImageData
from .forms import NewBookForm, BookForm, NewPriceUpdateForm
from .populate import BookInfoProvider
from .services import LibraryStatistics, PriceUpdater, BookEventsReader, BookSearch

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


def books_info(request):
    search_query = request.GET.get("search")
    books_list_query = BookSearch().query(search_query)
    stats = LibraryStatistics(books_list_query)
    print(stats.tags())
    return render(
        request,
        "library/partials/books_info.html",
        {
            "info": {
                "counts": stats.counts(),
                "tags": stats.tags(),
            }
        },
    )


class BookView(View):
    def get(self, request, book_id):
        book = get_object_or_404(Book, pk=book_id)
        book_events = BookEventsReader().get_events(book)

        return render(
            request,
            "library/book_detail.html",
            {
                "book": book,
                "book_events": book_events,
            },
        )

    def delete(self, request, book_id):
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

    # TODO: I do not like this, maybe change to setattr?
    book.__dict__.update(book_form.cleaned_data)
    book.save()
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
    book.save()

    if book_form.can_trigger_price_update():
        logger.info("triggering price update")
        success = PriceUpdater().update_price(book)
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


def library_stats(request):
    search_query = request.POST.get("search") or request.GET.get("search")
    template = (
        "library/partials/library_stats.html"
        if request.htmx
        else "library/library_stats.html"
    )

    books_list_query = BookSearch().query(search_query)
    stats = LibraryStatistics(books_list_query)
    return render(
        request,
        template,
        {
            "counts": stats.counts(),
            "prices": stats.prices(),
        },
    )
