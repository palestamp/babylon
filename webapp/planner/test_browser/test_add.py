"""Booking from the week: empty slots and the Add button."""

from datetime import datetime, time, timedelta
from typing import Any

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import Series, Skip, Step
from planner.tests.helpers import hours_label
from webapp.harness import BrowserTestCase, browser_test


@override_settings(TIME_ZONE="Europe/Amsterdam")
@browser_test
class TestAdd(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.tz = timezone.get_current_timezone()
        today = timezone.localdate()
        self.monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
        self.week = reverse("planner:week") + f"?start={self.monday.isoformat()}"

    def at(self, day: int, hour: int, minute: int = 0) -> tuple[float, float]:
        """Where on the screen this time of a day of the week is."""
        column: Any = self.page.locator(".week-col").nth(day).bounding_box()
        return column["x"] + column["width"] / 2, column["y"] + column["height"] * ((hour - 6) * 60 + minute) / 1080

    def start(self, day: int, hour: int, minute: int = 0) -> datetime:
        return datetime.combine(self.monday + timedelta(days=day), time(hour, minute), tzinfo=self.tz)

    def open(self, width: int = 1200, height: int = 1100) -> None:
        self.page.set_viewport_size({"width": width, "height": height})
        self.page.goto(self.url(self.week))
        expect(self.page.locator(".week")).to_be_visible()

    def test_a_click_on_empty_time_books_an_hour_and_can_be_undone(self) -> None:
        hours_label(time(9), time(18))  # a tint is empty time too
        self.open()

        self.page.mouse.click(*self.at(3, 14, 15))
        dialog = self.page.locator(".week-new .week-detail")
        expect(dialog.get_by_label("Start time")).to_have_value("14:15")
        expect(dialog.get_by_label("Duration (min)")).to_have_value("60")
        dialog.get_by_label("Title").fill("Dentist")
        dialog.get_by_role("button", name="Create event").click()

        expect(self.page.locator(".week-event", has_text="Dentist")).to_have_count(1)
        event = Series.objects.get()
        self.assertEqual((event.start, event.duration_minutes), (self.start(3, 14, 15), 60))
        self.page.locator("#messages").get_by_role("button", name="Undo").click()
        expect(self.page.locator(".week-event", has_text="Dentist")).to_have_count(0)
        self.assertFalse(Series.objects.exists())
        self.assert_no_js_errors()

    def test_dragging_either_way_picks_the_range_and_escape_drops_it(self) -> None:
        self.open()
        dialog = self.page.locator(".week-new .week-detail")
        for from_, to in (((14, 15), (15, 0)), ((15, 0), (14, 15))):
            with self.subTest(from_=from_):
                self.page.mouse.move(*self.at(3, *from_))
                self.page.mouse.down()
                self.page.mouse.move(*self.at(3, *to), steps=5)
                expect(self.page.locator(".week-select")).to_be_visible()
                self.page.mouse.up()
                expect(dialog.get_by_label("Start time")).to_have_value("14:15")
                expect(dialog.get_by_label("Duration (min)")).to_have_value("45")
                self.page.keyboard.press("Escape")
                expect(dialog).to_have_count(0)

        self.page.mouse.move(*self.at(3, 10))
        self.page.mouse.down()
        self.page.mouse.move(*self.at(3, 11), steps=5)
        self.page.keyboard.press("Escape")
        self.page.mouse.up()
        expect(self.page.locator(".week-select")).to_have_count(0)
        expect(dialog).to_have_count(0)
        self.assertFalse(Series.objects.exists())
        self.assert_no_js_errors()

    def test_moving_a_block_adds_nothing(self) -> None:
        Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=self.start(2, 10), duration_minutes=60)
        self.open()

        self.page.mouse.move(*self.at(2, 10, 15))
        self.page.mouse.down()
        self.page.mouse.move(*self.at(4, 10, 15), steps=8)
        self.page.mouse.up()

        expect(self.page.locator(".week-col").nth(4).locator(".week-event")).to_have_count(1)
        expect(self.page.locator(".week-new")).to_have_count(0)
        self.assertEqual((Series.objects.count(), Skip.objects.count()), (1, 1))
        self.assert_no_js_errors()

    def test_a_project_and_a_step_are_added_by_keyboard_on_a_phone(self) -> None:
        self.open(375, 800)
        add = self.page.get_by_role("button", name="Add", exact=True)
        dialog = self.page.locator(".week-new .week-detail")

        add.focus()
        self.page.keyboard.press("Enter")
        self.page.get_by_role("button", name="Step", exact=True).press("Enter")
        dialog.get_by_role("button", name="Create a project").press("Enter")
        expect(dialog.get_by_label("Title")).to_be_focused()
        self.page.keyboard.type("Reading")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#messages")).to_contain_text("Added Reading")

        add.click()
        self.page.get_by_role("button", name="Step", exact=True).click()
        expect(dialog.get_by_label("Title")).to_be_focused()  # or what is typed next may land there
        dialog.get_by_label("Title").fill("Chapter 1")
        dialog.get_by_label("Duration (min)").fill("30")
        dialog.get_by_role("button", name="Add step").click()
        expect(self.page.locator("#messages")).to_contain_text("Added Chapter 1 to Reading")
        self.assertEqual(Step.objects.get().duration_minutes, 30)
        self.assert_no_js_errors()

    def test_a_refusal_keeps_what_was_typed(self) -> None:
        self.open()
        self.page.get_by_role("button", name="Add", exact=True).click()
        self.page.get_by_role("button", name="Event", exact=True).click()
        dialog = self.page.locator(".week-new .week-detail")
        dialog.get_by_label("Title").fill("   ")  # the browser lets it through, the form doesn't

        dialog.get_by_role("button", name="Create event").click()

        expect(dialog.locator(".add-errors")).to_contain_text("Enter a title.")
        expect(dialog.get_by_label("Title")).to_have_value("   ")
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_have_count(0)
        self.assertFalse(Series.objects.exists())

    def test_a_tap_books_on_a_touch_screen(self) -> None:
        browser = self.page.context.browser
        assert browser is not None
        context = browser.new_context(has_touch=True, viewport={"width": 375, "height": 800})
        self.addCleanup(context.close)
        context.add_cookies(self.page.context.cookies())  # type: ignore[arg-type]  # what one gives, the other takes
        page = context.new_page()
        page.goto(self.url(self.week))

        column: Any = page.locator(".week-col").nth(0).bounding_box()
        page.touchscreen.tap(column["x"] + 30, column["y"] + column["height"] * 3 / 18)

        expect(page.locator(".week-new").get_by_label("Start time")).to_have_value("09:00")
        expect(page.locator(".week-new .week-detail")).to_be_visible()  # the tap didn't go on to close it
