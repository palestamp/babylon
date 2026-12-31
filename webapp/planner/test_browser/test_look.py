"""Putting together how events look, on the settings page."""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import Series
from planner.services import config
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestLook(BrowserTestCase):
    def test_the_preview_follows_the_choices_and_saving_changes_the_week(self) -> None:
        start = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=start, duration_minutes=60)
        self.page.goto(self.url(reverse("planner:settings")))
        preview = self.page.locator(".look-preview")
        expect(preview).to_have_attribute("data-pattern", "grain")

        size = self.page.get_by_label("Size of the clouds")
        with self.page.expect_response(lambda response: response.url.endswith("/5/4.webp")) as drawn:
            size.press("ArrowRight")
        self.assertTrue(drawn.value.ok)

        self.page.get_by_label("Thin lines").check()
        self.page.get_by_label("From the bottom").check()

        expect(preview).to_have_attribute("data-pattern", "lines")
        expect(preview).to_have_attribute("data-shape", "bottom")
        expect(size).to_be_hidden()  # only clouds have one
        self.assertEqual(config.look()["pattern"], "grain")  # nothing is saved yet
        self.assert_accessible()

        self.page.locator("#settings").get_by_role("button", name="save").click()
        expect(self.page.locator("#messages")).to_contain_text("Pattern changed from grain to thin lines")
        self.page.goto(self.url(reverse("planner:week")) + f"?start={start:%Y-%m-%d}")
        mask = "e => getComputedStyle(e, '::before').maskImage"
        self.assertIn("repeating-linear-gradient", self.page.locator(".week-event").first.evaluate(mask))
