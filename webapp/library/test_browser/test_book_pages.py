from datetime import date

from django.contrib.auth.models import User
from django.urls import reverse
from playwright.sync_api import expect

from library.browser import BrowserTestCase, browser_test
from library.models import Book, List, Work
from library.tests.factories import read_work


@browser_test
class TestBookDetail(BrowserTestCase):
    def open_book(self, book: Book) -> None:
        self.page.goto(self.url(reverse("library:book_detail", args=[book.id])))

    def open_menu(self) -> None:
        self.page.get_by_role("button", name="More actions").click()

    def open_list_form(self) -> None:
        self.page.get_by_role("button", name="+ list").click()

    def test_metadata_and_placeholders(self) -> None:
        book = self.make_book(title="Dune", author="Frank Herbert", publisher="Chilton")
        self.open_book(book)
        body = self.page.locator("body")
        expect(body).to_contain_text("Dune")
        expect(body).to_contain_text("Publisher")
        expect(body).to_contain_text("Chilton")
        expect(body).not_to_contain_text("ISBN")
        expect(body).not_to_contain_text("--")

    def test_events_are_listed(self) -> None:
        book = self.make_book(
            purchase_date=date(2024, 1, 2),
            purchase_price=1250,
            sale_date=date(2024, 6, 3),
            sale_price=500,
        )
        self.make_review(book, rating=4)
        self.open_book(book)
        events = self.page.locator(".event-list")
        expect(events).to_contain_text("02/01/2024")
        expect(events).to_contain_text("12.50")
        expect(events).to_contain_text("03/06/2024")
        expect(events.locator("a", has_text="Read")).to_have_count(1)  # no notes: a read, not a review

    def test_action_links(self) -> None:
        book = self.make_book()
        self.open_book(book)
        self.open_menu()
        self.page.get_by_role("link", name="edit").click()
        self.assertTrue(self.page.url.endswith(f"/books/{book.id}/edit"))
        self.open_book(book)
        self.open_menu()
        self.page.get_by_role("link", name="works").click()
        self.assertIn("/works", self.page.url)

    def test_delete_confirm_dismissed_keeps_book(self) -> None:
        book = self.make_book()
        self.dismiss_dialogs()
        self.open_book(book)
        self.open_menu()
        self.page.get_by_role("button", name="delete").click()
        self.page.wait_for_timeout(300)
        self.assertTrue(Book.objects.filter(pk=book.pk).exists())

    def test_a_refused_delete_is_said_and_a_stale_edit_keeps_the_draft(self) -> None:
        book = self.make_book(title="Shared", number_of_pages=320)
        other = User.objects.create_user("other")
        self.make_review(book, user=other)
        self.accept_dialogs()
        self.open_book(book)
        self.open_menu()
        self.page.get_by_role("button", name="delete").click()
        expect(self.page.locator("#request-error")).to_contain_text("someone else")

        self.page.goto(self.url(reverse("library:book_edit", args=[book.pk])))
        self.page.get_by_label("Publisher").fill("Ace")
        book.number_of_pages = 375
        book.save()
        self.page.get_by_role("button", name="update").click()

        expect(self.page.get_by_role("alert").first).to_contain_text("nothing was saved")
        expect(self.page.get_by_label("Publisher")).to_have_value("Ace")
        expect(self.page.get_by_label("Number of pages")).to_have_value("375")

    def test_delete_accepted_removes_book(self) -> None:
        book = self.make_book(title="Doomed")
        self.accept_dialogs()
        self.open_book(book)
        self.open_menu()
        self.page.get_by_role("button", name="delete").click()
        self.page.wait_for_url(self.url(reverse("library:book_list")))
        self.assertFalse(Book.objects.filter(pk=book.pk).exists())

    def test_add_to_new_list(self) -> None:
        book = self.make_book()
        self.open_book(book)
        self.open_list_form()
        submit = self.page.get_by_role("button", name="add to list")
        expect(submit).to_be_disabled()
        self.page.fill("input[name=new_list_name]", "Fresh")
        submit.click()
        expect(self.page.locator("[aria-label='Remove from Fresh']")).to_have_count(1)
        self.assertEqual(List.objects.get(name="Fresh").assignments.count(), 1)

    def test_add_to_existing_list_hides_name_and_excludes_member_lists(self) -> None:
        book = self.make_book()
        self.make_list("Has it", [book])
        self.make_list("Other")
        self.open_book(book)
        self.open_list_form()
        options = self.page.locator("select[name=list_id] option").all_inner_texts()
        self.assertEqual(options, ["new list...", "Other"])
        self.page.select_option("select[name=list_id]", label="Other")
        expect(self.page.locator("input[name=new_list_name]")).to_be_hidden()
        self.page.get_by_role("button", name="add to list").click()
        expect(self.page.locator("[aria-label='Remove from Other']")).to_have_count(1)

    def test_remove_from_list(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        self.accept_dialogs()
        self.open_book(book)
        self.page.click("[aria-label='Remove from Shelf']")
        expect(self.page.locator("[aria-label='Remove from Shelf']")).to_have_count(0)
        self.assertEqual(lst.assignments.count(), 0)

    def test_works_card_progress(self) -> None:
        book = self.make_book(number_of_pages=200)
        read_work(Work.objects.create(book=book, title="Part one", number_of_pages=50), date(2024, 1, 1))
        Work.objects.create(book=book, title="Part two", number_of_pages=150)
        self.open_book(book)
        expect(self.page.locator("body")).to_contain_text("2 works")
        expect(self.page.locator("body")).to_contain_text("50 / 200 pages read (25%)")
        expect(self.page.locator(".list-group-item input[type=checkbox]")).to_have_count(0)

    def test_unknown_book_is_404(self) -> None:
        response = self.page.goto(self.url(reverse("library:book_detail", args=[99999])))
        assert response is not None
        self.assertEqual(response.status, 404)


@browser_test
class TestBookEdit(BrowserTestCase):
    def open_edit(self, book: Book) -> None:
        self.page.goto(self.url(reverse("library:book_edit", args=[book.id])))

    def test_form_prefilled_and_cancel(self) -> None:
        book = self.make_book(title="Dune", author="Herbert")
        self.open_edit(book)
        expect(self.page.locator("#id_title")).to_have_value("Dune")
        expect(self.page.locator("#id_author")).to_have_value("Herbert")
        self.page.get_by_role("button", name="cancel").click()
        self.assertTrue(self.page.url.endswith(f"/books/{book.id}"))

    def test_update_persists(self) -> None:
        book = self.make_book(title="Dune")
        self.open_edit(book)
        self.page.fill("#id_title", "Dune Messiah")
        self.page.click("input[value=update]")
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.id])))
        expect(self.page.locator("h1.bf-content-header-book-title")).to_have_text("Dune Messiah")

    def test_validation_errors(self) -> None:
        book = self.make_book(title="Dune", purchase_date=date(2024, 5, 1))
        cases = [
            ({"sale_date": "2024-06-01"}, "Sale date and sale price must be set together."),
            ({"sale_price": "1.00"}, "Sale date and sale price must be set together."),
            ({"sale_date": "2024-01-01", "sale_price": "100"}, "Sale date cannot be before the purchase date."),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                self.open_edit(book)
                for name, value in fields.items():
                    self.page.fill(f"#id_{name}", value)
                self.page.click("input[value=update]")
                expect(self.page.locator("body")).to_contain_text(message)
                self.assertTrue(self.page.url.endswith("/edit"))
                book.refresh_from_db()
                self.assertIsNone(book.sale_date)

    def test_sale_requires_purchase(self) -> None:
        book = self.make_book()
        self.open_edit(book)
        self.page.fill("#id_sale_date", "2024-06-01")
        self.page.fill("#id_sale_price", "100")
        self.page.click("input[value=update]")
        expect(self.page.locator("body")).to_contain_text("A book must be purchased before it can be sold.")

    def test_sale_makes_book_sold_in_list(self) -> None:
        book = self.make_book(title="Dune", purchase_date=date(2024, 1, 1), purchase_price=1000)
        self.open_edit(book)
        self.page.fill("#id_sale_date", "2024-06-01")
        self.page.fill("#id_sale_price", "500")
        self.page.click("input[value=update]")
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.id])))
        self.page.goto(self.url(reverse("library:book_list")))
        expect(self.page.locator(".book-cards-grid .event .sold-badge")).to_have_count(1)

    def test_field_errors(self) -> None:
        book = self.make_book()
        self.open_edit(book)
        self.page.fill("#id_image_link", "not a url")
        self.page.evaluate("document.querySelector('form').noValidate = true")
        self.page.click("input[value=update]")
        expect(self.page.locator(".errorlist")).not_to_have_count(0)
        self.assertTrue(self.page.url.endswith("/edit"))


