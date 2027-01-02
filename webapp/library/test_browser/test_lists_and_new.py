import re
import threading
from datetime import date
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from library.browser import BrowserTestCase, browser_test
from library.models import Book, List


@browser_test
class TestLists(BrowserTestCase):
    def test_empty_state_and_create(self) -> None:
        self.page.goto(self.url(reverse("library:list_index")))
        expect(self.page.locator(".list-empty")).to_contain_text("No lists yet")
        self.page.fill("input[name=name]", "Sci-fi")
        self.page.get_by_role("button", name="new list").click()
        self.assertIn("/lists/", self.page.url)
        expect(self.page.locator("body")).to_contain_text("This list is empty")
        self.assertTrue(List.objects.filter(name="Sci-fi").exists())

    def test_blank_name_rejected(self) -> None:
        self.page.goto(self.url(reverse("library:list_index")))
        self.page.evaluate("document.querySelector('input[name=name]').required = false")
        self.page.fill("input[name=name]", "   ")
        self.page.get_by_role("button", name="new list").click()
        expect(self.page.locator(".text-danger")).to_contain_text("required")
        self.assertEqual(List.objects.count(), 0)

    def test_index_shows_counts_and_delete_keeps_books(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        self.page.goto(self.url(reverse("library:list_index")))
        expect(self.page.locator(".list-card")).to_contain_text("1 book")
        self.dismiss_dialogs()
        self.page.click("button[title='Delete list']")
        self.page.wait_for_timeout(300)
        self.assertTrue(List.objects.filter(pk=lst.pk).exists())

    def test_index_delete_accepted(self) -> None:
        book = self.make_book()
        self.make_list("Shelf", [book])
        self.accept_dialogs()
        self.page.goto(self.url(reverse("library:list_index")))
        self.page.click("button[title='Delete list']")
        expect(self.page.locator(".list-empty")).to_be_visible()
        self.assertTrue(Book.objects.filter(pk=book.pk).exists())

    def test_duplicate_names_get_distinct_slugs(self) -> None:
        a = self.make_book(title="Alpha")
        b = self.make_book(title="Beta")
        first = self.make_list("Same", [a])
        second = self.make_list("Same", [b])
        self.assertNotEqual(first.slug, second.slug)
        self.page.goto(self.url(reverse("library:book_list") + f"?search=%40{second.slug}"))
        expect(self.page.locator(".book-cards-grid .event")).to_have_count(1)
        expect(self.page.locator(".book-cards-grid .event")).to_contain_text("Beta")

    def test_rename(self) -> None:
        lst = self.make_list("Old")
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        name = self.page.locator(".list-toolbar input[name=name]")
        expect(name).to_be_hidden()
        self.page.get_by_role("button", name="edit list").click()
        expect(name).to_be_focused()
        name.fill("New")
        self.page.get_by_role("button", name="rename").click()
        expect(self.page.get_by_role("heading", name="New")).to_be_visible()
        expect(name).to_be_hidden()
        lst.refresh_from_db()
        self.assertEqual(lst.name, "New")

    def test_rename_blank_keeps_name(self) -> None:
        lst = self.make_list("Keep")
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.get_by_role("button", name="edit list").click()
        self.page.evaluate("document.querySelector('.list-toolbar input[name=name]').required = false")
        self.page.fill(".list-toolbar input[name=name]", "")
        self.page.get_by_role("button", name="rename").click()
        expect(self.page.locator(".text-danger")).to_be_visible()  # the editor is open again
        expect(self.page.get_by_role("heading", name="Keep")).to_be_visible()
        self.assert_accessible()
        lst.refresh_from_db()
        self.assertEqual(lst.name, "Keep")

    def test_delete_list_from_detail(self) -> None:
        lst = self.make_list("Doomed")
        self.accept_dialogs()
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.get_by_role("button", name="edit list").click()
        self.page.get_by_role("button", name="delete list").click()
        self.page.wait_for_url(self.url(reverse("library:list_index")))
        self.assertFalse(List.objects.filter(pk=lst.pk).exists())

    def test_book_search_add_and_remove(self) -> None:
        member = self.make_book(title="Already")
        self.make_book(title="Candidate")
        lst = self.make_list("Shelf", [member])
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        results = self.page.locator("#list-search-results")
        self.page.fill(".list-search input[name=q]", "Already")
        expect(results).to_contain_text("No matching books outside this list.")
        self.page.fill(".list-search input[name=q]", "Candidate")
        expect(results).to_contain_text("Candidate")
        results.get_by_role("button", name="add").click()
        expect(self.page.locator("#list-books [data-book-id]")).to_have_count(2)
        expect(results.get_by_role("button", name="add")).to_have_count(0)
        row = self.page.locator("#list-books [data-book-id]").last
        row.get_by_role("button", name="More actions").click()
        row.get_by_role("button", name="remove from list").click()
        expect(self.page.locator("#list-books [data-book-id]")).to_have_count(1)

    def test_a_failed_add_can_be_tried_again_from_its_row(self) -> None:
        self.make_book(title="Candidate")
        lst = self.make_list("Shelf", [self.make_book(title="Already")])
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.fill(".list-search input[name=q]", "Candidate")
        add = self.page.locator("#list-search-results").get_by_role("button", name="add")
        self.page.route("**/books/add", lambda route: route.fulfill(status=503, body="Try later"))
        add.click()
        expect(self.page.locator(".request-error")).to_be_visible()
        expect(add).to_be_visible()
        expect(add).to_be_focused()
        expect(self.page.locator(".list-search input[name=q]")).to_have_value("Candidate")

        self.page.unroute("**/books/add")
        add.click()
        expect(self.page.locator("#list-books [data-book-id]")).to_have_count(2)
        expect(add).to_have_count(0)
        with self.page.expect_response("**/move"):
            self.page.get_by_role("button", name="Move Candidate").press("ArrowUp")
        self.page.reload()
        expect(self.page.locator("#list-books [data-book-id] h4").first).to_contain_text("Candidate")

    def test_a_new_list_takes_the_next_books_without_a_reload(self) -> None:
        for title in ("Dune", "Emma"):
            self.make_book(title=title)
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.check("input[aria-label='Select Dune']")
        self.page.fill("input[name=new_list_name]", "Fresh")
        self.page.get_by_role("button", name="add to list").click()
        dune = self.page.locator(".book-cards-grid .event", has_text="Dune")
        expect(dune.locator(".list-chip")).to_have_text("Fresh")

        self.page.check("input[aria-label='Select Emma']")
        expect(self.page.locator("#list-picker option:checked")).to_have_text("Fresh")
        self.page.get_by_role("button", name="add to list").click()
        emma = self.page.locator(".book-cards-grid .event", has_text="Emma")
        expect(emma.locator(".list-chip")).to_have_text("Fresh")
        self.assertEqual(List.objects.get().assignments.count(), 2)
        self.assert_no_js_errors()

    def test_remove_last_book_shows_empty_state(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.get_by_role("button", name="More actions").click()
        self.page.get_by_role("button", name="remove from list").click()
        expect(self.page.locator("#list-books")).to_contain_text("This list is empty")

    def test_row_shows_sold_badge_and_other_lists(self) -> None:
        book = self.make_book(
            title="Gone",
            purchase_date=date(2024, 1, 1),
            sale_date=date(2024, 2, 1),
            sale_price=100,
        )
        lst = self.make_list("Shelf", [book])
        self.make_list("Elsewhere", [book])
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        row = self.page.locator("#list-books [data-book-id]")
        expect(row.locator(".sold-badge")).to_have_text("sold")
        expect(row.locator(".not-owned")).to_have_count(0)
        expect(row.locator("a", has_text="Elsewhere")).to_be_hidden()
        row.get_by_text("1 other list").click()
        expect(row.locator("a", has_text="Elsewhere")).to_be_visible()

    def test_drag_reorder_persists(self) -> None:
        books = [self.make_book(title=t) for t in ("One", "Two", "Three")]
        lst = self.make_list("Shelf", books)
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        rows = self.page.locator("#list-books [data-book-id]")
        expect(rows).to_have_count(3)
        with self.page.expect_response(re.compile(r"/move$")):
            rows.nth(2).locator(".drag-handle").drag_to(rows.nth(0))
        self.page.reload()
        order = [
            int(i)
            for i in self.page.locator("#list-books [data-book-id]").evaluate_all(
                "els => els.map(e => e.dataset.bookId)"
            )
        ]
        self.assertEqual(order[0], books[2].id)

    def test_back_link(self) -> None:
        lst = self.make_list("Shelf")
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.click("text=all lists")
        self.assertEqual(self.page.url, self.url(reverse("library:list_index")))


@browser_test
class TestBookNew(BrowserTestCase):
    def open_new(self) -> None:
        self.page.goto(self.url(reverse("library:book_new")))

    def uncheck_external(self) -> None:
        for name in ("collect_missing_attributes", "improve_description", "collect_works"):
            self.page.uncheck(f"input[name={name}]")

    def test_improve_description_disabled_without_api_key(self) -> None:
        with override_settings(OPENAI_API_KEY=""):
            self.open_new()
            self.page.click("summary")
            expect(self.page.locator("input[name=improve_description]")).to_be_disabled()
            expect(self.page.locator("input[name=improve_description]")).not_to_be_checked()

    def test_layout_and_defaults(self) -> None:
        with override_settings(OPENAI_API_KEY="test"):
            self.open_new()
        expect(self.page.locator("details")).not_to_have_attribute("open", re.compile(".*"))
        expect(self.page.locator("#id_title")).to_be_visible()
        expect(self.page.locator("#id_author")).to_be_hidden()
        self.page.click("summary")
        expect(self.page.locator("input[name=collect_missing_attributes]")).to_be_checked()
        expect(self.page.locator("input[name=improve_description]")).to_be_checked()
        expect(self.page.locator("input[name=collect_works]")).not_to_be_checked()

    def test_manual_submit_creates_book(self) -> None:
        self.open_new()
        self.uncheck_external()
        self.page.click("summary")
        self.page.fill("#id_title", "Hand Made")
        self.page.fill("#id_author", "Me")
        self.page.fill("#id_isbn", "978-0-306-40615-7")
        self.page.fill("#id_purchase_date", "2024-02-03")
        self.page.fill("#id_purchase_price", "15.00")
        self.page.click("input[value=submit]")
        self.page.wait_for_url(re.compile(r"/library/tasks/[0-9a-f]+$"))
        self.run_tasks_in_background()
        self.page.wait_for_url(re.compile(r"/library/books/\d+$"))
        book = Book.objects.get(title="Hand Made")
        self.assertEqual(book.isbn, "9780306406157")
        expect(self.page.locator(".event-list")).to_contain_text("03/02/2024")
        self.assertTrue(Book.objects.owned().filter(pk=book.pk).exists())

    def test_a_second_copy_takes_its_own_button_not_enter(self) -> None:
        self.make_book(title="First", isbn="9780306406157")
        self.open_new()
        self.uncheck_external()
        self.page.fill("#id_title", "Second")
        self.page.fill("#id_isbn", "9780306406157")
        self.page.click("input[value=submit]")
        expect(self.page.locator(".alert-warning")).to_contain_text("First")

        self.page.press("#id_title", "Enter")
        expect(self.page.locator(".alert-warning")).to_contain_text("First")
        self.assertTrue(self.page.url.endswith("/books/add"), self.page.url)

        self.page.get_by_role("button", name="add another copy").click()

        self.page.wait_for_url(re.compile(r"/library/tasks/[0-9a-f]+$"))

    def test_a_search_that_finds_nothing_offers_another_spelling(self) -> None:
        self.make_book(title="Письма из зимнего сада", author="Анна Орлова")
        self.page.goto(self.url(reverse("library:book_list") + "?search=Pisma+sada"))

        expect(self.page.locator("#no-results")).to_contain_text("Did you mean")
        self.page.get_by_role("link", name="Письма из зимнего сада").click()

        self.page.wait_for_url(re.compile(r"/library/books/\d+$"))

    def test_form_values_win_over_scraped(self) -> None:
        info = mock.Mock()
        info.as_dict.return_value = {"title": "Scraped", "author": "Scraped Author"}
        with mock.patch("library.services.book_creation.BookInfoProvider") as provider:
            provider.return_value.get_book_info.return_value = info
            self.open_new()
            self.page.uncheck("input[name=improve_description]")
            self.page.fill("#id_isbn", "9780306406157")
            self.page.click("summary")
            self.page.fill("#id_title", "Mine")
            self.page.click("input[value=submit]")
            self.page.wait_for_url(re.compile(r"/library/tasks/[0-9a-f]+$"))
            self.run_tasks_in_background()
            self.page.wait_for_url(re.compile(r"/library/books/\d+$"))
        book = Book.objects.get()
        self.assertEqual((book.title, book.author), ("Mine", "Scraped Author"))

    def test_invalid_form_rerenders_with_errors(self) -> None:
        self.open_new()
        self.uncheck_external()
        self.page.click("summary")
        self.page.evaluate("document.querySelector('form[method=post], form').noValidate = true")
        self.page.fill("#id_title", "Bad")
        self.page.fill("#id_image_link", "not a url")
        self.page.click("input[value=submit]")
        expect(self.page.locator(".errorlist")).not_to_have_count(0)
        self.assertEqual(Book.objects.count(), 0)

    def test_scraper_failure_shows_error(self) -> None:
        with mock.patch("library.services.book_creation.BookInfoProvider") as provider:
            provider.return_value.get_book_info.return_value = None
            self.open_new()
            self.page.uncheck("input[name=improve_description]")
            self.page.fill("#id_isbn", "9780306406157")
            self.page.click("input[value=submit]")
            self.page.wait_for_url(re.compile(r"/library/tasks/[0-9a-f]+$"))
            self.run_tasks_in_background()
            expect(self.page.locator("#task-error")).to_contain_text("failed to scrape")
        self.assertEqual(Book.objects.count(), 0)

    def test_long_task_shows_progress_then_redirects(self) -> None:
        release = threading.Event()
        info = mock.Mock()
        info.as_dict.return_value = {"title": "Slow Book", "author": "Patient"}

        def slow_lookup(*args: object, **kwargs: object) -> mock.Mock:
            release.wait(timeout=20)
            return info

        with mock.patch("library.services.book_creation.BookInfoProvider") as provider:
            provider.return_value.get_book_info.side_effect = slow_lookup
            self.open_new()
            self.page.uncheck("input[name=improve_description]")
            self.page.fill("#id_isbn", "9780306406157")
            self.page.click("input[value=submit]")
            self.page.wait_for_url(re.compile(r"/library/tasks/[0-9a-f]+$"))
            self.run_tasks_in_background()
            expect(self.page.locator("#task-progress")).to_contain_text("Working")
            self.assertEqual(Book.objects.count(), 0)
            release.set()
            self.page.wait_for_url(re.compile(r"/library/books/\d+$"))
        self.assertEqual(Book.objects.get().title, "Slow Book")

    def test_scanner_reports_camera_error(self) -> None:
        self.open_new()
        self.page.evaluate("() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(new Error('denied')); }")
        self.page.click("#scan-isbn-btn")
        expect(self.page.locator("#scan-result")).to_contain_text("type the ISBN instead")


# counts what the page asks the camera for, and keeps the streams to see whether they were stopped
CAMERA = """
window.asked = 0;
window.streams = [];
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = async (wanted) => {
  window.asked += 1;
  if (window.refuse) throw new DOMException("no", "NotAllowedError");
  const stream = await real(wanted);
  window.streams.push(stream);
  return stream;
};
"""
LIVE = "window.streams.flatMap(s => s.getTracks()).filter(t => t.readyState === 'live').length"


@browser_test
class TestIsbnScanner(BrowserTestCase):
    def open_scanner(self) -> None:
        self.page.add_init_script(CAMERA)
        self.page.goto(self.url(reverse("library:book_new")))
        self.button = self.page.locator("#scan-isbn-btn")

    def test_one_stream_a_start_and_none_left_after_stop(self) -> None:
        self.open_scanner()
        for round_ in (1, 2):
            self.button.click()
            expect(self.page.locator("#video")).to_be_visible()
            expect(self.page.locator("#scan-result")).to_contain_text("Point the camera")
            self.page.wait_for_timeout(300)
            self.assertEqual(self.page.evaluate("[window.asked, " + LIVE + "]"), [round_, 1])
            self.button.click()
            self.assertEqual(self.page.evaluate(LIVE), 0)
        self.assert_no_js_errors()

    def test_stopping_while_the_camera_opens_leaves_it_off(self) -> None:
        self.open_scanner()

        self.page.evaluate("const b = document.getElementById('scan-isbn-btn'); b.click(); b.click()")

        self.page.wait_for_function("window.streams.length === 1")
        self.page.wait_for_function(LIVE + " === 0")
        self.assertEqual(self.page.evaluate("window.asked"), 1)
        expect(self.button).to_have_text("scan isbn")

    def test_a_barcode_fills_the_isbn_and_stops_the_camera(self) -> None:
        self.open_scanner()
        self.page.evaluate("ZXing.BrowserCodeReader.prototype.decode = () => ({ text: '9780306406157' })")

        self.button.click()

        expect(self.page.locator("#id_isbn")).to_have_value("9780306406157")
        expect(self.button).to_have_text("scan isbn")
        self.assertEqual(self.page.evaluate(LIVE), 0)

    def test_a_refused_camera_says_so_and_can_be_tried_again(self) -> None:
        self.open_scanner()
        self.page.evaluate("window.refuse = true")
        self.button.click()
        expect(self.page.locator("#scan-result")).to_contain_text("wasn't allowed: type the ISBN instead")

        self.page.evaluate("window.refuse = false")
        self.button.click()

        expect(self.page.locator("#video")).to_be_visible()
