"""Harness for browser tests: a live Django server driven by Playwright (Chromium).

Browser tests are skipped unless ``BROWSER_TESTS=1``; run them with
``BROWSER_TESTS=1 DJANGO_DEVELOPMENT=1 uv run python manage.py test library.test_browser``.
Set ``BROWSER_HEADED=1`` to watch the browser.
"""

import os
import unittest
from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import Browser, ConsoleMessage, Page, Playwright, sync_playwright

from library.models import Book, List, Review
from library.services import lists

T = TypeVar("T")

VIEWPORTS = {
    "mobile": {"width": 375, "height": 800},
    "tablet": {"width": 768, "height": 900},
    "laptop": {"width": 1050, "height": 900},
    "desktop": {"width": 1440, "height": 900},
}

# 1x1 transparent PNG, served instead of external cover images.
BLANK_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000b49444154789c6360000200000500017a5eab3f0000000049454e44ae426082"
)

# Playwright's sync API runs an event loop that Django treats as an async context.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


def browser_test(cls: type[T]) -> type[T] | Callable[..., Any]:
    return unittest.skipUnless(os.environ.get("BROWSER_TESTS") == "1", "set BROWSER_TESTS=1 to run browser tests")(cls)


class BrowserTestCase(StaticLiveServerTestCase):
    """Live server on 127.0.0.1 plus a logged-in Playwright ``page`` per test."""

    host = "127.0.0.1"
    username = "browser"
    password = "browser-pass"

    playwright: Playwright
    browser: Browser
    page: Page

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            headless=os.environ.get("BROWSER_HEADED") != "1",
            # Synthetic webcam so getUserMedia works without a prompt or device.
            args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.playwright.stop()
        super().tearDownClass()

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
        get_user_model().objects.create_user(self.username, password=self.password)
        self.page = self.browser.new_page()
        self.js_errors: list[str] = []
        self.page.on("pageerror", lambda e: self.js_errors.append(str(e)))
        self.page.on("console", self._record_console_error)
        # Cover fallbacks point at an external host; keep tests offline-safe.
        self.page.route(
            "**/pictures.abebooks.com/**",
            lambda r: r.fulfill(status=200, content_type="image/png", body=BLANK_PNG),
        )
        self.login()

    def tearDown(self) -> None:
        self.page.close()

    def _record_console_error(self, message: ConsoleMessage) -> None:
        if message.type == "error" and "Failed to load resource" not in message.text:
            self.js_errors.append(message.text)

    def assert_no_js_errors(self) -> None:
        self.assertEqual(self.js_errors, [])

    def set_viewport(self, name: str) -> None:
        self.page.set_viewport_size(VIEWPORTS[name])  # type: ignore[arg-type]

    def accept_dialogs(self) -> None:
        """Accept native confirm() dialogs (hx-confirm)."""
        self.page.on("dialog", lambda d: d.accept())

    def dismiss_dialogs(self) -> None:
        self.page.on("dialog", lambda d: d.dismiss())

    def url(self, path: str = "") -> str:
        return f"{self.live_server_url}{path}"

    def login(self) -> None:
        self.page.goto(self.url("/accounts/login/"))
        self.page.fill("input[name=username]", self.username)
        self.page.fill("input[name=password]", self.password)
        self.page.click("[type=submit]")
        self.page.wait_for_load_state()

    def make_book(self, **kwargs: Any) -> Book:
        kwargs.setdefault("title", "Test Book")
        book = Book(**kwargs)
        book.save()
        return book

    def make_review(self, book: Book, **kwargs: Any) -> Review:
        kwargs.setdefault("date_read", date(2024, 1, 15))
        return Review.objects.create(book=book, **kwargs)

    def make_list(self, name: str, books: list[Book] | None = None) -> List:
        list_ = lists.create_list(name)
        if books:
            lists.add_books(list_, [b.id for b in books])
        return list_
