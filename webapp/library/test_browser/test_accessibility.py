"""The library's main pages, checked with axe-core."""

from datetime import date

from django.urls import reverse
from playwright.sync_api import expect

from library.browser import BrowserTestCase, browser_test
from library.models import Work


@browser_test
class TestAccessibility(BrowserTestCase):
    def test_main_pages_have_no_serious_violations(self) -> None:
        book = self.make_book(title="Dune", author="Frank Herbert", purchase_date=date(2024, 1, 2), purchase_price=1250)
        self.make_book(title="Emma", author="Jane Austen")
        self.make_review(book, rating=4)
        Work.objects.create(book=book, title="Part one", number_of_pages=30)
        shelf = self.make_list("Favourites", [book])
        pages = {
            "works": reverse("library:works_manage", args=[book.pk]),
            "books": reverse("library:book_list"),
            "book": reverse("library:book_detail", args=[book.pk]),
            "lists": reverse("library:list_index"),
            "list": reverse("library:list_detail", args=[shelf.pk]),
            "log a read": reverse("library:review_add", args=[book.pk]),
            "add": reverse("library:book_new"),
            "graphs": reverse("library:library_cost_graph"),
        }
        for name, path in pages.items():
            with self.subTest(name):
                self.page.goto(self.url(path))
                self.assert_accessible()

    def test_a_failed_request_is_said(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.route("**/library/?search=*", lambda r: r.fulfill(status=500, body="<h1>Server Error</h1>"))

        self.page.get_by_label("Search books").fill("dune")

        alert = self.page.locator("#request-error")
        expect(alert).to_contain_text("error 500")
        alert.get_by_role("button", name="dismiss").click()
        expect(alert).to_be_empty()

    def test_a_list_is_reordered_from_the_keyboard(self) -> None:
        books = [self.make_book(title=title) for title in ("Dune", "Emma", "Ulysses")]
        shelf = self.make_list("Favourites", books)
        self.page.goto(self.url(reverse("library:list_detail", args=[shelf.pk])))

        self.page.get_by_role("button", name="Move Ulysses").focus()
        with self.page.expect_response(lambda r: "/move" in r.url):
            self.page.keyboard.press("ArrowUp")

        expect(self.page.get_by_role("button", name="Move Ulysses")).to_be_focused()
        expect(self.page.locator("#list-order-said")).to_have_text("Moved to place 2 of 3.")
        order = list(shelf.assignments.order_by("rank").values_list("book__title", flat=True))
        self.assertEqual(order, ["Dune", "Ulysses", "Emma"])
        self.assert_no_js_errors()

    def test_a_refused_move_goes_back(self) -> None:
        books = [self.make_book(title=title) for title in ("Dune", "Emma")]
        shelf = self.make_list("Favourites", books)
        self.page.goto(self.url(reverse("library:list_detail", args=[shelf.pk])))
        self.page.route("**/books/*/move", lambda r: r.fulfill(status=400, content_type="text/plain", body="Nope."))

        self.page.get_by_role("button", name="Move Emma").press("ArrowUp")

        expect(self.page.locator("#request-error")).to_contain_text("Nope.")
        expect(self.page.locator("#list-books-items h4 a")).to_have_text(["Dune", "Emma"])

    def test_search_help_opens_from_the_keyboard_and_the_page_can_be_skipped_to(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))

        self.page.keyboard.press("Tab")
        expect(self.page.get_by_role("link", name="Skip to content")).to_be_focused()
        self.page.get_by_role("button", name="How to search").press("Enter")
        expect(self.page.locator("#search-help")).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#search-help")).to_be_hidden()