@browser_test
class TestReviews(BrowserTestCase):
    def test_add_review_shows_in_event_list_and_card(self) -> None:
        book = self.make_book(title="Dune")
        self.page.goto(self.url(reverse("library:review_add", args=[book.id])))
        self.page.fill("#id_date_read", "2024-03-04")
        self.page.fill("#id_rating", "4")
        self.page.fill("#id_review", "Great")
        self.page.get_by_role("button", name="log it").click()
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.id])))
        expect(self.page.locator(".event-list")).to_contain_text("04/03/2024")
        self.page.goto(self.url(reverse("library:book_list") + "?search=%23read"))
        expect(self.page.locator(".book-cards-grid .event")).to_have_count(1)

    def test_log_a_reread_and_remove_only_that_one(self) -> None:
        book = self.make_book(title="Dune")
        detail = self.url(reverse("library:book_detail", args=[book.id]))
        self.page.goto(detail)
        for name in ("log a read", "log a reread"):
            self.page.get_by_role("button", name=name, exact=True).click()
            self.page.get_by_role("button", name="log it").click()
            self.page.wait_for_url(detail)
        first = book.reviews.last()
        remove = self.page.get_by_role("button", name="remove the read of")
        expect(remove).to_have_count(2)
        self.assert_accessible()

        self.page.once("dialog", lambda dialog: dialog.dismiss())
        remove.first.click()
        self.assertEqual(book.reviews.count(), 2)
        self.page.once("dialog", lambda dialog: dialog.accept())
        remove.first.click()
        expect(remove).to_have_count(1)
        self.assertEqual(book.reviews.get(), first)

    def test_edit_review_via_event_link(self) -> None:
        book = self.make_book()
        self.make_review(book, rating=3, review="Okay")
        self.page.goto(self.url(reverse("library:book_detail", args=[book.id])))
        self.page.get_by_role("link", name="Review of").click()
        expect(self.page.locator("#id_review")).to_have_value("Okay")
        self.page.fill("#id_review", "Better on reread")
        self.page.get_by_role("button", name="save").click()
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.id])))
        self.assertEqual(book.reviews.get().review, "Better on reread")

    def test_rating_bounds_enforced_by_browser(self) -> None:
        book = self.make_book()
        self.page.goto(self.url(reverse("library:review_add", args=[book.id])))
        self.page.fill("#id_date_read", "2024-03-04")
        self.page.fill("#id_rating", "9")
        self.page.get_by_role("button", name="log it").click()
        self.assertIn("/reviews/add", self.page.url)
        self.assertEqual(book.reviews.count(), 0)

    def test_cancel_returns_to_book(self) -> None:
        book = self.make_book()
        self.page.goto(self.url(reverse("library:review_add", args=[book.id])))
        self.page.get_by_role("button", name="cancel").click()
        self.assertTrue(self.page.url.endswith(f"/books/{book.id}"))


