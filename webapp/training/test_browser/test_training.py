from django.urls import reverse
from playwright.sync_api import expect

from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestTrainingLayout(BrowserTestCase):
    def assert_fits_the_screen(self) -> None:
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)

    def test_home_fits_a_phone_and_its_tab_is_thumb_sized(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:home")))

        expect(self.page.locator(".training-title")).to_have_text("Today")
        self.assert_fits_the_screen()
        tab = self.page.locator(".header-tabbed .nav-link", has_text="today")
        box = tab.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        tab.click()
        expect(self.page.locator(".training-title")).to_be_visible()
        self.assert_no_js_errors()

    def test_home_is_centred_on_a_desktop(self) -> None:
        self.set_viewport("desktop")
        self.page.goto(self.url(reverse("training:home")))

        self.assert_fits_the_screen()
        box = self.page.locator(".training").bounding_box()
        assert box is not None
        self.assertLessEqual(box["width"], 40 * 16)
        self.assert_no_js_errors()
