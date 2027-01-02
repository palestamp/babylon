"""The times of an event, in Edit event: lines that open, as the steps of a project do."""

from datetime import datetime, time, timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Dialog, Locator, expect

from planner.models import EventTime, Series
from planner.services.scheduler import replan
from planner.test_browser.test_planner import zone_at
from webapp.harness import BrowserTestCase, browser_test


@override_settings(TIME_ZONE=zone_at(13))
@browser_test
class TestEditEvent(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.monday = timezone.localdate() + timedelta(days=7 - timezone.localdate().weekday())
        self.gym = Series.objects.create(
            title="Gym",
            kind=Series.Kind.RECURRING,
            rrule="FREQ=WEEKLY;BYDAY=TU,TH",
            start=self.at(1, 20),
            duration_minutes=120,
        )
        self.saturday = EventTime.objects.create(
            series=self.gym, start=self.at(5, 17), duration_minutes=120, rrule="FREQ=WEEKLY"
        )
        replan()
        self.edit = self.url(reverse("planner:series_edit", args=[self.gym.pk]))

    def at(self, days: int, hour: int) -> datetime:
        return timezone.make_aware(datetime.combine(self.monday + timedelta(days=days), time(hour)))

    def line(self, key: object) -> Locator:
        return self.page.locator(f"#time-{key}")

    def test_one_save_saves_the_event_and_every_time(self) -> None:
        self.page.goto(self.edit)
        first, second = self.line("first"), self.line(self.saturday.pk)
        self.page.fill("#id_title", "Gym with Ann")
        first.locator("summary").click()
        self.assert_accessible()
        first.locator("[name$=start_1]").fill("19:00")
        second.locator("summary").click()  # several may be open
        second.locator("[name$=duration_minutes]").fill("60")
        expect(self.page.get_by_role("button", name="Save changes")).to_have_count(1)
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.locator(".series-title h2")).to_have_text("Gym with Ann")
        expect(self.page.get_by_title("Edit time")).to_have_text(["Tue, Thu, 19:00–21:00", "Sat, 17:00–18:00"])
        self.assert_no_js_errors()

    def test_a_line_says_that_it_is_not_saved_also_while_it_is_closed(self) -> None:
        self.page.goto(self.edit)
        first, second = self.line("first"), self.line(self.saturday.pk)
        unsaved = second.get_by_text("Unsaved changes")
        second.locator("summary").click()
        second.locator(".repeat-choice").select_option("FREQ=MONTHLY")
        expect(unsaved).to_be_visible()
        second.locator("summary").click()
        expect(second.locator("[name$=start_0]")).to_be_hidden()
        expect(unsaved).to_be_visible()
        expect(first.get_by_text("Unsaved changes")).to_be_hidden()
        self.assert_accessible()

        second.locator("summary").click()
        expect(second.locator(".repeat-choice")).to_have_value("FREQ=MONTHLY")
        second.locator(".repeat-choice").select_option("FREQ=WEEKLY")  # as it was
        expect(unsaved).to_be_hidden()

        second.get_by_label("Delete this time").check()
        expect(second.get_by_text("Will be deleted")).to_be_visible()
        expect(second.locator("[name$=start_0]")).to_be_disabled()
        second.get_by_label("Delete this time").uncheck()
        expect(second.get_by_text("Will be deleted")).to_be_hidden()
        expect(second.locator("[name$=start_0]")).to_be_enabled()
        self.assert_no_js_errors()

    def test_leaving_with_a_time_that_is_not_saved_asks_first(self) -> None:
        asked: list[str] = []

        def stay(dialog: Dialog) -> None:
            asked.append(dialog.type)
            dialog.dismiss()

        self.page.on("dialog", stay)
        self.page.goto(self.edit)
        first = self.line("first")
        first.locator("summary").click()
        first.locator("[name$=duration_minutes]").fill("45")
        self.page.get_by_role("link", name="← Gym").click()
        expect(first.locator("[name$=duration_minutes]")).to_have_value("45")
        self.assertEqual(asked, ["beforeunload"])
        self.page.get_by_role("link", name="Cancel").click()  # says it itself
        expect(self.page.get_by_title("Edit time")).to_have_count(2)
        self.assertEqual(asked, ["beforeunload"])

    def test_what_is_wrong_is_in_an_open_line_and_the_rest_is_kept(self) -> None:
        self.page.goto(self.edit)
        first, second = self.line("first"), self.line(self.saturday.pk)
        first.locator("summary").click()
        first.locator("[name$=duration_minutes]").fill("")
        first.locator("summary").click()  # closed over a field that must be filled in
        self.page.get_by_role("button", name="Save changes").click()
        expect(first.locator("[name$=duration_minutes]")).to_be_focused()
        first.locator("[name$=duration_minutes]").fill("100")

        second.locator("summary").click()
        second.locator("[name$=start_0]").fill(self.at(1, 0).date().isoformat())
        second.locator("[name$=start_1]").fill("21:00")
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_text("This overlaps another time of this event")).to_be_visible()
        for line in (first, second):
            expect(line.get_by_text("Unsaved changes")).to_be_visible()
        expect(first.locator("[name$=duration_minutes]")).to_have_value("100")
        expect(second.locator("[name$=start_1]")).to_have_value("21:00")
        self.saturday.refresh_from_db()
        self.assertEqual(self.saturday.start, self.at(5, 17))
        self.assert_no_js_errors()

    def test_new_times_are_added_and_taken_away_before_they_are_saved(self) -> None:
        self.page.goto(self.edit)
        add = self.page.get_by_role("button", name="Add time")
        add.click()
        expect(self.line("new-1").locator("[name$=start_0]")).to_be_focused()
        expect(self.line("new-1").get_by_text("Unsaved changes")).to_be_visible()
        add.click()
        self.assert_accessible()
        self.line("new-1").get_by_role("button", name="Remove").click()
        expect(self.line("new-1")).to_have_count(0)
        new = self.line("new-2")
        new.locator("[name$=start_0]").fill(self.at(6, 0).date().isoformat())
        new.locator("[name$=start_1]").fill("10:00")
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_title("Edit time")).to_have_text(
            ["Tue, Thu, 20:00–22:00", "Sat, 17:00–19:00", "Sun, 10:00–12:00"]
        )
        self.assert_no_js_errors()

    def test_a_skipped_date_is_restored_with_the_rest(self) -> None:
        for days in (5, 12):
            self.saturday.skips.create(original_start=self.at(days, 17))
        self.page.goto(self.edit)
        line = self.line(self.saturday.pk)
        expect(line.locator("summary")).to_contain_text("2 skipped dates")
        expect(self.line("first").locator("summary")).not_to_contain_text("skipped")
        line.locator("summary").click()
        line.get_by_label("Restore").first.check()
        expect(line.get_by_text("Unsaved changes")).to_be_visible()
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.locator(".series-title h2")).to_have_text("Gym")
        self.assertEqual([skip.original_start for skip in self.saturday.skips.all()], [self.at(12, 17)])
        self.assert_no_js_errors()

    def test_the_week_leads_to_the_time_of_a_block(self) -> None:
        self.page.goto(self.url(f"{reverse('planner:week')}?start={self.monday.isoformat()}"))
        self.page.locator(".week-col").nth(5).locator(".week-event", has_text="Gym").click()
        self.page.get_by_role("link", name="Edit time").click()
        expect(self.line(self.saturday.pk).locator("[name$=start_1]")).to_have_value("17:00")
        expect(self.line(self.saturday.pk).locator("[name$=start_1]")).to_be_visible()
        expect(self.line("first").locator("[name$=start_1]")).to_be_hidden()
        self.assert_no_js_errors()
