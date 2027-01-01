"""Browser tests of the library: the shared harness (`webapp.harness`) plus book, review and list builders.

Run them with ``BROWSER_TESTS=1 DJANGO_DEVELOPMENT=1 uv run python manage.py test library.test_browser``.
"""

from datetime import date
from typing import Any
from unittest import mock

from library.models import Book, List, Review
from library.services import lists
from webapp.harness import VIEWPORTS, browser_test
from webapp.harness import BrowserTestCase as BaseBrowserTestCase

__all__ = ["BLANK_PNG", "VIEWPORTS", "BrowserTestCase", "browser_test"]

# 1x1 transparent PNG, served instead of external cover images.
BLANK_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000b49444154789c6360000200000500017a5eab3f0000000049454e44ae426082"
)


class BrowserTestCase(BaseBrowserTestCase):
    # Synthetic webcam so getUserMedia works without a prompt or device (the book scanner).
    browser_args = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]

    def setUp(self) -> None:
        # Saving a book from a view would otherwise fetch its cover over the network.
        for target in (
            "library.services.book_updates.refresh_cover",
            "library.services.book_updates.refresh_embedding",
            "library.services.book_creation.refresh_cover",
            "library.services.book_creation.refresh_embedding",
        ):
            patcher = mock.patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()
        # Cover fallbacks point at an external host; keep tests offline-safe.
        self.page.route(
            "**/pictures.abebooks.com/**",
            lambda r: r.fulfill(status=200, content_type="image/png", body=BLANK_PNG),
        )

    def wait_until_drawn(self) -> None:
        """Wait until the page has its fonts and every chart on it is drawn (or says that it has no data)."""
        self.page.wait_for_load_state("load")
        self.page.evaluate("() => document.fonts.ready.then(() => null)")
        self.page.wait_for_function(
            "() => [...document.querySelectorAll('.chart-box')].every(box => box.querySelector('svg, p'))"
        )

    def make_book(self, **kwargs: Any) -> Book:
        kwargs.setdefault("title", "Test Book")
        book = Book(**kwargs)
        book.save()
        return book

    def make_review(self, book: Book, **kwargs: Any) -> Review:
        kwargs.setdefault("date_read", date(2024, 1, 15))
        kwargs.setdefault("user", self.user)
        return Review.objects.create(book=book, **kwargs)

    def make_list(self, name: str, books: list[Book] | None = None) -> List:
        list_ = lists.create_list(self.user, name)
        if books:
            lists.add_books(list_, [b.id for b in books])
        return list_
