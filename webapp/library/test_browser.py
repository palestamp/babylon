import re
from datetime import date, timedelta
from unittest import mock
from urllib.parse import quote, unquote

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import FilePayload, Locator, expect

from library.browser import BLANK_PNG, BrowserTestCase, browser_test
from library.models import Book, List, Work
from library.services.works_researcher import WorkCandidate


@browser_test
class TestAuth(BrowserTestCase):
    def test_anonymous_redirected_to_login(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        urls = [
            reverse("library:book_list"),
            reverse("library:book_detail", args=[book.id]),
            reverse("library:book_edit", args=[book.id]),
            reverse("library:book_new"),
            reverse("library:list_index"),
            reverse("library:list_detail", args=[lst.id]),
            reverse("library:library_cost_graph"),
        ]
        self.page.context.clear_cookies()
        for path in urls:
            with self.subTest(path=path):
                self.page.goto(self.url(path))
                self.assertIn("/accounts/login/", self.page.url)
                self.assertIn("next=", self.page.url)

    def test_login_success_lands_on_home(self) -> None:
        self.assertEqual(self.page.url, self.url("/"))
        expect(self.page.locator("body")).to_contain_text(f"Hi {self.username}")

    def test_invalid_login_shows_error(self) -> None:
        self.page.context.clear_cookies()
        self.page.goto(self.url("/accounts/login/"))
        self.page.fill("input[name=username]", self.username)
        self.page.fill("input[name=password]", "wrong")
        self.page.click("[type=submit]")
        self.assertIn("/accounts/login/", self.page.url)
        expect(self.page.locator("body")).to_contain_text("correct")

    def test_next_is_honoured_after_login(self) -> None:
        self.page.context.clear_cookies()
        target = reverse("library:list_index")
        self.page.goto(self.url(target))
        self.page.fill("input[name=username]", self.username)
        self.page.fill("input[name=password]", self.password)
        self.page.click("[type=submit]")
        self.page.wait_for_url(self.url(target))

    def test_logout_requires_login_again(self) -> None:
        self.page.goto(self.url("/"))
        self.page.click("text=Log Out")
        self.page.wait_for_load_state()
        self.page.goto(self.url(reverse("library:book_list")))
        self.assertIn("/accounts/login/", self.page.url)

    def test_graphql_api_uses_token_auth_not_login_redirect(self) -> None:
        self.page.context.clear_cookies()
        response = self.page.request.get(
            self.url(reverse("library:graphql")), max_redirects=0
        )
        self.assertEqual(response.status, 401)


@browser_test
class TestShell(BrowserTestCase):
    def test_tab_navigation_and_active_tab(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        pages = [
            ("books", reverse("library:book_list"), "books"),
            ("lists", reverse("library:list_index"), "lists"),
            ("add", reverse("library:book_new"), "add"),
            ("graphs", reverse("library:library_cost_graph"), "graphs"),
            ("list detail", reverse("library:list_detail", args=[lst.id]), "lists"),
        ]
        for name, path, tab in pages:
            with self.subTest(page=name):
                self.page.goto(self.url(path))
                active = self.page.locator("ul.nav.nav-tabs a.active")
                expect(active).to_have_count(1)
                expect(active).to_have_text(tab)
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.click("ul.nav.nav-tabs >> text=lists")
        self.assertEqual(self.page.url, self.url(reverse("library:list_index")))

    def test_pages_have_no_js_errors(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        for path in [
            reverse("library:book_list"),
            reverse("library:book_detail", args=[book.id]),
            reverse("library:book_edit", args=[book.id]),
            reverse("library:book_new"),
            reverse("library:list_index"),
            reverse("library:list_detail", args=[lst.id]),
            reverse("library:library_cost_graph"),
        ]:
            self.page.goto(self.url(path))
            self.page.wait_for_load_state("networkidle")
        self.assert_no_js_errors()


@browser_test
class TestBookList(BrowserTestCase):
    def open_list(self, search: str = "") -> None:
        path = reverse("library:book_list")
        self.page.goto(self.url(f"{path}?search={quote(search)}" if search else path))

    def card(self, title: str) -> Locator:
        return self.page.locator(".book-cards-grid .event", has_text=title)

    def test_card_shows_book_data(self) -> None:
        self.make_book(title="Dune", author="Frank Herbert", first_publish_year=1965)
        self.open_list()
        card = self.card("Dune")
        expect(card).to_have_count(1)
        expect(card).to_contain_text("Frank Herbert")
        expect(card).to_contain_text("1965")
        expect(card.locator("a", has_text="Dune")).to_have_attribute("href", re.compile(r"/library/books/\d+"))

    def test_ownership_styling(self) -> None:
        self.make_book(title="Owned", purchase_date=date(2024, 1, 1), purchase_price=1000)
        self.make_book(title="Wishlist")
        self.make_book(
            title="Gone",
            purchase_date=date(2024, 1, 1),
            purchase_price=1000,
            sale_date=date(2024, 6, 1),
            sale_price=500,
        )
        self.open_list()
        expect(self.card("Owned")).not_to_have_class(re.compile("book-not-owned"))
        expect(self.card("Wishlist")).to_have_class(re.compile("book-not-owned"))
        expect(self.card("Gone")).to_have_class(re.compile("book-not-owned"))
        expect(self.card("Gone").locator(".sold-badge")).to_have_text("sold")
        expect(self.card("Owned").locator(".sold-badge")).to_have_count(0)

    def test_search_filters_without_changing_url(self) -> None:
        self.make_book(title="Dune")
        self.make_book(title="Emma")
        self.open_list()
        url = self.page.url
        self.page.fill("#search-input", "Dune")
        expect(self.card("Emma")).to_have_count(0)
        expect(self.card("Dune")).to_have_count(1)
        self.assertEqual(self.page.url, url)

    def test_search_param_prefills_and_filters(self) -> None:
        self.make_book(title="Dune")
        self.make_book(title="Emma")
        self.open_list("Emma")
        expect(self.page.locator("#search-input")).to_have_value("Emma")
        expect(self.card("Dune")).to_have_count(0)
        expect(self.card("Emma")).to_have_count(1)

    def test_search_shows_the_matching_part_of_the_description(self) -> None:
        self.make_book(title="Moby", description="Call me Ishmael. " * 30 + "Then the narwhal surfaced.")
        self.make_book(title="Emma", description="A novel of manners.")
        self.open_list()
        self.page.fill("#search-input", "narwhal")
        expect(self.card("Emma")).to_have_count(0)
        expect(self.card("Moby").locator(".search-snippet mark")).to_have_text("narwhal")

    def test_slash_focuses_search(self) -> None:
        self.make_book()
        self.open_list()
        self.page.keyboard.press("/")
        expect(self.page.locator("#search-input")).to_be_focused()

    def test_search_syntax(self) -> None:
        self.make_book(title="Owned", author="Ann Lee", purchase_date=date(2024, 1, 1), language_code="en")
        self.make_book(title="Wish", author="Bob Ray", language_code="ru")
        self.make_book(
            title="Gone",
            author="Ann Lee",
            purchase_date=date(2024, 1, 1),
            sale_date=date(2024, 2, 1),
            sale_price=100,
        )
        cases = {
            "#own": {"Owned"},
            "#sold": {"Gone"},
            "#ru": {"Wish"},
            '#author:"Ann Lee"': {"Owned", "Gone"},
            "Wish | Gone": {"Wish", "Gone"},
            "#author:\"Ann Lee\" & ~#sold": {"Owned"},
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.open_list()
                self.page.fill("#search-input", query)
                self.page.wait_for_function(
                    "n => document.querySelectorAll('.book-cards-grid .event').length === n",
                    arg=len(expected),
                )
                shown = {t for t in ("Owned", "Wish", "Gone") if self.card(t).count()}
                self.assertEqual(shown, expected)

    def test_sort_by_title_ignores_articles(self) -> None:
        for t in ("The Zebra", "An Apple", "Mango"):
            self.make_book(title=t)
        self.open_list("#by:title #asc")
        links = self.page.locator(".book-cards-grid .event a[href*='/library/books/']:not(:has(img))")
        self.page.wait_for_selector(".book-cards-grid .event")
        texts = [t for t in links.all_inner_texts() if t.strip()]
        self.assertEqual(texts[:3], ["An Apple", "Mango", "The Zebra"])

    def test_infinite_scroll_loads_next_page(self) -> None:
        for i in range(55):
            self.make_book(title=f"Book {i:02d}")
        self.open_list("#by:title #asc")
        grid = self.page.locator(".book-cards-grid .event")
        expect(grid).to_have_count(51)
        grid.last.scroll_into_view_if_needed()
        expect(grid).to_have_count(55)

    def test_selection_bar_creates_list(self) -> None:
        self.make_book(title="Dune")
        self.make_book(title="Emma")
        self.open_list()
        bar = self.page.locator("form.selection-bar")
        expect(bar).to_be_hidden()
        self.page.check("input[aria-label='Select Dune']")
        self.page.check("input[aria-label='Select Emma']")
        expect(bar).to_contain_text("2 selected")
        submit = bar.get_by_role("button", name="add to list")
        expect(submit).to_be_disabled()
        self.page.fill("input[name=new_list_name]", "Favourites")
        expect(submit).to_be_enabled()
        submit.click()
        expect(self.page.locator("#list-add-result")).to_contain_text("Added 2 books")
        expect(bar).to_be_hidden()
        self.page.goto(self.url(reverse("library:list_index")))
        expect(self.page.locator(".list-card")).to_contain_text("Favourites")
        expect(self.page.locator(".list-card")).to_contain_text("2 books")

    def test_selection_clear(self) -> None:
        self.make_book(title="Dune")
        self.open_list()
        self.page.check("input[aria-label='Select Dune']")
        self.page.get_by_role("button", name="clear").click()
        expect(self.page.locator("form.selection-bar")).to_be_hidden()
        expect(self.page.locator("input[aria-label='Select Dune']")).not_to_be_checked()


@browser_test
class TestMoreFilters(BrowserTestCase):
    def test_more_panel_opens_and_filters(self) -> None:
        self.make_book(title="Slim", number_of_pages=100, purchase_date=date(2024, 1, 1))
        self.make_book(title="Brick", number_of_pages=900, purchase_date=date(2024, 1, 1))
        self.page.goto(self.url(reverse("library:book_list")))
        panel = self.page.locator(".more-filters-panel")
        expect(panel).to_be_hidden()
        self.page.get_by_role("button", name="more").click()
        expect(panel).to_be_visible()
        self.page.get_by_role("link", name="short unread").click()
        self.page.wait_for_url("**search=*")
        expect(self.page.locator(".book-cards-grid")).to_contain_text("Slim")
        expect(self.page.locator(".book-cards-grid")).not_to_contain_text("Brick")
        expect(self.page.get_by_role("button", name="short unread")).to_be_visible()

    def test_more_panel_closes_on_escape_and_outside_click(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        panel = self.page.locator(".more-filters-panel")
        self.page.get_by_role("button", name="more").click()
        self.page.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        self.page.get_by_role("button", name="more").click()
        self.page.mouse.click(5, 400)
        expect(panel).to_be_hidden()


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
        expect(events.locator("a", has_text="Review")).to_have_count(1)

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
        Work.objects.create(book=book, title="Part one", read=True, number_of_pages=50, date_read=date(2024, 1, 1))
        Work.objects.create(book=book, title="Part two", read=False, number_of_pages=150)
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
            ({"sale_price": "100"}, "Sale date and sale price must be set together."),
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
        self.page.click("input[value=update]")
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.id])))
        expect(self.page.locator(".event-list")).to_contain_text("04/03/2024")
        self.page.goto(self.url(reverse("library:book_list") + "?search=%23read"))
        expect(self.page.locator(".book-cards-grid .event")).to_have_count(1)

    def test_edit_review_via_event_link(self) -> None:
        book = self.make_book()
        self.make_review(book, rating=3, review="Okay")
        self.page.goto(self.url(reverse("library:book_detail", args=[book.id])))
        self.page.click(".event-list >> text=Review")
        expect(self.page.locator("#id_review")).to_have_value("Okay")
        self.page.fill("#id_review", "Better on reread")
        self.page.click("input[value=update]")
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.id])))
        self.assertEqual(book.reviews.get().review, "Better on reread")

    def test_rating_bounds_enforced_by_browser(self) -> None:
        book = self.make_book()
        self.page.goto(self.url(reverse("library:review_add", args=[book.id])))
        self.page.fill("#id_date_read", "2024-03-04")
        self.page.fill("#id_rating", "9")
        self.page.click("input[value=update]")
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

    def test_toggle_read(self) -> None:
        book = self.make_book()
        work = Work.objects.create(book=book, title="Part one")
        self.open_works(book)
        item = self.page.locator(f"#work-{work.id}")
        item.locator("button[title='Toggle read status']").click()
        expect(item.locator("input[type=checkbox]")).to_be_checked()
        expect(item.locator("input[name=date_read]")).to_have_value(date.today().isoformat())
        item.locator("button[title='Toggle read status']").click()
        expect(item.locator("input[type=checkbox]")).not_to_be_checked()
        expect(item.locator("input[name=date_read]")).to_have_value("")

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
        self.page.click("button[title='Delete work']")
        self.page.wait_for_timeout(300)
        self.assertEqual(book.works.count(), 1)

    def test_delete_work_accepted_removes_it(self) -> None:
        book = self.make_book()
        work = Work.objects.create(book=book, title="Part one")
        self.open_works(book)
        self.accept_dialogs()
        self.page.click("button[title='Delete work']")
        expect(self.page.locator(f"#work-{work.id}")).to_have_count(0)
        self.assertEqual(book.works.count(), 0)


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
        self.page.fill(".list-toolbar input[name=name]", "New")
        self.page.get_by_role("button", name="rename").click()
        expect(self.page.locator(".list-toolbar input[name=name]")).to_have_value("New")
        lst.refresh_from_db()
        self.assertEqual(lst.name, "New")

    def test_rename_blank_keeps_name(self) -> None:
        lst = self.make_list("Keep")
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.evaluate("document.querySelector('.list-toolbar input[name=name]').required = false")
        self.page.fill(".list-toolbar input[name=name]", "")
        self.page.get_by_role("button", name="rename").click()
        expect(self.page.locator(".text-danger")).to_be_visible()
        lst.refresh_from_db()
        self.assertEqual(lst.name, "Keep")

    def test_delete_list_from_detail(self) -> None:
        lst = self.make_list("Doomed")
        self.accept_dialogs()
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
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
        self.page.locator("#list-books [data-book-id]").last.get_by_role("button", name="remove").click()
        expect(self.page.locator("#list-books [data-book-id]")).to_have_count(1)

    def test_remove_last_book_shows_empty_state(self) -> None:
        book = self.make_book()
        lst = self.make_list("Shelf", [book])
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        self.page.get_by_role("button", name="remove").click()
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
        expect(row).to_contain_text("also in lists")
        expect(row.locator("a", has_text="Elsewhere")).to_have_count(1)

    def test_drag_reorder_persists(self) -> None:
        books = [self.make_book(title=t) for t in ("One", "Two", "Three")]
        lst = self.make_list("Shelf", books)
        self.page.goto(self.url(reverse("library:list_detail", args=[lst.id])))
        rows = self.page.locator("#list-books [data-book-id]")
        expect(rows).to_have_count(3)
        rows.nth(2).locator(".drag-handle").drag_to(rows.nth(0))
        self.page.wait_for_timeout(500)
        self.page.reload()
        order = [int(i) for i in self.page.locator("#list-books [data-book-id]").evaluate_all("els => els.map(e => e.dataset.bookId)")]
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
        expect(self.page.locator("#id_title")).to_be_hidden()
        self.page.click("summary")
        expect(self.page.locator("#id_title")).to_be_visible()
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
        self.page.fill("#id_purchase_price", "1500")
        self.page.click("input[value=submit]")
        self.page.wait_for_url(re.compile(r"/library/books/\d+$"))
        book = Book.objects.get(title="Hand Made")
        self.assertEqual(book.isbn, "9780306406157")
        expect(self.page.locator(".event-list")).to_contain_text("03/02/2024")
        self.assertTrue(Book.objects.owned().filter(pk=book.pk).exists())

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
            expect(self.page.locator(".alert-warning")).to_contain_text("failed to scrape")
        self.assertEqual(Book.objects.count(), 0)

    def test_scanner_reports_camera_error(self) -> None:
        self.open_new()
        self.page.evaluate(
            "() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(new Error('denied')); }"
        )
        self.page.click("#scan-isbn-btn")
        expect(self.page.locator("#scan-result")).to_contain_text("Error accessing camera")


