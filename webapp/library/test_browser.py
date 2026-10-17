from django.urls import reverse

from library.browser import BrowserTestCase, browser_test


@browser_test
class TestBrowserSmoke(BrowserTestCase):
    def test_book_list_shows_book(self) -> None:
        self.make_book(title="Dune")
        self.page.goto(self.url(reverse("library:book_list")))
        self.assertIn("Dune", self.page.content())

    def test_anonymous_redirected_to_login(self) -> None:
        self.page.context.clear_cookies()
        self.page.goto(self.url(reverse("library:book_list")))
        self.assertIn("/accounts/login/", self.page.url)
