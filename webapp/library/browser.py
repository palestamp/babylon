"""Harness for browser tests: a live Django server driven by Playwright (Chromium).

Browser tests are skipped unless ``BROWSER_TESTS=1``; run them with
``BROWSER_TESTS=1 DJANGO_DEVELOPMENT=1 uv run python manage.py test library.test_browser``.
Set ``BROWSER_HEADED=1`` to watch the browser.
"""

import os
import unittest
from collections.abc import Callable
from typing import Any, TypeVar

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import Browser, Page, Playwright, sync_playwright

from library.models import Book

T = TypeVar("T")

# Playwright's sync API runs an event loop that Django treats as an async context.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


def browser_test(cls: type[T]) -> type[T] | Callable[..., Any]:
    return unittest.skipUnless(
        os.environ.get("BROWSER_TESTS") == "1", "set BROWSER_TESTS=1 to run browser tests"
    )(cls)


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
            headless=os.environ.get("BROWSER_HEADED") != "1"
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.playwright.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        get_user_model().objects.create_user(self.username, password=self.password)
        self.page = self.browser.new_page()
        self.login()

    def tearDown(self) -> None:
        self.page.close()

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
        book.save(image_link_changed=False, generate_embedding=False)
        return book