@browser_test
class TestGraphs(BrowserTestCase):
    CHARTS = [
        "chart-library-total-cost",
        "chart-library-total-books",
        "chart-reading-per-year",
        "chart-books-bought-per-year",
        "chart-monthly-pages",
        "chart-projected-finish",
        "chart-backlog-flow",
    ]

    def open_graphs(self) -> None:
        self.page.goto(self.url(reverse("library:library_cost_graph")))

    def card_value(self, title: str) -> str:
        card = self.page.locator(".card", has=self.page.locator("h6", has_text=title))
        return card.first.inner_text()

    def seed(self) -> None:
        today = date.today()
        read = self.make_book(
            title="Read",
            purchase_date=today - timedelta(days=300),
            purchase_price=1000,
            number_of_pages=100,
        )
        self.make_review(read, date_read=today - timedelta(days=250))
        self.make_book(
            title="Unread",
            purchase_date=today - timedelta(days=200),
            purchase_price=2000,
            number_of_pages=300,
        )
        self.make_book(
            title="Sold",
            purchase_date=today - timedelta(days=150),
            purchase_price=3000,
            sale_date=today - timedelta(days=100),
            sale_price=500,
        )

    def test_stat_cards(self) -> None:
        self.seed()
        self.open_graphs()
        expect(self.page.locator(".card h6")).to_have_count(9)
        self.assertIn("55", self.card_value("Total Spent"))
        self.assertIn("2", self.card_value("Library Size"))
        self.assertIn("1", self.card_value("Books Read"))
        self.assertIn("20", self.card_value("Unread Value"))
        self.assertIn("1", self.card_value("Sold"))

    def test_charts_render(self) -> None:
        self.seed()
        self.open_graphs()
        for chart in self.CHARTS:
            with self.subTest(chart=chart):
                svg = self.page.locator(f"#{chart} svg, #{chart} canvas").first
                expect(svg).to_be_visible()
                box = svg.bounding_box()
                assert box is not None
                self.assertGreater(box["width"], 50)
                self.assertGreater(box["height"], 50)
        self.assert_no_js_errors()

    def test_marks_open_their_books(self) -> None:
        self.seed()
        marks = {
            "chart-reading-per-year": 'path[aria-roledescription="bar"]',
            "chart-books-bought-per-year": 'path[aria-roledescription="bar"]',
            "chart-backlog-flow": 'path[aria-roledescription="bar"]',
            "chart-monthly-pages": 'path[aria-roledescription="rect mark"][aria-label*="Pages: "]:not([aria-label*="Pages: 0;"])',
        }
        for chart, selector in marks.items():
            with self.subTest(chart=chart):
                self.open_graphs()
                bars = self.page.locator(f"#{chart} svg {selector}")
                # the books panel comes first in the yearly chart; the pages panel isn't linked
                (bars.first if chart == "chart-reading-per-year" else bars.last).click()
                self.page.wait_for_url(re.compile(r"/library/\?search="))
                self.assertRegex(unquote(self.page.url), r"search=#id:\d+(,\d+)* #by:title")
                expect(self.page.locator("body")).to_contain_text(re.compile("Read|Sold"))

    def test_empty_library(self) -> None:
        self.open_graphs()
        expect(self.page.locator(".card h6")).to_have_count(9)
        self.assert_no_js_errors()


