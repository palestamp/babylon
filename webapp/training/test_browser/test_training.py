from django.test import override_settings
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
        tab = self.page.locator(".header-tabbed .nav-link", has_text="training")
        for link in (tab, self.page.locator(".training-nav a", has_text="today")):
            box = link.bounding_box()
            assert box is not None
            self.assertGreaterEqual(box["height"], 44)
        tab.click()
        expect(self.page.locator(".training-title")).to_be_visible()
        self.assert_no_js_errors()

    def test_the_tabs_and_the_pages_under_training(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:home")))
        for page in ("plan", "training load", "exercises", "today"):
            self.page.locator(".training-nav").get_by_text(page, exact=True).click()
            expect(self.page.locator(".training-nav a[aria-current]")).to_have_text(page)
            expect(self.page.locator(".nav-tabs a.active")).to_have_text("training")
            self.assert_fits_the_screen()
        for tab in ("macros", "measurements", "stats"):
            self.page.locator(".nav-tabs").get_by_text(tab, exact=True).click()
            expect(self.page.locator(".nav-tabs a.active")).to_have_text(tab)
            expect(self.page.locator(".training-nav")).to_have_count(0)
            self.assert_fits_the_screen()

    def test_the_house_and_the_tabs_are_one_line_on_a_phone(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:measurements")))
        tops = self.page.evaluate(
            "Array.from(document.querySelectorAll('.header-tabbed .nav-item'), e => e.getBoundingClientRect().top)"
        )
        self.assertEqual(len(tops), 5)
        self.assertEqual(len(set(tops)), 1)

    def test_a_phone_s_page_has_one_gutter_and_no_frame(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:home")))
        box = self.page.locator(".training-title").bounding_box()
        assert box is not None
        self.assertEqual(box["x"], 15)
        colours = self.page.evaluate(
            "['body', '.training'].map(s => getComputedStyle(document.querySelector(s)).backgroundColor)"
        )
        self.assertEqual(colours[0], colours[1])

    def test_home_is_centred_on_a_desktop(self) -> None:
        self.set_viewport("desktop")
        self.page.goto(self.url(reverse("training:home")))

        self.assert_fits_the_screen()
        box = self.page.locator(".training").bounding_box()
        assert box is not None
        self.assertLessEqual(box["width"], 40 * 16)
        self.assert_no_js_errors()


@browser_test
@override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token")
class TestTrainingFeedback(BrowserTestCase):
    def test_the_box_is_thumb_sized_and_covers_nothing_on_a_phone(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:plan")))

        toggle = self.page.locator(".feedback-toggle")
        box = toggle.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page_end = self.page.evaluate(
            "document.querySelector('.training').lastElementChild.getBoundingClientRect().bottom"
        )
        toggle_top = toggle.bounding_box()
        assert toggle_top is not None
        self.assertLessEqual(page_end, toggle_top["y"])

        toggle.click()
        font = self.page.evaluate("getComputedStyle(document.querySelector('#feedback-message')).fontSize")
        self.assertEqual(font, "16px")
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)
        self.assert_no_js_errors()
