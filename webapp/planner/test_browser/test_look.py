"""Putting together how events look, on the settings page."""

import re
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import Series
from planner.services import config
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestLook(BrowserTestCase):
    def test_press_fill_and_edge_in_the_preview_and_on_the_week(self) -> None:
        start = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        # The old Amber and the new Lemon must look alike without rewriting stored events.
        for offset, color in enumerate(("#b08500", "#ffcd11")):
            Series.objects.create(
                title=f"Walk {offset}",
                kind="single",
                start=start + timedelta(hours=offset),
                duration_minutes=60,
                color=color,
            )
        self.page.goto(self.url(reverse("planner:settings")))
        self.page.get_by_text("Look of events in the week").click()
        sample = self.page.locator(".look-preview .week-event", has_text="Call")
        expect(sample).to_have_css("background-color", "rgb(255, 234, 129)")
        expect(sample).to_have_css("border-left-color", "rgb(177, 131, 5)")

        self.page.goto(self.url(reverse("planner:week")) + f"?start={start:%Y-%m-%d}")
        events = self.page.locator(".week-event", has_text="Walk")
        expect(events).to_have_count(2)
        for block in events.all():
            expect(block).to_have_css("background-color", "rgb(255, 234, 129)")
            expect(block).to_have_css("border-left-color", "rgb(177, 131, 5)")
        events.first.hover()
        expect(events.first).not_to_have_css("background-color", "rgb(255, 234, 129)")
        self.assert_no_js_errors()

    def test_the_preview_follows_the_choices_and_saving_changes_the_week(self) -> None:
        start = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        Series.objects.create(title="Choir", kind=Series.Kind.SINGLE, start=start, duration_minutes=60)
        self.page.goto(self.url(reverse("planner:settings")))
        preview = self.page.locator(".look-preview")
        expect(preview).to_have_attribute("data-pattern", "grain")

        size = self.page.get_by_label("Size of the clouds")
        expect(size).to_be_hidden()  # folded away until you want it
        self.page.get_by_text("Look of events in the week").click()
        with self.page.expect_response(lambda response: response.url.endswith("/5/4.webp")) as drawn:
            size.press("ArrowRight")
        self.assertTrue(drawn.value.ok)

        self.page.get_by_role("button", name="Whisper from the corner").click()
        expect(self.page.get_by_label("Whisper", exact=True)).to_be_checked()
        expect(preview).to_have_attribute("data-shape", "corner")
        self.page.get_by_role("button", name="Big deep clouds").click()
        expect(size).to_have_value("5")
        expect(preview).to_have_attribute("style", re.compile(r"/5/6\.webp"))
        self.page.get_by_role("button", name="Clear").click()
        expect(preview).to_have_attribute("data-pattern", "none")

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
