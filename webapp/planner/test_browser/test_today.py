"""Opening the planner: Today on a phone, today in view on a desktop, and staying where you were."""

from datetime import datetime
from typing import Any
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import DayBudget, Series, Step
from planner.services.scheduler import replan
from webapp.harness import BrowserTestCase, browser_test

WEDNESDAY = datetime(2026, 12, 30, 20, 0)


@override_settings(TIME_ZONE="Europe/Amsterdam")
@browser_test
class TestToday(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.tz = timezone.get_current_timezone()
        clock = patch("django.utils.timezone.now", return_value=WEDNESDAY.replace(tzinfo=self.tz))
        clock.start()
        self.addCleanup(clock.stop)
        for title, day, hour in (("Over", 30, 9), ("Choir", 30, 20), ("Film", 30, 22), ("Brunch", 31, 11)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                start=datetime(2026, 12, day, hour, tzinfo=self.tz),
                duration_minutes=60,
            )

    def phone(self) -> None:
        self.page.set_viewport_size({"width": 375, "height": 800})

    def left_edge(self, day: str) -> float:
        """How far the column of a day is from the left of what is visible of the grid."""
        column: Any = self.page.locator(f".week-col[data-date='{day}']").bounding_box()
        wrap: Any = self.page.locator(".week-wrap").bounding_box()
        return float(column["x"] - wrap["x"])

    def test_a_phone_opens_on_today_and_switches_to_the_week(self) -> None:
        self.phone()
        self.page.goto(self.url(reverse("planner:week")))

        items = self.page.locator(".today-item")
        expect(items.locator(".today-name")).to_have_text(["Choir", "Film"])
        expect(items.first).to_contain_text("Now")
        expect(self.page.locator(".week-wrap")).to_be_hidden()
        items.nth(1).click()
        expect(self.page.locator(".week-detail")).to_contain_text("Film")
        self.page.keyboard.press("Escape")
        expect(items.nth(1)).to_be_focused()

        self.page.get_by_role("button", name="Week", exact=True).click()
        expect(self.page.locator(".week-wrap")).to_be_visible()
        expect(self.page.locator(".week-today")).to_be_hidden()
        self.page.wait_for_function("document.querySelector('.week-wrap').scrollLeft > 0")
        self.assertLess(self.left_edge("2026-12-30"), 80)  # Wednesday is at the left, beside the hours
        self.page.get_by_role("button", name="Today", exact=True).click()
        expect(items).to_have_count(2)
        self.assert_no_js_errors()

    def test_saving_a_sunday_budget_and_undoing_it_keeps_the_place(self) -> None:
        self.phone()
        self.page.goto(self.url(reverse("planner:week") + "?start=2026-12-28"))
        wrap = self.page.locator(".week-wrap")
        expect(wrap).to_be_visible()
        wrap.evaluate("(element) => { element.scrollLeft = element.scrollWidth }")
        left = wrap.evaluate("(element) => element.scrollLeft")
        sunday = self.page.locator(".week-head").nth(6)

        sunday.locator(".week-budget summary").click()
        sunday.locator("input[name=minutes]").fill("60")
        sunday.get_by_role("button", name="Save changes").click()
        expect(self.page.locator("#messages")).to_contain_text("Sunday's energy budget changed to 1 hour.")
        self.assertEqual(wrap.evaluate("(element) => element.scrollLeft"), left)
        self.assertEqual(DayBudget.objects.get().minutes, 60)

        self.page.locator("#messages").get_by_role("button", name="Undo").click()
        expect(self.page.locator("#messages")).to_contain_text("Undid")
        self.assertEqual(wrap.evaluate("(element) => element.scrollLeft"), left)
        self.assertFalse(DayBudget.objects.exists())
        self.assert_no_js_errors()

    def test_a_link_to_a_part_in_another_week_opens_it_there(self) -> None:
        opens = datetime(2027, 1, 9, 15, tzinfo=self.tz)
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, not_before=opens)
        Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=60)
        replan()
        part = chain.steps.get().parts.get()
        self.phone()

        self.page.goto(self.url(reverse("planner:week") + f"?start=2027-01-09#part-{part.pk}"))

        expect(self.page.locator(".week-detail")).to_contain_text("Ch1")
        self.assertLess(self.left_edge("2027-01-09"), 120)  # Saturday, the day of the part
        self.assert_no_js_errors()

    def test_a_desktop_opens_on_the_week_with_now_in_view(self) -> None:
        self.page.set_viewport_size({"width": 1200, "height": 600})

        self.page.goto(self.url(reverse("planner:week")))

        expect(self.page.locator(".week-wrap")).to_be_visible()
        expect(self.page.locator(".week-today")).to_be_hidden()
        expect(self.page.locator(".week-now")).to_be_in_viewport()
        self.assert_no_js_errors()

    def test_the_changes_after_a_budget_open_by_keyboard_on_a_phone(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, draining=True)
        for position in (1, 2, 3):
            Step.objects.create(series=chain, position=position, title=f"Chapter {position}", duration_minutes=60)
        replan()
        self.phone()
        self.page.goto(self.url(reverse("planner:week") + "?start=2026-12-28"))
        wednesday = self.page.locator(".week-head").nth(2)

        wednesday.locator(".week-budget summary").click()
        wednesday.locator("input[name=minutes]").fill("0")
        wednesday.get_by_role("button", name="Save changes").click()

        messages = self.page.locator("#messages")
        expect(messages).to_contain_text("Wednesday's energy budget changed to 0 minutes.")
        expect(messages.locator("table")).to_be_hidden()
        messages.locator("summary").press("Enter")
        expect(messages.locator("tbody tr").first).to_contain_text("Chapter 1")
        width = self.page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(width, 375)
        messages.get_by_role("button", name="Undo").click()
        expect(messages).to_contain_text("Undid: changed a day's budget")
        self.assertFalse(DayBudget.objects.exists())
        self.assert_no_js_errors()
