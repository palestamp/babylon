import re
from datetime import date

from django.urls import reverse
from playwright.sync_api import Locator, expect

from library.browser import BrowserTestCase, browser_test
from library.models import List

WIDTHS = (320, 375, 390, 430, 768)


class CardsCase(BrowserTestCase):
    def open(self, width: int = 1440, search: str = "") -> None:
        self.page.set_viewport_size({"width": width, "height": 844})
        self.page.goto(self.url(reverse("library:book_list") + (f"?search={search}" if search else "")))

    def card(self, title: str) -> Locator:
        return self.page.locator(".book-cards-grid .event", has_text=title)

    def assert_inside(self, locator: Locator, width: int) -> None:
        box = locator.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["x"], 0)
        self.assertLessEqual(box["x"] + box["width"], width)
        self.assertLessEqual(box["y"] + box["height"], 844)

    def assert_no_sideways_scroll(self) -> None:
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0
        )


@browser_test
class TestSelectionBar(CardsCase):
    def test_every_action_fits_in_both_modes(self) -> None:
        for number in range(8):
            self.make_book(title=f"Book {number}")
        long = self.make_list("A list with a name that is a good deal longer than any phone is wide, and then some")
        for width in WIDTHS:
            self.open(width)
            self.page.check("input[aria-label='Select Book 0']")
            bar = self.page.locator(".selection-bar")
            for chosen in ("", str(long.pk)):
                with self.subTest(width=width, chosen=chosen):
                    bar.locator("select").select_option(chosen)
                    expect(bar.locator("input[name=new_list_name]")).to_be_visible(visible=not chosen)
                    for control in bar.locator("button:visible, select:visible, input:visible").all():
                        self.assert_inside(control, width)
                    self.assert_no_sideways_scroll()

                    self.page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                    last, top = self.page.locator(".book-cards-grid .event").last.bounding_box(), bar.bounding_box()
                    assert last is not None and top is not None
                    self.assertLessEqual(last["y"] + last["height"], top["y"])
                    feedback = self.page.locator(".feedback")
                    if feedback.count():
                        box = feedback.bounding_box()
                        assert box is not None
                        self.assertLessEqual(box["y"] + box["height"], top["y"])

    def test_books_a_search_hides_are_counted_and_can_be_reviewed(self) -> None:
        self.make_book(title="Dune")
        self.make_book(title="Emma")
        self.open(390)
        self.page.check("input[aria-label='Select Dune']")
        summary = self.page.locator(".selection-summary")
        expect(summary).to_contain_text("1 selected")
        expect(summary).not_to_contain_text("not shown")

        self.page.fill("#search-input", "emma")
        expect(summary).to_contain_text("1 selected, 1 not shown")
        summary.get_by_role("button", name="review").click()
        expect(self.card("Dune").locator("input")).to_be_checked()
        expect(self.card("Emma")).to_have_count(0)
        expect(summary).not_to_contain_text("not shown")
        summary.get_by_role("button", name="clear").click()
        expect(self.page.locator(".selection-bar")).to_be_hidden()

    def test_more_opens_inside_the_window(self) -> None:
        self.make_list("next reads", [self.make_book()])
        for width in WIDTHS:
            with self.subTest(width=width):
                self.open(width)
                panel = self.page.locator(".more-filters-panel")
                self.page.get_by_role("button", name="more").click()
                expect(panel).to_have_attribute("style", re.compile("max-height"))
                self.assert_inside(panel, width)
                self.assert_no_sideways_scroll()
                self.page.keyboard.press("Escape")
                expect(panel).to_be_hidden()