@browser_test
class TestLayout(BrowserTestCase):
    def seed(self) -> tuple[Book, List]:
        books = [self.make_book(title=f"Book {i}", author="Author", description="word " * 80) for i in range(6)]
        return books[0], self.make_list("Shelf", books[:2])

    def paths(self) -> dict[str, str]:
        book, lst = self.seed()
        return {
            "list": reverse("library:book_list"),
            "detail": reverse("library:book_detail", args=[book.id]),
            "edit": reverse("library:book_edit", args=[book.id]),
            "new": reverse("library:book_new"),
            "review": reverse("library:review_add", args=[book.id]),
            "works": reverse("library:works_manage", args=[book.id]),
            "lists": reverse("library:list_index"),
            "list detail": reverse("library:list_detail", args=[lst.id]),
            "graphs": reverse("library:library_cost_graph"),
        }

    def test_no_horizontal_overflow(self) -> None:
        paths = self.paths()
        for viewport in ("mobile", "tablet", "laptop", "desktop"):
            self.set_viewport(viewport)
            for name, path in paths.items():
                with self.subTest(viewport=viewport, page=name):
                    self.page.goto(self.url(path))
                    self.page.wait_for_load_state("networkidle")
                    overflow = self.page.evaluate(
                        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                    )
                    self.assertLessEqual(overflow, 0)

    def card_columns(self) -> int:
        xs = self.page.locator(".book-cards-grid .event").evaluate_all(
            "els => [...new Set(els.map(e => Math.round(e.getBoundingClientRect().x)))]"
        )
        return len(xs)

    def test_book_grid_columns(self) -> None:
        self.seed()
        cases = [(375, 2), (599, 2), (600, 2), (1049, 2), (1050, 3), (1440, 3)]
        for width, columns in cases:
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.page.goto(self.url(reverse("library:book_list")))
                self.page.wait_for_selector(".book-cards-grid .event")
                self.assertEqual(self.card_columns(), columns)

    def test_stat_cards_per_row(self) -> None:
        cases = [(375, 2), (991, 2), (992, 4), (1440, 4)]
        for width, per_row in cases:
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.page.goto(self.url(reverse("library:library_cost_graph")))
                ys = self.page.locator(".card.h-100").evaluate_all(
                    "els => els.map(e => Math.round(e.getBoundingClientRect().y))"
                )
                self.assertEqual(ys.count(ys[0]), per_row)

    def test_chart_cards_side_by_side_from_lg(self) -> None:
        for width, side_by_side in ((800, False), (1440, True)):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.page.goto(self.url(reverse("library:library_cost_graph")))
                first, second = (
                    self.page.locator(".chart-card").nth(i).bounding_box() for i in (0, 1)
                )
                assert first is not None and second is not None
                self.assertEqual(abs(first["y"] - second["y"]) < 5, side_by_side)

    def test_selection_bar_is_fixed_at_bottom(self) -> None:
        self.seed()
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.check("input[aria-label='Select Book 0']")
        bar = self.page.locator("form.selection-bar")
        expect(bar).to_be_visible()
        box = bar.bounding_box()
        assert box is not None
        self.assertGreater(box["y"] + box["height"], 770)
        self.page.mouse.wheel(0, 2000)
        self.page.wait_for_timeout(200)
        box_after = bar.bounding_box()
        assert box_after is not None
        self.assertEqual(round(box["y"]), round(box_after["y"]))

    def test_sold_badge_clears_checkbox(self) -> None:
        self.make_book(
            title="The Software Architect Elevator",
            purchase_date=date(2024, 1, 1),
            sale_date=date(2024, 2, 1),
            sale_price=100,
        )
        for viewport in ("mobile", "desktop"):
            with self.subTest(viewport=viewport):
                self.set_viewport(viewport)
                self.page.goto(self.url(reverse("library:book_list")))
                badge = self.page.locator(".sold-badge").bounding_box()
                checkbox = self.page.locator(".book-select").bounding_box()
                assert badge is not None and checkbox is not None
                self.assertGreaterEqual(checkbox["x"] - (badge["x"] + badge["width"]), 12)

    def test_long_text_stays_inside_card(self) -> None:
        self.make_book(title="W" * 120, author="A" * 80, description="x" * 300)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("library:book_list")))
        card = self.page.locator(".book-cards-grid .event").first
        card_box = card.bounding_box()
        assert card_box is not None
        right = self.page.evaluate(
            "el => Math.max(...[...el.querySelectorAll('h4, p a')].map(c => c.getBoundingClientRect().right))",
            card.element_handle(),
        )
        self.assertLessEqual(right, card_box["x"] + card_box["width"] + 1)

    def test_card_min_height_with_missing_image(self) -> None:
        self.make_book(title="No Cover")
        self.page.route("**/thumbnail*", lambda r: r.abort())
        self.page.route("**/pictures.abebooks.com/**", lambda r: r.abort())
        self.page.goto(self.url(reverse("library:book_list")))
        box = self.page.locator(".book-cards-grid .event").first.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 170)  # min-height: 11em

    def test_forms_fit_on_mobile(self) -> None:
        book, _ = self.seed()
        self.set_viewport("mobile")
        for path in (
            reverse("library:book_edit", args=[book.id]),
            reverse("library:review_add", args=[book.id]),
            reverse("library:book_new"),
        ):
            with self.subTest(path=path):
                self.page.goto(self.url(path))
                widths = self.page.locator("form input:visible, form textarea:visible").evaluate_all(
                    "els => els.map(e => e.getBoundingClientRect().right)"
                )
                self.assertTrue(all(w <= 375 for w in widths))


