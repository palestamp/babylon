from datetime import datetime, timezone
import logging
import textwrap

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect, Http404, HttpResponse
from django.urls import reverse
from django.db import transaction
from django.db.models import Q
from django.core.paginator import Paginator
from django.forms.models import model_to_dict
from django.views import View
from django.views.decorators.http import require_GET, require_http_methods
from django_htmx.http import HttpResponseClientRedirect


from .models import Book, Price, PriceUpdate, ImageData
from .forms import NewBookForm, BookForm, NewPriceUpdateForm
from .populate import BookInfoProvider
from .services import LibraryStatistics, PriceUpdater, BookEventsReader

logger = logging.getLogger(__name__)


class BookSearch:
    def build_query(self, qs):
        parts = filter(None, qs.split())

        query = Q()
        for part in parts:
            if part == "#read":
                query &= Q(read_date__isnull=False)
            elif part == "#!read":
                query &= Q(read_date__isnull=True)
            elif part == "#owned":
                query &= Q(purchase_date__isnull=False)
            elif part == "#!owned":
                query &= Q(purchase_date__isnull=True)
            elif part == "#en":
                query &= Q(language_code="en")
            elif part == "#ru":
                query &= Q(language_code="ru")
            elif part.startswith("#!"):
                part = part.replace("!", "")

                query &= ~(
                    Q(title__icontains=part)
                    | Q(description__icontains=part)
                    | Q(author__icontains=part)
                )
            else:
                query &= (
                    Q(title__icontains=part)
                    | Q(description__icontains=part)
                    | Q(author__icontains=part)
                )

        return query

    def query(self, qs):
        if qs:
            return Book.objects.filter(self.build_query(qs))
        return Book.objects.all()


@require_http_methods(["GET", "POST"])
def book_list(request):
    page_number = request.GET.get("page", 1)
    search_query = request.POST.get("search") or request.GET.get("search")
    template = (
        "library/partials/book_list.html" if request.htmx else "library/book_list.html"
    )

    books_list = BookSearch().query(search_query).order_by("title")
    paginator = Paginator(books_list, 20)
    page = paginator.get_page(page_number)
    return render(
        request,
        template,
        {
            "page": page,
            "search_query": search_query,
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
        return HttpResponseClientRedirect(reverse("book_list"))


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
    return HttpResponseRedirect(reverse("book_detail", args=(book.pk,)))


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

    return HttpResponseRedirect(reverse("book_detail", args=(book.pk,)))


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

    return HttpResponseRedirect(reverse("book_detail", args=(book.pk,)))


class PriceUpdateView(View):
    def get(self, request, book_id, price_update_id):
        price_update = get_object_or_404(
            PriceUpdate.objects.prefetch_related("price_set"), pk=price_update_id
        )
        book = get_object_or_404(Book, pk=book_id)

        if price_update.book.pk != book.pk:
            Http404("Requested record does not exist.")

        return render(
            request,
            "library/price_update_detail.html",
            {
                "book": book,
                "price_update": price_update,
            },
        )

    def delete(self, request, book_id, price_update_id):
        price_update = get_object_or_404(
            PriceUpdate.objects.prefetch_related("price_set"), pk=price_update_id
        )
        book = get_object_or_404(Book, pk=book_id)

        if price_update.book.pk != book.pk:
            Http404("Requested record does not exist.")

        price_update.delete()
        return HttpResponseClientRedirect(reverse("book_detail", args=(book.pk,)))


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

        with transaction.atomic():
            pu = PriceUpdate(
                book=book,
                timestamp=datetime.now(timezone.utc),
            )
            pu.save()

            price = Price(
                price_update=pu,
                distributor=price_update_form.cleaned_data["distributor"],
                book_price=price_update_form.cleaned_data["book_price"],
                shipping_cost=price_update_form.cleaned_data["shipping_cost"],
            )
            price.save()

        return HttpResponseRedirect(reverse("book_detail", args=(book.pk,)))


@require_GET
def serve_thumbnail(request, book_id):
    image = ImageData.objects.get(book_id=book_id)
    return HttpResponse(image.thumbnail_image_blob, content_type="image/jpeg")


@require_GET
def serve_cover(request, book_id):
    image = ImageData.objects.get(book_id=book_id)
    return HttpResponse(image.original_image_blob, content_type="image/jpeg")


@require_GET
def library_stats(request):
    stats = LibraryStatistics()
    return render(
        request,
        "library/library_stats.html",
        {
            "counts": stats.counts(),
            "prices": stats.prices(),
            "vega_chart_data": [
                {
                    "date": mc["month"].strftime("%Y-%m"),
                    "cost": float(mc["spent"]) / 100.0,
                }
                for mc in stats.costs_per_month()
            ],
        },
    )


@require_GET
def tags_counts(request):
    from collections import Counter

    tags = set()
    for book in Book.objects.only("description").all():
        tags.update(book.tags())

    tags = sorted(list(tags))
    return render(request, "library/partials/tags_counts.html", {"tags": tags})