@browser_test
class TestWorks(BrowserTestCase):
    def open_works(self, book: Book) -> None:
        self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))

    def test_add_work_and_reset_form(self) -> None:
        book = self.make_book()
        self.open_works(book)
        expect(self.page.locator("#works-container")).to_contain_text("No works added yet")
        self.page.fill("input[name=title]", "Part one")
        self.page.fill("input[name=number_of_pages]", "30")
        self.page.get_by_role("button", name="Add Work").click()
        expect(self.page.locator("#works-container .list-group-item")).to_have_count(1)
        expect(self.page.locator("input[name=title]")).to_have_value("")
        self.assertEqual(book.works.get().number_of_pages, 30)

    def test_add_without_title_shows_error(self) -> None:
        book = self.make_book()
        self.open_works(book)
        self.page.evaluate("document.querySelector('input[name=title]').required = false")
        self.page.get_by_role("button", name="Add Work").click()
        expect(self.page.locator("#works-container .text-danger")).to_contain_text("required")
        self.assertEqual(book.works.count(), 0)

    def test_ticking_works_on_the_book_page(self) -> None:
        book = self.make_book(title="Tales", number_of_pages=100)
        works = [Work.objects.create(book=book, title=title, number_of_pages=40) for title in ("One", "Two")]
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("library:book_detail", args=[book.id])))
        self.page.locator(".book-works summary").press("Enter")
        self.assert_accessible()
        progress, pill = self.page.locator("#works-progress"), self.page.locator("#read-status")
        expect(progress).to_contain_text("0 / 100 pages")

        one = self.page.get_by_role("checkbox", name="One")
        one.focus()
        self.page.keyboard.press("Space")
        expect(progress).to_contain_text("40 / 100 pages read (40%)")
        expect(pill).to_have_text("started")
        expect(one).to_be_focused()
        expect(self.page.locator(".works-finish")).to_be_empty()

        day = self.page.get_by_label("Day you read One")
        expect(day).to_have_value(date.today().isoformat())
        # htmx listens to a swapped in field a moment after it shows
        self.page.wait_for_function(
            "id => document.getElementById(id)['htmx-internal-data']?.listenerInfos", arg=f"work-{works[0].id}-date"
        )
        with self.page.expect_response("**/date-read"):
            day.fill("2024-05-01")
        expect(day).to_be_focused()

        self.page.get_by_text("Two").click()  # the label
        expect(progress).to_contain_text("(80%)")
        self.assert_accessible()
        one.uncheck()
        expect(progress).to_contain_text("(40%)")
        expect(day).to_have_count(0)
        one.check()
        self.page.get_by_role("link", name="Finish the book").click()
        expect(self.page.locator("#id_date_read")).to_have_value(date.today().isoformat())
        self.assertEqual([work.reads.count() for work in works], [1, 1])
        self.assertEqual(book.reviews.count(), 0)
        self.assert_no_js_errors()

    def test_a_refused_tick_is_taken_back(self) -> None:
        book = self.make_book()
        Work.objects.create(book=book, title="One")
        self.page.goto(self.url(reverse("library:book_detail", args=[book.id])))
        self.page.locator(".book-works summary").click()
        self.page.route("**/works/*/read", lambda route: route.fulfill(status=500, body="no"))
        self.page.get_by_role("checkbox", name="One").click()
        expect(self.page.locator("#request-error")).to_contain_text("no")
        expect(self.page.get_by_role("checkbox", name="One")).not_to_be_checked()

    def test_update_pages_persists(self) -> None:
        book = self.make_book()
        work = Work.objects.create(book=book, title="Part one")
        self.open_works(book)
        field = self.page.locator(f"#work-{work.id} input[name=number_of_pages]")
        with self.page.expect_response("**/pages*"):
            field.fill("77")
            field.press("Tab")
        work.refresh_from_db()
        self.assertEqual(work.number_of_pages, 77)

    def test_delete_work_dismissed_keeps_it(self) -> None:
        book = self.make_book()
        Work.objects.create(book=book, title="Part one")
        self.open_works(book)
        self.dismiss_dialogs()
        self.page.click("button[aria-label='delete Part one']")
        self.page.wait_for_timeout(300)
        self.assertEqual(book.works.count(), 1)

    def test_delete_work_accepted_removes_it(self) -> None:
        book = self.make_book()
        work = Work.objects.create(book=book, title="Part one")
        self.open_works(book)
        self.accept_dialogs()
        self.page.click("button[aria-label='delete Part one']")
        expect(self.page.locator(f"#work-{work.id}")).to_have_count(0)
        self.assertEqual(book.works.count(), 0)