@browser_test
class TestCrossCutting(BrowserTestCase):
    def test_get_does_not_delete_book(self) -> None:
        book = self.make_book()
        response = self.page.request.get(self.url(reverse("library:book_delete", args=[book.id])))
        self.assertEqual(response.status, 405)
        self.assertTrue(Book.objects.filter(pk=book.pk).exists())

    def test_htmx_post_without_csrf_header_is_rejected(self) -> None:
        book = self.make_book()
        self.make_list("Shelf")
        self.page.goto(self.url(reverse("library:book_detail", args=[book.id])))
        self.page.evaluate("document.body.setAttribute('hx-headers', '{}')")
        self.page.get_by_role("button", name="+ list").click()
        self.page.fill("input[name=new_list_name]", "Nope")
        with self.page.expect_response("**/lists/add*") as response:
            self.page.get_by_role("button", name="add to list").click()
        self.assertEqual(response.value.status, 403)
        self.assertFalse(List.objects.filter(name="Nope").exists())

    def test_blank_new_list_from_selection_bar_changes_nothing(self) -> None:
        self.make_book(title="Dune")
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.check("input[aria-label='Select Dune']")
        self.assertEqual(List.objects.count(), 0)
        expect(self.page.get_by_role("button", name="add to list")).to_be_disabled()

    def test_checkboxes_and_inputs_are_labelled(self) -> None:
        self.make_book(title="Dune")
        self.page.goto(self.url(reverse("library:book_list")))
        unlabelled = self.page.locator(
            "input:not([type=hidden]):not([aria-label]):not([placeholder]):not([id])"
        )
        expect(unlabelled).to_have_count(0)

    def test_find_works_preview_and_import(self) -> None:
        book = self.make_book(title="Collected")
        Work.objects.create(book=book, title="Existing", number_of_pages=10)
        candidates = [WorkCandidate("Existing", 10), WorkCandidate("Fresh", 20)]
        with mock.patch("library.views.find_works", return_value=(candidates, None)):
            self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
            self.page.get_by_role("button", name="Find works").click()
            rows = self.page.locator("#works-lookup input[name=selected]")
            expect(rows).to_have_count(2)
            expect(rows.nth(0)).not_to_be_checked()
            expect(rows.nth(1)).to_be_checked()
            self.page.get_by_role("button", name="Save selected").click()
            expect(self.page.locator("#works-container")).to_contain_text("Fresh")
        self.assertEqual(sorted(book.works.values_list("title", flat=True)), ["Existing", "Fresh"])

    def test_scan_contents_updates_pages_and_adds_works(self) -> None:
        book = self.make_book(title="Collected")
        read = Work.objects.create(book=book, title="Existing", read=True)
        candidates = [WorkCandidate("Existing", 12), WorkCandidate("Fresh", 20)]
        photo: FilePayload = {"name": "toc.png", "mimeType": "image/png", "buffer": BLANK_PNG}
        with mock.patch("library.views.scan_works", return_value=(candidates, None)):
            self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
            with self.page.expect_file_chooser() as chooser:
                self.page.get_by_role("button", name="Upload photos").click()
            chooser.value.set_files(photo)
            rows = self.page.locator("#works-lookup input[name=selected]")
            expect(rows).to_have_count(2)
            expect(rows.nth(0)).to_be_checked()
            expect(self.page.locator("#works-lookup")).to_contain_text("will update pages")
            self.page.get_by_role("button", name="Save selected").click()
            expect(self.page.locator("#works-container")).to_contain_text("Fresh")
        read.refresh_from_db()
        self.assertEqual(read.number_of_pages, 12)
        self.assertTrue(read.read)
        self.assertEqual(book.works.get(title="Fresh").number_of_pages, 20)

    def test_scan_contents_from_webcam(self) -> None:
        book = self.make_book(title="Collected")
        candidates = [WorkCandidate("Fresh", 20)]
        with mock.patch("library.views.scan_works", return_value=(candidates, None)) as scan:
            self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
            self.page.get_by_role("button", name="Use webcam").click()
            expect(self.page.locator("#webcam-send")).to_be_disabled()
            self.page.wait_for_function("document.getElementById('webcam-video').videoWidth > 0")
            self.page.get_by_role("button", name="Take photo").click()
            expect(self.page.locator("#webcam-count")).to_contain_text("1 photo")
            self.page.get_by_role("button", name="Read photos").click()
            expect(self.page.locator("#works-lookup input[name=title]")).to_have_value("Fresh")
            expect(self.page.locator("#webcam-panel")).to_be_hidden()
        (_, images), _ = scan.call_args
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0][1], "image/jpeg")

    def test_book_page_shows_works_section_only_when_there_are_works(self) -> None:
        book = self.make_book(title="Plain")
        url = self.url(reverse("library:book_detail", args=[book.id]))
        self.page.goto(url)
        expect(self.page.get_by_role("heading", name=re.compile("^Works"))).to_have_count(0)
        expect(self.page.get_by_role("button", name="Find works")).to_have_count(0)
        Work.objects.create(book=book, title="Essay")
        self.page.goto(url)
        expect(self.page.get_by_role("heading", name=re.compile("^Works"))).to_have_count(1)
        expect(self.page.locator("body")).to_contain_text("Essay")

    def test_find_works_error_is_shown(self) -> None:
        book = self.make_book()
        with mock.patch("library.views.find_works", return_value=([], "lookup failed")):
            self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
            self.page.get_by_role("button", name="Find works").click()
            expect(self.page.locator("#works-lookup .alert-warning")).to_contain_text("lookup failed")

    def test_review_without_date_does_not_save(self) -> None:
        book = self.make_book()
        self.page.goto(self.url(reverse("library:review_add", args=[book.id])))
        self.page.evaluate("document.querySelector('#id_date_read').required = false")
        self.page.fill("#id_rating", "3")
        self.page.click("input[value=update]")
        self.page.wait_for_load_state()
        self.assertEqual(book.reviews.count(), 0)


