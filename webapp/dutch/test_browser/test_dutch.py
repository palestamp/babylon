import tempfile
from pathlib import Path

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from dutch.importer.build import build
from dutch.routers import DATABASE
from dutch.tests.sources import write_sources
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestDutch(BrowserTestCase):
    databases = {"default", DATABASE}

    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        build(write_sources(Path(folder.name)), molex_path=None, say=lambda _: None)

    def assert_fits_the_screen(self) -> None:
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)

    def test_typing_shows_results_and_a_word_can_be_saved(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dutch:home")))
        box = self.page.locator("input[name=q]")
        expect(box).to_be_focused()
        size = self.page.evaluate("parseFloat(getComputedStyle(document.querySelector('input[name=q]')).fontSize)")
        self.assertGreaterEqual(size, 16)  # below 16px iOS zooms in on focus

        box.press_sequentially("liep")
        expect(self.page.locator("#dutch-results")).to_contain_text("lopen")
        self.assertIn("q=liep", self.page.url)
        self.assert_fits_the_screen()

        box.fill("дом")
        expect(self.page.locator("#dutch-results")).to_contain_text("Dutch for Russian")
        self.page.locator("#dutch-results a", has_text="huis").click()

        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.page.get_by_role("button", name="save").click()
        expect(self.page.get_by_role("button", name="saved ✓ (forget)")).to_be_visible()
        self.page.goto(self.url(reverse("dutch:saved")))
        expect(self.page.locator(".dutch-rows")).to_contain_text("huis")
        self.assert_no_js_errors()

    def test_only_a_word_clicked_in_the_results_is_looked_up_lately(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dutch:home")))
        box = self.page.locator("input[name=q]")
        box.fill("groot")  # found, never opened
        expect(self.page.locator("#dutch-results")).to_contain_text("big")
        box.fill("huis")
        self.page.locator("#dutch-results a", has_text="huis").first.click()
        expect(self.page.locator("h1")).to_contain_text("het huis")

        self.page.goto(self.url(reverse("dutch:home")))
        expect(self.page.locator(".dutch-recent li")).to_have_text(["huis"])
        self.page.locator(".dutch-recent a").click()
        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.assert_no_js_errors()

    def test_a_conjugation_fits_a_phone(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dutch:word", args=["opbellen", "verb"])))
        expect(self.page.locator(".dutch-table")).to_contain_text("dat ik opbel")
        self.assert_fits_the_screen()  # a wide table scrolls inside its own box
        self.assert_no_js_errors()

    def test_the_credits_sit_at_the_foot_of_the_screen(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dutch:home")))

        credits_box = self.page.locator("footer .dutch-credits").bounding_box()
        assert credits_box is not None and self.page.viewport_size is not None
        self.assertAlmostEqual(credits_box["y"] + credits_box["height"], self.page.viewport_size["height"], delta=1)
        self.assert_fits_the_screen()
        self.assert_no_js_errors()


@browser_test
@override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token")
class TestDutchFeedback(BrowserTestCase):
    databases = {"default", DATABASE}

    def test_the_box_sits_bottom_right_thumb_sized_and_covers_nothing(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dutch:home")))

        toggle = self.page.locator(".feedback-toggle")
        box = toggle.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        width = self.page.evaluate("window.innerWidth")
        height = self.page.evaluate("window.innerHeight")
        self.assertGreater(box["x"], width / 2)  # the right half
        self.assertGreater(box["y"], height / 2)  # the bottom half
        self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        # where the credits' text ends: their padding is the room left for the box
        page_end = self.page.evaluate(
            "(() => { const p = document.querySelector('.dutch-credits');"
            " return p.getBoundingClientRect().bottom - parseFloat(getComputedStyle(p).paddingBottom); })()"
        )
        top = toggle.bounding_box()
        assert top is not None
        self.assertLessEqual(page_end, top["y"])

        toggle.click()
        font = self.page.evaluate("getComputedStyle(document.querySelector('#feedback-message')).fontSize")
        self.assertEqual(font, "16px")
        self.assert_no_js_errors()
