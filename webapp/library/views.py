from dataclasses import dataclass
from datetime import datetime, timezone, date, time
import logging


from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect, Http404
from django.urls import reverse
from django.db import transaction
from django.db.models import Avg, F, Count, Sum, Min, Max
from django.db.models.functions import TruncMonth
from django.forms.models import model_to_dict
from django.views import View


from .models import Book, Price, PriceUpdate
from .forms import NewBookForm, BookForm, NewPriceUpdateForm
from .populate import BookInfoProvider

# logging.config.dictConfig(settings.LOGGING)
logger = logging.getLogger(__name__)


def book_list(request):
    books_list = Book.objects.prefetch_related("priceupdate_set").order_by("title")

    library_statistics = {
        "books_stats": Book.objects.aggregate(
            books_count=Count("*"),
            pages_count=Sum("number_of_pages"),
            years_to_finish=Sum("number_of_pages") / 6000.0,
            total_lib_cost=Sum("purchase_price"),
        ),
        "costs": (
            PriceUpdate.objects.values("book")
            .annotate(latest=Max("timestamp"))
            .annotate(min_price=Min(F("price__book_price")))
            .aggregate(min_total_lib_price=Sum("min_price"))
        ),
    }
    library_statistics["books_stats"]
    costs_per_month = (
        Book.objects.filter(purchase_date__isnull=False)
        .annotate(month=TruncMonth("purchase_date"))
        .values("month")
        .annotate(spent=Sum("purchase_price"))
        .order_by("month")
    )

    return render(
        request,
        "library/book_list.html",
        {
            "books_list": books_list,
            "library_statistics": library_statistics,
            "vega_chart_data": [
                {
                    "date": mc["month"].strftime("%Y-%m"),
                    "cost": float(mc["spent"]) / 100.0,
                }
                for mc in costs_per_month
            ],
        },
    )


class BookDeleteView(View):
    def get(self, request, book_id, *args, **kwargs):
        book = get_object_or_404(Book, pk=book_id)
        return render(request, "library/book_delete_confirmation.html", {"book": book})

    def post(self, request, book_id, *args, **kwargs):
        book = get_object_or_404(Book, pk=book_id)
        book.delete()
        return HttpResponseRedirect(reverse("book_list"))


class BookEvent:

    @property
    def type_name(self):
        return self.__class__.__name__

    @property
    def ts(self):
        return self.timestamp

    @property
    def p(self):
        return self.min_price


@dataclass
class BookPriceUpdateEvent(BookEvent):
    book_id: int
    price_update_identifier: int
    timestamp: datetime
    min_price: int
    avg_price: int


@dataclass
class BookPurchaseEvent(BookEvent):
    book_id: int
    purchase_date: date
    purchase_price: int

    @property
    def ts(self):
        return self.purchase_date

    @property
    def p(self):
        return self.purchase_price


def book_detail(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    book_events = []

    price_updates = [
        BookPriceUpdateEvent(
            book_id=book_id,
            **s,
        )
        for s in Price.objects.select_related("price_update")
        .filter(price_update__book__id=book_id)
        .values(
            price_update_identifier=F("price_update__id"),
            timestamp=F("price_update__timestamp"),
        )
        .annotate(
            min_price=Min(F("book_price") + F("shipping_cost")),
            avg_price=Avg(F("book_price") + F("shipping_cost")),
        )
    ]

    book_events.extend(price_updates)
    if book.has_purchase_info():
        book_events.append(
            BookPurchaseEvent(
                book_id=book_id,
                purchase_date=datetime.combine(
                    book.purchase_date, time.min, timezone.utc
                ),
                purchase_price=book.purchase_price,
            )
        )

    book_events.sort(key=lambda event: event.ts, reverse=True)

    return render(
        request,
        "library/book_detail.html",
        {
            "book": book,
            "book_events": book_events,
            "vega_chart_data": [
                {
                    "date": e.ts.strftime("%Y-%m-%d"),
                    "price": float(e.p) / 100.0,
                }
                for e in book_events
            ],
        },
    )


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
    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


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
        success = update_price(book)
        logger.debug("price update status: %s", success)

    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


def book_update_price(request, book_id):
    book = get_object_or_404(Book, pk=book_id)

    success = update_price(book)
    if not success:
        return render(
            request,
            "library/book_detail.html",
            {
                "error": "failed to scrape book prices",
                "book": book,
            },
        )

    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


def update_price(book: Book):
    pl = BookInfoProvider().get_book_price_list(book.isbn)
    if not pl or not pl.prices:
        return False

    with transaction.atomic():
        pu = PriceUpdate(
            book=book,
            timestamp=datetime.now(timezone.utc),
        )
        pu.save()

        for p in pl.prices:
            price = Price(
                price_update=pu,
                distributor=p.distributor,
                book_price=p.book_price,
                shipping_cost=p.shipping_cost,
            )
            price.save()

    return True


def price_update_detail(request, book_id, price_update_id):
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

        return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))
