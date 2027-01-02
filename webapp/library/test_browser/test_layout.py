import re
from datetime import date, timedelta
from unittest import mock
from unittest.mock import patch
from urllib.parse import unquote

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import FilePayload, expect

from library.access import VIEW_LIBRARY_STATS
from library.browser import BLANK_PNG, BrowserTestCase, browser_test
from library.models import Book, List, Work
from library.services.works_researcher import WorkCandidate
from library.tests.factories import read_work


@browser_test
@override_settings(READING_BUDGET_START="")  # whatever this machine has set
class TestGraphs(BrowserTestCase):
    CHARTS = [
        "chart-library-total-cost",
        "chart-library-total-books",
        "chart-reading-per-year",
        "chart-books-bought-per-year",
        "chart-monthly-pages",
        "chart-daily-pages",
        "chart-projected-finish",
        "chart-backlog-flow",
    ]

    def open_graphs(self) -> None:
        self.page.goto(self.url(reverse("library:library_cost_graph")))
        self.wait_until_drawn()

    def value(self, label: str) -> str:
        stat = self.page.locator(".stat", has=self.page.locator("dt", has_text=re.compile(f"^{re.escape(label)}$")))
        return stat.locator(".stat-value").inner_text()

    def seed(self, today: date | None = None) -> None:
        today = today or date.today()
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

    def test_headline_numbers_match_the_books_they_open(self) -> None:
        self.seed()
        self.make_review(Book.objects.get(title="Read"), date_read=date.today())  # a reread is no second book
        self.make_review(Book.objects.get(title="Sold"), date_read=date.today() - timedelta(days=120))
        for label, number in (("Read", "1"), ("Owned", "2"), ("Unread", "1"), ("Sold", "1")):
            with self.subTest(label=label):
                self.open_graphs()
                self.assertEqual(self.value(label), number)
                self.page.locator(".stat", has=self.page.locator(f"dt:text-is('{label}')")).locator("a").click()
                expect(self.page.locator(".book-cards-grid .event")).to_have_count(int(number))
        self.open_graphs()
        self.assertEqual(self.value("% read"), "50.0%")
        self.assertEqual(self.value("Spent (net)"), "€55.00")
        self.assertEqual(self.value("Unread value"), "€20.00")
        expect(self.page.locator(".stat", has_text="with those since sold")).to_contain_text("2 with")

    def test_without_reads_of_ones_own_the_shelf_is_one_line(self) -> None:
        self.seed()
        with patch("library.views.stats.may", lambda user, permission: permission == VIEW_LIBRARY_STATS):
            self.open_graphs()
        chart = self.page.locator("#chart-library-total-books")
        expect(chart.locator("svg")).to_be_visible()
        expect(chart).to_contain_text("Owned")
        expect(chart).not_to_contain_text("Unread")
        self.assert_no_js_errors()

    def test_the_budget_shows_only_when_it_is_on(self) -> None:
        self.seed()
        budget = self.page.get_by_role("heading", name="Reading Budget")
        self.open_graphs()
        expect(budget).to_have_count(0)
        with override_settings(READING_BUDGET_START="2025-01-01"):
            self.open_graphs()
            expect(budget).to_be_visible()

    def test_a_phone_reaches_the_first_chart_early(self) -> None:
        self.seed()
        self.set_viewport("mobile")
        self.open_graphs()
        box = self.page.locator("#chart-library-total-books").bounding_box()
        assert box is not None
        self.assertLess(box["y"], 600)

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

    def test_charts_stay_on_the_narrowest_phone(self) -> None:
        class Today(date):
            """The first days of a month, whose name then stands at the very end of a chart."""

            @classmethod
            def today(cls) -> Today:
                return cls(2027, 1, 2)

        clock = patch("library.services.library_stats.date", Today)
        clock.start()
        self.addCleanup(clock.stop)
        self.seed(Today.today())
        self.page.set_viewport_size({"width": 320, "height": 800})
        self.open_graphs()
        for chart in self.CHARTS:
            with self.subTest(chart=chart):
                box = self.page.locator(f"#{chart} svg").bounding_box()
                assert box is not None
                self.assertLessEqual(box["x"] + box["width"], 305)  # the page's gutter

    def test_lines_and_months_are_named_on_the_charts(self) -> None:
        self.seed()
        self.open_graphs()
        for name in ("Owned 2", "Unread 1", "Read 1"):
            expect(self.page.locator("#chart-library-total-books")).to_contain_text(name)
        expect(self.page.locator("#chart-daily-pages")).to_contain_text("Jun")

    def test_a_month_of_unknown_length_opens_its_book(self) -> None:
        book = self.make_book(title="Lengthless")
        self.make_review(book, date_read=date.today())
        self.open_graphs()
        self.page.locator('#chart-monthly-pages svg path[aria-label*="Lengthless"]').last.click()
        self.page.wait_for_url(re.compile(r"/library/\?search="))
        expect(self.page.locator(".book-cards-grid")).to_contain_text("Lengthless")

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
        self.assertEqual(self.value("Owned"), "0")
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
        for width in (320, 375, 390, 768, 1050, 1360, 1440):
            self.page.set_viewport_size({"width": width, "height": 900})
            for name, path in paths.items():
                with self.subTest(width=width, page=name):
                    self.page.goto(self.url(path))
                    self.wait_until_drawn()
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

    def test_headline_numbers_per_row(self) -> None:
        for width, per_row in ((375, 2), (1440, 4)):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.page.goto(self.url(reverse("library:library_cost_graph")))
                ys = (
                    self.page.locator(".stats")
                    .first.locator(".stat")
                    .evaluate_all("els => els.map(e => Math.round(e.getBoundingClientRect().y))")
                )
                self.assertEqual(ys.count(ys[0]), per_row)

    def test_charts_side_by_side_from_lg(self) -> None:
        pairs = (
            ("chart-library-total-books", "chart-library-total-cost"),
            ("chart-reading-per-year", "chart-books-bought-per-year"),
        )
        for width, side_by_side in ((800, False), (1440, True)):
            self.page.set_viewport_size({"width": width, "height": 900})
            self.page.goto(self.url(reverse("library:library_cost_graph")))
            for pair in pairs:
                with self.subTest(width=width, pair=pair):
                    first, second = self.boxes(*(self.page.locator(f"#{chart}") for chart in pair))
                    self.assertEqual(abs(first["y"] - second["y"]) < 60, side_by_side)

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
                beside = checkbox["x"] - (badge["x"] + badge["width"])
                below = badge["y"] - (checkbox["y"] + checkbox["height"])  # on a phone, where it is on the cover
                self.assertGreaterEqual(max(beside, below), 12)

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
        unlabelled = self.page.locator("input:not([type=hidden]):not([aria-label]):not([placeholder]):not([id])")
        expect(unlabelled).to_have_count(0)

    @override_settings(OPENAI_API_KEY="test")
    def test_find_works_preview_and_import(self) -> None:
        book = self.make_book(title="Collected")
        Work.objects.create(book=book, title="Existing", number_of_pages=10)
        candidates = [WorkCandidate("Existing", 10), WorkCandidate("Fresh", 20)]
        with mock.patch("library.views.works.find_works", return_value=(candidates, None)):
            self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
            self.page.get_by_role("button", name="Find works").click()
            rows = self.page.locator("#works-lookup input[name=selected]")
            expect(rows).to_have_count(2)
            expect(rows.nth(0)).not_to_be_checked()
            expect(rows.nth(1)).to_be_checked()
            self.page.get_by_role("button", name="Save selected").click()
            expect(self.page.locator("#works-container")).to_contain_text("Fresh")
        self.assertEqual(sorted(book.works.values_list("title", flat=True)), ["Existing", "Fresh"])

    @override_settings(OPENAI_API_KEY="test")
    def test_scan_contents_updates_pages_and_adds_works(self) -> None:
        book = self.make_book(title="Collected")
        read = read_work(Work.objects.create(book=book, title="Existing"))
        candidates = [WorkCandidate("Existing", 12), WorkCandidate("Fresh", 20)]
        photo: FilePayload = {"name": "toc.png", "mimeType": "image/png", "buffer": BLANK_PNG}
        with mock.patch("library.views.works.scan_works", return_value=(candidates, None)):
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
        self.assertTrue(read.reads.exists())  # importing keeps the reading
        self.assertEqual(book.works.get(title="Fresh").number_of_pages, 20)

    @override_settings(OPENAI_API_KEY="test")
    def test_scan_contents_from_webcam(self) -> None:
        book = self.make_book(title="Collected")
        candidates = [WorkCandidate("Fresh", 20)]
        with mock.patch("library.views.works.scan_works", return_value=(candidates, None)) as scan:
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

    @override_settings(OPENAI_API_KEY="test")
    def test_find_works_error_is_shown(self) -> None:
        book = self.make_book()
        with mock.patch("library.views.works.find_works", return_value=([], "lookup failed")):
            self.page.goto(self.url(reverse("library:works_manage", args=[book.id])))
            self.page.get_by_role("button", name="Find works").click()
            expect(self.page.locator("#works-lookup .alert-warning")).to_contain_text("lookup failed")

    def test_review_without_date_does_not_save(self) -> None:
        book = self.make_book()
        self.page.goto(self.url(reverse("library:review_add", args=[book.id])))
        self.page.evaluate("document.querySelector('#id_date_read').required = false")
        self.page.fill("#id_date_read", "")
        self.page.fill("#id_rating", "3")
        self.page.get_by_role("button", name="log it").click()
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
                self.wait_until_drawn()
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
        widths = self.page.locator(".pages-input").evaluate_all(
            "els => els.map(e => Math.round(e.getBoundingClientRect().width))"
        )
        self.assertEqual(len(set(widths)), 1)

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
