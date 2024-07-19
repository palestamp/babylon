from django.shortcuts import render, get_object_or_404
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.db import transaction

from .models import Book, Price
from .forms import BookForm, ISBNForm
from .populate import BookInfoProvider, BookInfo


def book_list(request):
    books_list = Book.objects.order_by("-title")
    return render(request, "library/book_list.html", {"books_list": books_list})


def book_detail(request, book_id):
    book = get_object_or_404(Book, pk=book_id)
    return render(request, "library/book_detail.html", {"book": book})


def book_new(request):
    if request.method == "GET":
        return render(request, "library/book_new.html", {"form": BookForm()})

    book_form = BookForm(request.POST)
    if not book_form.is_valid():
        return render(request, "library/book_new.html", {"form": book_form})

    book = book_form.save()
    return HttpResponseRedirect(reverse("book_detail", args=(book.id,)))


def book_new_from_isbn(request):
    if request.method == "GET":
        return render(request, "library/book_new_from_isbn.html", {"form": ISBNForm()})

    book_isbn_form = ISBNForm(request.POST)
    if not book_isbn_form.is_valid():
        return render(
            request, "library/book_new_from_isbn.html", {"form": book_isbn_form}
        )

    isbn = book_isbn_form.cleaned_data["isbn"]

    book_info = BookInfoProvider().get_book_info(isbn)
    if not book_info:
        return render(
            request,
            "library/book_new_from_isbn.html",
            {"scraper_error": "failed to scrape book info"},
        )

    book = convert_book_to_django(book_info)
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


def convert_book_to_django(b: BookInfo) -> Book:
    return Book(
        isbn=b.isbn,
        title=b.title,
        author=b.author,
        publisher=b.publisher,
        publish_year=b.publish_year,
        first_publish_year=b.first_publish_year,
        language_code=b.language_code,
        number_of_pages=b.number_of_pages,
        goodreads_id=b.goodreads_id,
        cover_id=b.cover_id,
    )
