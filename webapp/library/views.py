from dataclasses import dataclass
from datetime import datetime

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.db import transaction
from django.db.models import Avg, Min, Max, StdDev, F


from .models import Book, Price
from .forms import BookForm
from .populate import BookInfoProvider, BookInfo


def book_list(request):
    books_list = Book.objects.order_by("-title")
    return render(request, "library/book_list.html", {"books_list": books_list})


@dataclass
class BookPriceSummary:
    timestamp: datetime
    avg_price: int
    price_stddev: int


def book_detail(request, book_id):
    book = get_object_or_404(Book, pk=book_id)

    price_summaries = [
        BookPriceSummary(**s)
        for s in book.price_set.values("timestamp").annotate(
            avg_price=Avg(F("book_price") + F("shipping_cost")),
            price_stddev=StdDev(F("book_price") + F("shipping_cost")),
        )
    ]
    price_points = book.price_set.order_by("-timestamp")
    return render(
        request,
        "library/book_detail.html",
        {
            "book": book,
            "price_summaries": price_summaries,
        },
    )


def book_new(request):
    if request.method == "GET":
        return render(request, "library/book_new.html", {"form": BookForm()})

    book_form = BookForm(request.POST)
    if not book_form.is_valid():
        return render(request, "library/book_new.html", {"form": book_form})

    cleaned_data_keys = set(k for k, v in book_form.cleaned_data.items() if v)
    cleaned_data_keys.discard("isbn")
    if cleaned_data_keys:
        print(book_form.cleaned_data)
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
    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


def book_update_price(request, book_id):
    book = get_object_or_404(Book, pk=book_id)

    pl = BookInfoProvider().get_book_price_list(book.isbn)
    if not pl:
        return render(
            request,
            "library/book_detail.html",
            {
                "error": "failed to scrape book prices",
                "book": book,
            },
        )

    with transaction.atomic():
        for p in pl.prices:
            price = Price(
                book=book,
                distributor=p.distributor,
                book_price=p.book_price,
                shipping_cost=p.shipping_cost,
                timestamp=pl.timestamp,
            )
            price.save()

    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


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