@browser_test
class TestCards(CardsCase):
    def test_a_card_says_whose_book_it_is_and_whether_you_read_it(self) -> None:
        for author in ("Ann Lee", "Bob Ray"):
            self.make_book(title="Collected Stories", author=author)
        self.make_review(self.make_book(title="Finished"), date_read=date(2024, 3, 5), rating=None)
        self.make_review(self.make_book(title="Loved"), date_read=date(2024, 3, 5), rating=5)
        for width in (390, 600, 1050, 1440):
            with self.subTest(width=width):
                self.open(width)
                for author in ("Ann Lee", "Bob Ray"):
                    expect(self.card(author).get_by_text(author)).to_be_visible()
                expect(self.card("Finished").get_by_text("read 5 Mar 2024")).to_be_visible()
                expect(self.card("Finished").locator(".card-rating")).to_have_count(0)
                expect(self.card("Loved").locator(".card-rating")).to_have_text("⭑⭑⭑⭑⭑")
                expect(self.card("Ann Lee").locator(".read-status")).to_have_count(0)
                self.assert_no_sideways_scroll()

    def test_a_book_never_owned_says_so(self) -> None:
        self.make_book(title="Wanted")
        self.make_book(title="Mine", purchase_date=date(2024, 1, 1))
        self.open(390)
        expect(self.card("Wanted").get_by_text("not owned")).to_be_visible()
        expect(self.card("Mine").get_by_text("not owned")).to_have_count(0)

    def test_the_cover_opens_the_book_without_another_keyboard_stop(self) -> None:
        book = self.make_book(title="Dune")
        self.open(390)
        stops = self.card("Dune").locator("a, input").evaluate_all("all => all.filter((e) => e.tabIndex >= 0).length")
        self.assertEqual(stops, 3)  # the checkbox, the title and the author
        cover = self.card("Dune").locator(".listing-image-backdrop")
        box = cover.bounding_box()
        assert box is not None
        self.assertGreater(box["width"], 140)  # as wide as the card
        self.assertGreater(box["height"], 140)
        cover.click(position={"x": 20, "y": 80})
        self.page.wait_for_url(self.url(reverse("library:book_detail", args=[book.pk])))

    def test_the_corner_of_a_card_selects_it(self) -> None:
        self.make_book(title="Dune")
        self.open(390)
        target = self.page.locator(".book-select-target")
        box = target.bounding_box()
        assert box is not None
        self.assertGreaterEqual(min(box["width"], box["height"]), 44)
        target.click(position={"x": 5, "y": 38})
        expect(self.card("Dune").locator("input")).to_be_checked()

    def test_an_excerpt_shows_on_a_phone_only_when_the_search_found_it(self) -> None:
        self.make_book(title="Moby", description="Call me Ishmael. " * 30 + "Then the narwhal surfaced.")
        self.open(390)
        expect(self.card("Moby").locator(".description")).to_be_hidden()
        self.open(390, "narwhal")
        expect(self.card("Moby").locator(".search-snippet mark")).to_be_visible()

    def test_a_long_title_takes_three_lines(self) -> None:
        self.make_book(title="The Rather Long History of a Very Small Town and of Everyone Who Ever Left It")
        self.open(1440)
        title = self.card("The Rather Long").locator("h4 a")
        lines = title.evaluate(
            "e => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight))"
        )
        self.assertIn(lines, (2, 3))

    def test_lists_go_by_their_names_and_the_rest_when_asked(self) -> None:
        book = self.make_book(title="Dune")
        for name in ("A shelf", "Любимое", "C shelf", "D shelf", "E shelf"):
            self.make_list(name, [book])
        self.open(1440)
        chips = self.card("Dune").locator("a.list-chip:visible")
        expect(chips).to_have_text(["A shelf", "C shelf"])
        self.card("Dune").get_by_role("button", name="Show 3 more lists").click()
        expect(chips).to_have_count(5)
        expect(self.card("Dune")).to_contain_text("Любимое")
        self.assertEqual(List.objects.count(), 5)
        self.assert_accessible()


@browser_test
class TestListRows(CardsCase):
    def test_a_row_shows_its_whole_title_and_keeps_removing_in_a_menu(self) -> None:
        title = "The Rather Long History of a Very Small Town and of Everyone Who Ever Left It"
        book = self.make_book(title=title)
        self.make_review(book, date_read=date(2024, 3, 5), rating=None)
        shelf = self.make_list("Shelf", [book, self.make_book(title="Other")])
        for width in (390, 1440):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 844})
                self.page.goto(self.url(reverse("library:list_detail", args=[shelf.pk])))
                row = self.page.locator("#list-books [data-book-id]", has_text=title)
                expect(row).to_contain_text("read 5 Mar 2024")
                cut = row.locator("h4").evaluate(
                    "e => e.scrollWidth > e.clientWidth || e.scrollHeight > e.clientHeight + 1"
                )
                self.assertFalse(cut)
                expect(row.get_by_role("button", name="remove from list")).to_be_hidden()
                row.get_by_role("button", name="More actions").click()
                self.assert_inside(row.get_by_role("button", name="remove from list"), width)
                self.page.keyboard.press("Escape")
                expect(row.get_by_role("button", name="remove from list")).to_be_hidden()
                self.assert_no_sideways_scroll()
