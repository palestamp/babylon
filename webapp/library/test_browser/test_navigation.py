import re
from datetime import date
from urllib.parse import quote

from django.urls import reverse
from playwright.sync_api import Locator, expect

from library.browser import BrowserTestCase, browser_test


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
        response = self.page.request.get(self.url(reverse("library:graphql")), max_redirects=0)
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
            ("planner", reverse("planner:agenda"), "agenda"),  # the planner has its own tabs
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

    def test_the_title_leads_home_and_home_links_to_both_apps(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.click("h2.site-title a")
        self.assertEqual(self.page.url, self.url(reverse("home")))

        self.page.click(".home-card >> text=Planner")
        self.assertEqual(self.page.url, self.url(reverse("planner:agenda")))
        self.page.click("h2.site-title a")
        self.page.click(".home-card >> text=Library")
        self.assertEqual(self.page.url, self.url(reverse("library:book_list")))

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
            '#author:"Ann Lee" & ~#sold': {"Owned"},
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
