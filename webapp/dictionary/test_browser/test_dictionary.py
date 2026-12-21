import tempfile
from pathlib import Path

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from dictionary.importer.build import build
from dictionary.routers import DATABASE
from dictionary.tests.sources import write_sources
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestDictionary(BrowserTestCase):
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
        self.page.goto(self.url(reverse("dictionary:home")))
        box = self.page.locator("input[name=q]")
        expect(box).to_be_focused()
        size = self.page.evaluate("parseFloat(getComputedStyle(document.querySelector('input[name=q]')).fontSize)")
        self.assertGreaterEqual(size, 16)  # below 16px iOS zooms in on focus

        box.press_sequentially("liep")
        expect(self.page.locator("#dictionary-results")).to_contain_text("lopen")
        self.assertIn("q=liep", self.page.url)
        self.assert_fits_the_screen()

        box.fill("дом")
        expect(self.page.locator("#dictionary-results")).to_contain_text("Dutch for Russian")
        self.page.locator("#dictionary-results a", has_text="huis").click()

        expect(self.page.locator("h1")).to_contain_text("het huis")
        self.page.get_by_role("button", name="save").click()
        expect(self.page.get_by_role("button", name="saved ✓ (forget)")).to_be_visible()
        self.page.goto(self.url(reverse("dictionary:saved")))
        expect(self.page.locator(".dictionary-rows")).to_contain_text("huis")
        self.assert_no_js_errors()

    def test_a_conjugation_fits_a_phone(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dictionary:word", args=["opbellen", "verb"])))
        expect(self.page.locator(".dictionary-table")).to_contain_text("dat ik opbel")
        self.assert_fits_the_screen()  # a wide table scrolls inside its own box
        self.assert_no_js_errors()


@browser_test
@override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token")
class TestDictionaryFeedback(BrowserTestCase):
    databases = {"default", DATABASE}

    def test_the_box_sits_bottom_right_thumb_sized_and_covers_nothing(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("dictionary:home")))

        toggle = self.page.locator(".feedback-toggle")
        box = toggle.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        width = self.page.evaluate("window.innerWidth")
        height = self.page.evaluate("window.innerHeight")
        self.assertGreater(box["x"], width / 2)  # the right half
        self.assertGreater(box["y"], height / 2)  # the bottom half
        self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page_end = self.page.evaluate("document.querySelector('.dictionary-credits').getBoundingClientRect().bottom")
        top = toggle.bounding_box()
        assert top is not None
        self.assertLessEqual(page_end, top["y"])

        toggle.click()
        font = self.page.evaluate("getComputedStyle(document.querySelector('#feedback-message')).fontSize")
        self.assertEqual(font, "16px")
        self.assert_no_js_errors()