@browser_test
class TestMobileLayout(BrowserTestCase):
    def test_pages_do_not_overflow_horizontally(self) -> None:
        book = self.make_book(title="A rather long book title that goes on and on", author="Some Author")
        self.make_review(book, rating=4)
        Work.objects.create(book=book, title="First story in a collection", number_of_pages=120)
        lst = self.make_list("Shelf", [book])
        self.set_viewport("mobile")
        paths = [
            reverse("library:book_list"),
            reverse("library:book_detail", args=[book.id]),
            reverse("library:book_edit", args=[book.id]),
            reverse("library:book_new"),
            reverse("library:list_index"),
            reverse("library:list_detail", args=[lst.id]),
            reverse("library:works_manage", args=[book.id]),
            reverse("library:library_cost_graph"),
        ]
        for path in paths:
            with self.subTest(path=path):
                self.page.goto(self.url(path))
                self.page.wait_for_load_state("networkidle")
                widths = self.page.evaluate(
                    "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
                )
                self.assertEqual(widths[0], widths[1])

    def test_long_work_title_keeps_input_sizes(self) -> None:
        book = self.make_book()
        Work.objects.create(book=book, title="Short")
        Work.objects.create(book=book, title="The Importance of Being Earnest " * 8)
        self.set_viewport("desktop")
        self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
        for selector in (".date-read-input", ".pages-input"):
            widths = self.page.locator(selector).evaluate_all(
                "els => els.map(e => Math.round(e.getBoundingClientRect().width))"
            )
            self.assertEqual(len(set(widths)), 1, selector)

    def test_unknown_year_is_not_rendered_as_none(self) -> None:
        self.make_book(title="No year", author="Someone")
        self.page.goto(self.url(reverse("library:book_list")))
        expect(self.page.locator(".book-cards-grid .event").first).not_to_contain_text("None")

    def test_card_shows_only_first_description_paragraph(self) -> None:
        book = self.make_book(title="Two paragraphs", description="First paragraph.\n\nSecond paragraph.")
        self.make_list("shelf", [book])
        self.set_viewport("desktop")
        self.page.goto(self.url(reverse("library:book_list")))
        card = self.page.locator(".book-cards-grid .event").first
        expect(card.locator("p", has_text="First paragraph.")).to_be_visible()
        expect(card.locator("p", has_text="Second paragraph.")).to_be_hidden()
