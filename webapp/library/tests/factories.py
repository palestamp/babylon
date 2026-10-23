import requests as _requests
from pathlib import Path as _Path
from unittest.mock import patch


def make_book(title="Title", author="Author", **fields):
    """Create a book without network or OpenAI calls (images/embedding skipped)."""
    from library.models import Book

    book = Book(title=title, author=author, **fields)
    book.save(image_link_changed=False, generate_embedding=False)
    return book


def make_review(book, date_read=None, rating=None, **fields):
    from library.models import Review

    return Review.objects.create(book=book, date_read=date_read, rating=rating, **fields)


def make_list(name="List", books=()):
    from library.services import lists

    list_ = lists.create_list(name)
    if books:
        with patch("library.services.book_embedder.BookEmbedder"):
            lists.add_books(list_, [b.pk for b in books])
    return list_


class BookFactoryMixin:
    def _make_book(
        self,
        title,
        purchase_date=None,
        purchase_price=None,
        number_of_pages=None,
        author="Author",
        language_code=None,
        sale_date=None,
        sale_price=None,
    ):
        from library.models import Book

        book = Book(
            title=title,
            author=author,
            language_code=language_code,
            description="",
            purchase_date=purchase_date,
            purchase_price=purchase_price,
            number_of_pages=number_of_pages,
            sale_date=sale_date,
            sale_price=sale_price,
        )
        book.save(image_link_changed=False, generate_embedding=False)
        return book

    def _add_review(self, book, date_read, rating=None):
        from library.models import Review

        return Review.objects.create(book=book, date_read=date_read, rating=rating)


_TESTDATA = _Path(__file__).resolve().parent.parent / "testdata"


def _fixture(name):
    return (_TESTDATA / name).read_text()


def _response(status=200, text="", url="https://example.com"):
    resp = _requests.Response()
    resp.status_code = status
    resp._content = text.encode()
    resp.url = url
    return resp


def _goodreads_html(next_data):
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        f"{next_data}</script></body></html>"
    )


class FakeSession:
    """Stands in for http_client.session; maps URL substring -> Response or exception."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        for needle, result in self.routes.items():
            if needle in url:
                if isinstance(result, Exception):
                    raise result
                return result
        return _response(404, "{}")
