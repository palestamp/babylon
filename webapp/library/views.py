from dataclasses import dataclass
from datetime import datetime, timezone

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.db import transaction
from django.db.models import Avg, StdDev, F, Count, Sum, Min, Max
from django.forms.models import model_to_dict


from .models import Book, Price, PriceUpdate
from .forms import BookForm
from .populate import BookInfoProvider, BookInfo


def book_list(request):
    books_list = Book.objects.order_by("-title")

    library_statistics = {
        "books_stats": Book.objects.aggregate(
            books_count=Count("*"),
            pages_count=Sum("number_of_pages"),
        ),
        "costs": (
            PriceUpdate.objects.values("book")
            .annotate(latest=Max("timestamp"))
            .annotate(min_price=Min(F("price__book_price") + F("price__shipping_cost")))
            .aggregate(min_total_lib_price=Sum("min_price"))
        ),
    }

    library_statistics.update()
    print(type(library_statistics))
    return render(
        request,
        "library/book_list.html",
        {
            "books_list": books_list,
            "library_statistics": library_statistics,
        },
    )


@dataclass
class BookPriceSummary:
    timestamp: datetime
    min_price: int
    avg_price: int
    price_stddev: int


def book_delete(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    book.delete()
    return HttpResponseRedirect(reverse("book_list"))


def book_detail(request, book_id):
    book = get_object_or_404(Book, pk=book_id)

    price_summaries = [
        BookPriceSummary(**s)
        for s in Price.objects.select_related("price_update")
        .filter(price_update__book__id=book_id)
        .values(timestamp=F("price_update__timestamp"))
        .annotate(
            min_price=Min(F("book_price") + F("shipping_cost")),
            avg_price=Avg(F("book_price") + F("shipping_cost")),
            price_stddev=StdDev(F("book_price") + F("shipping_cost")),
        )
    ]

    return render(
        request,
        "library/book_detail.html",
        {
            "book": book,
            "price_summaries": price_summaries,
            "vega_chart_data": [
                {
                    "date": p.timestamp.strftime("%Y-%m-%d"),
                    "price": float(p.avg_price) / 100.0,
                }
                for p in price_summaries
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

    book.__dict__.update(book_form.cleaned_data)
    book.save()
    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


def book_new(request):
    if request.method == "GET":
        return render(request, "library/book_new.html", {"form": BookForm()})

    book_form = BookForm(request.POST)
    if not book_form.is_valid():
        return render(request, "library/book_new.html", {"form": book_form})

    cleaned_data_keys = set(k for k, v in book_form.cleaned_data.items() if v)
    cleaned_data_keys.discard("isbn")
    if cleaned_data_keys:
        book = convert_book_form_to_model(book_form)
        book.save()
        return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))

    book_info = BookInfoProvider().get_book_info(book_form.cleaned_data["isbn"])
    if not book_info:
        return render(
            request,
            "library/book_new_from_isbn.html",
            {"scraper_error": "failed to scrape book info"},
        )

    book = convert_book_to_model(book_info)
    book.save()

    update_price(book)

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


def convert_book_to_model(b: BookInfo) -> Book:
    return Book(
        isbn=b.isbn,
        title=b.title,
        description=b.description,
        author=b.author,
        publisher=b.publisher,
        publish_year=b.publish_year,
        first_publish_year=b.first_publish_year,
        language_code=b.language_code,
        number_of_pages=b.number_of_pages,
        goodreads_id=b.goodreads_id,
        cover_id=b.cover_id,
    )


def convert_book_form_to_model(b: BookForm) -> Book:
    return Book(
        isbn=b.cleaned_data["isbn"],
        title=b.cleaned_data["title"],
        description=b.cleaned_data["description"],
        author=b.cleaned_data["author"],
        publisher=b.cleaned_data["publisher"],
        publish_year=b.cleaned_data["publish_year"],
        first_publish_year=b.cleaned_data["first_publish_year"],
        language_code=b.cleaned_data["language_code"],
        number_of_pages=b.cleaned_data["number_of_pages"],
        goodreads_id=b.cleaned_data["goodreads_id"],
    )
