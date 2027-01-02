"""What you do to a step, in the week's dialog and on its project's page: its window, its notes, exact times, progress."""

import re
from datetime import date, datetime, time, timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Locator, expect

from planner.models import Revision, Series, Step, StepPart
from planner.services import editing
from planner.services.scheduler import replan
from planner.services.windows import at_said, date_said, due_on
from planner.test_browser.test_planner import zone_at
from webapp.harness import BrowserTestCase, browser_test

VIEWS = ("week", "series")
NARROW = {"width": 320, "height": 800}
EDIT = "Edit description and dates"
FIX = "form[data-editor=fix] button[type=submit]"


@override_settings(TIME_ZONE=zone_at(13))
@browser_test
class TestStepPanel(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        today = timezone.localdate()
        self.monday = today + timedelta(days=7 - today.weekday())  # next week, so that nothing depends on today
        self.chain = Series.objects.create(title="Ethics", kind=Series.Kind.CHAIN, not_before=self.at(0, 9))
        self.step = Step.objects.create(
            series=self.chain, position=1, title="Kant", duration_minutes=105, amount=7, unit="questions"
        )
        self.later = Step.objects.create(series=self.chain, position=2, title="Hume", duration_minutes=60)
        replan()

    def at(self, day: int, hour: int, minute: int = 0) -> datetime:
        """A time on a day of next week, by the number of days after its Monday."""
        return timezone.make_aware(datetime.combine(self.monday + timedelta(days=day), time(hour, minute)))

    def day(self, number: int) -> date:
        return self.monday + timedelta(days=number)

    def stored(self) -> Step:
        return Step.objects.get(pk=self.step.pk)

    def next_part(self, step: Step | None = None) -> StepPart:
        part = (step or self.step).parts.filter(done_at=None).order_by("index").first()
        assert part is not None
        return part

    def show(self, view: str, step: Step | None = None) -> Locator:
        """Open the step where it is shown, and return what it is shown in."""
        step = step or self.step
        self.page.goto("about:blank")  # another hash alone would not load the page again
        if view == "week":
            part = self.next_part(step)
            self.page.goto(self.url(f"{reverse('planner:week')}?start={timezone.localdate(part.start)}#part-{part.pk}"))
            panel = self.page.locator(".week-detail")
        else:
            self.page.goto(self.url(f"{reverse('planner:series_detail', args=[self.chain.pk])}#step-{step.pk}"))
            panel = self.page.locator(f"#step-{step.pk}")
        expect(panel.locator(".step-progress")).to_be_visible()
        return panel

    def press(self, panel: Locator, name: str) -> None:
        panel.get_by_role("button", name=name, exact=True).click()

    def fix(self, panel: Locator) -> None:
        """Save the exact time: the button that opens its editor has the same name, and goes only a moment later."""
        panel.locator(FIX).click()

    def saved(self, text: str) -> None:
        expect(self.page.locator("#messages")).to_contain_text(text)

    def assert_fits(self, panel: Locator) -> None:
        """Nothing makes the page or the panel scroll sideways, and no two controls lie over each other."""
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        self.assertLessEqual(panel.evaluate("(element) => element.scrollWidth - element.clientWidth"), 0)
        over = panel.evaluate(
            """(panel) => {
                const seen = [...panel.querySelectorAll('.step-panel button, .step-panel a, .step-panel input, .step-panel select, .step-panel textarea')]
                    .filter((element) => element.type !== 'hidden' && element.offsetParent !== null);
                const text = (element) => { const range = document.createRange(); range.selectNodeContents(element); return range.getBoundingClientRect(); };
                const boxes = seen.map((element) => [element.textContent || element.name, element.matches('button, a') ? text(element) : element.getBoundingClientRect()]);
                return boxes.flatMap(([name, a], i) => boxes.slice(i + 1)
                    .filter(([, b]) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
                    .map(([other]) => `${name} / ${other}`));
            }"""
        )
        self.assertEqual(over, [])

    # --- the window

    def test_a_window_is_set_changed_and_undone_in_the_week_and_seen_on_the_projects_page(self) -> None:
        for view in VIEWS[::-1]:
            with self.subTest(view):
                panel = self.show(view)
                begins = f"{date_said(self.at(0, 9))} from the project"  # none of its own
                expect(panel.locator(".step-window")).to_contain_text(begins)
                expect(panel.locator(".step-window")).to_contain_text("No deadline")
        self.press(panel, EDIT)
        panel.get_by_label("Earliest start, date").fill(self.day(2).isoformat())
        panel.get_by_label("Earliest start, time (optional)").fill("15:00")
        panel.get_by_label("Deadline, date").fill(self.day(5).isoformat())
        self.press(panel, "Save changes")
        self.saved("Dates saved for “Kant”.")

        step = self.stored()
        self.assertEqual((step.not_before, step.deadline), (self.at(2, 15), self.at(6, 0)))
        self.assertGreaterEqual(self.next_part().start, self.at(2, 15))
        for view in VIEWS[::-1]:
            with self.subTest(view):
                panel = self.show(view)
                expect(panel.locator(".step-window")).to_contain_text(date_said(self.at(2, 15)))
                expect(panel.locator(".step-window")).to_contain_text(date_said(self.at(6, 0), ends=True))

        # each end is cleared by itself, and cancelling brings it back
        self.press(panel, EDIT)
        self.press(panel, "Clear earliest start")
        expect(panel.get_by_label("Earliest start, date")).to_have_value("")
        expect(panel.get_by_label("Deadline, date")).to_have_value(self.day(5).isoformat())
        self.press(panel, "Cancel")
        expect(panel.locator(".step-window")).to_contain_text(date_said(self.at(2, 15)))
        expect(panel.get_by_role("button", name=EDIT)).to_be_focused()
        self.press(panel, EDIT)
        self.press(panel, "Clear earliest start")
        self.press(panel, "Clear deadline")
        self.press(panel, "Save changes")
        self.saved("Earliest start: none · Deadline: none")
        self.assertEqual((self.stored().not_before, self.stored().deadline), (None, None))

        self.page.locator("#messages").get_by_role("button", name="Undo").click()
        self.saved("Undid")
        self.assertEqual((self.stored().not_before, self.stored().deadline), (self.at(2, 15), self.at(6, 0)))
        self.assert_no_js_errors()

    def test_errors_keep_a_window_from_being_saved_and_warnings_do_not(self) -> None:
        busy = {"kind": Series.Kind.SINGLE, "start": self.at(0, 9), "duration_minutes": 180}
        Series.objects.create(title="Course", **busy)
        replan()  # from noon on
        panel = self.show("week")
        self.press(panel, EDIT)
        start, hour = panel.get_by_label("Earliest start, date"), panel.get_by_label("Earliest start, time (optional)")
        due, by = panel.get_by_label("Deadline, date"), panel.get_by_label("Deadline, time (optional)")
        save, warned = panel.get_by_role("button", name="Save changes"), panel.locator("form .step-trouble")

        hour.fill("15:00")
        expect(panel.get_by_text("Enter a date as well.")).to_have_count(1)
        expect(save).to_be_disabled()
        start.fill(self.day(3).isoformat())
        expect(save).to_be_enabled()
        due.fill(self.day(3).isoformat())
        by.fill("15:00")
        expect(panel.get_by_text("The deadline must be after the earliest start.")).to_be_visible()
        expect(save).to_be_disabled()
        by.fill("16:00")
        expect(warned).to_contain_text(
            "There is only 1 hour between these dates. This step requires 1 hour 45 minutes."
        )
        expect(save).to_be_enabled()
        self.press(panel, "Clear earliest start")
        due.fill(self.day(0).isoformat())
        by.fill("13:00")
        expect(warned).to_contain_text("The projected finish is after this deadline.")
        expect(save).to_be_enabled()
        save.click()
        self.saved("Dates saved for “Kant”.")
        self.assertEqual(self.stored().deadline, self.at(0, 13))
        for view in VIEWS:
            with self.subTest(view):
                expect(self.show(view).locator(".step-trouble")).to_contain_text(
                    "The projected finish is after the deadline."
                )
        self.assert_no_js_errors()

    def test_what_the_server_refuses_keeps_the_draft(self) -> None:
        panel = self.show("week")
        self.press(panel, EDIT)
        panel.get_by_label("Deadline, date").fill(self.day(5).isoformat())
        editing.set_done(self.step, True)  # meanwhile, on another device
        self.press(panel, "Save changes")
        expect(panel.get_by_text("The dates of a completed step can't be changed.")).to_be_visible()
        expect(panel.get_by_label("Deadline, date")).to_have_value(self.day(5).isoformat())
        self.assert_no_js_errors()

    def test_a_deadline_of_the_project_or_a_later_step_is_told_from_its_own(self) -> None:
        Series.objects.filter(pk=self.chain.pk).update(deadline=self.at(6, 0))
        Step.objects.filter(pk=self.later.pk).update(deadline=self.at(4, 0))
        Step.objects.filter(pk=self.step.pk).update(deadline=self.at(5, 0))
        replan()
        for view in VIEWS:
            with self.subTest(view):
                window = self.show(view).locator(".step-window")
                expect(window).to_contain_text(f"{date_said(self.at(4, 0), ends=True)} from “Hume”")
                expect(self.show(view, self.later).locator(".step-window")).not_to_contain_text("from “")
        panel = self.show("week")
        self.press(panel, EDIT)
        self.press(panel, "Clear deadline")
        asked = f"This step must be completed before “Hume”, which is due on {due_on(self.at(4, 0))}."
        expect(panel.locator("form")).to_contain_text(asked)  # it stays
        self.press(panel, "Save changes")
        self.saved("Dates saved for “Kant”.")
        expect(self.show("week").locator(".step-window")).to_contain_text("from “Hume”")
        self.assert_no_js_errors()

    def test_a_new_start_says_that_it_releases_a_fixed_time_and_a_deadline_leaves_it(self) -> None:
        released = f"Saving will remove the fixed time of the block {at_said(self.at(1, 10))}."
        editing.place_part(self.next_part(), self.at(1, 10))
        panel = self.show("week")
        expect(panel).to_contain_text("Fixed time")
        self.press(panel, EDIT)
        panel.get_by_label("Deadline, date").fill(self.day(5).isoformat())
        expect(panel.locator("form .step-trouble")).to_be_hidden()
        panel.get_by_label("Earliest start, date").fill(self.day(2).isoformat())
        expect(panel.locator("form .step-trouble")).to_contain_text(released)
        self.press(panel, "Clear earliest start")
        self.press(panel, "Save changes")
        self.saved("Dates saved for “Kant”.")
        self.assertTrue(self.next_part().pinned)

        # the step's form, where the project's page leads, says the same
        self.show("series").get_by_role("link", name="Edit step").click()
        expect(self.page.get_by_text(released)).to_be_hidden()
        self.page.fill("#id_not_before_0", self.day(2).isoformat())
        expect(self.page.get_by_text(released)).to_be_visible()
        self.page.get_by_role("button", name="Clear earliest start").click()
        expect(self.page.get_by_text(released)).to_be_hidden()
        self.page.fill("#id_not_before_0", self.day(2).isoformat())
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.locator(f"#step-{self.step.pk} .step-window")).to_contain_text(date_said(self.at(2, 0)))
        self.assertFalse(self.next_part().pinned)
        self.assertGreaterEqual(self.next_part().start, self.at(2, 0))
        self.assert_no_js_errors()

    def test_the_forms_clear_each_date_with_its_time(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(not_before=self.at(2, 15), deadline=self.at(6, 12))
        Series.objects.filter(pk=self.chain.pk).update(deadline=self.at(6, 12))
        for item, url in (
            (self.step, reverse("planner:step_edit", args=[self.step.pk])),
            (self.chain, reverse("planner:series_edit", args=[self.chain.pk])),
        ):
            with self.subTest(url):
                self.page.goto(self.url(url))
                clear = self.page.get_by_role("button", name="Clear earliest start")
                clear.click()
                expect(clear).to_be_hidden()  # nothing is left to clear
                for name in ("#id_not_before_0", "#id_not_before_1"):
                    expect(self.page.locator(name)).to_have_value("")
                expect(self.page.locator("#id_deadline_1")).to_have_value("12:00")  # the other stays
                self.page.get_by_role("button", name="Clear deadline").click()
                self.page.get_by_role("button", name="Save changes").click()
                self.page.wait_for_url(f"**/series/{self.chain.pk}/**")
                item.refresh_from_db()
                self.assertEqual((item.not_before, item.deadline), (None, None))
        self.assert_no_js_errors()

    def test_work_without_a_slot_says_so_and_can_be_given_one(self) -> None:
        editing.place_part(self.next_part(self.later), self.at(0, 9, 30))  # half an hour is left before it
        self.assertTrue(self.next_part().no_room)
        for view in VIEWS:
            with self.subTest(view):
                panel = self.show(view)
                expect(
                    panel.locator(".step-planned, .step-trouble, .step-blocks").filter(has_text="Unscheduled")
                ).not_to_have_count(0)
        panel = self.show("week")
        self.press(panel, "Set fixed time")
        panel.get_by_label("Date", exact=True).fill(self.day(0).isoformat())
        panel.get_by_label("Start time", exact=True).fill("07:00")
        expect(panel.locator("form .step-trouble")).to_contain_text("This project starts on")
        self.press(panel, "Cancel")
        editing.unpin_part(self.next_part(self.later))

        # no day has so much free time in one go: it has no part, so only the project's page shows it
        Step.objects.filter(pk=self.step.pk).update(duration_minutes=600)
        replan()
        self.assertFalse(self.step.parts.exists())
        panel = self.show("series")
        expect(panel.locator(".step-window ~ .step-trouble")).to_contain_text("longer than the maximum block duration")
        expect(panel.get_by_text("Unscheduled")).not_to_have_count(0)
        expect(panel.get_by_role("link", name="Open in week")).to_have_count(0)
        self.assert_no_js_errors()

    # --- an exact time

    def test_an_exact_time_keeps_the_length_and_says_where_it_ends(self) -> None:
        editing.place_part(self.next_part(), self.at(1, 9), 60)
        panel = self.show("week")
        self.press(panel, "Change time")
        clock, said = panel.get_by_label("Start time", exact=True), panel.locator("form .step-said")
        clock.fill("23:30")
        expect(said).to_contain_text(f"Ends on {self.day(2):%A} {self.day(2).day} {self.day(2):%B} at 00:30.")
        clock.fill("11:00")
        expect(said).to_contain_text("Ends at 12:00.")
        self.fix(panel)
        self.saved("Fixed “Kant” on")
        part = self.next_part()
        self.assertEqual((part.start, part.end), (self.at(1, 11), self.at(1, 12)))

        panel = self.show("week")
        self.press(panel, "Change time")
        self.press(panel, "Change duration")
        panel.get_by_label("Duration (min)").fill("90")
        expect(said).to_contain_text("The estimated duration of this step will increase from 1 h to 1 h 30 min.")
        self.fix(panel)
        self.saved("Fixed “Kant” on")
        self.assertEqual((self.next_part().end, self.stored().duration_minutes), (self.at(1, 12, 30), 90))

        self.press(self.show("week"), "Schedule automatically")
        expect(self.page.locator(".week-detail")).to_have_count(0)
        self.assertFalse(self.next_part().pinned)
        self.assert_no_js_errors()

    def test_an_exact_time_outside_the_window_is_said_before_it_is_changed(self) -> None:
        editing.set_window(self.step, self.at(1, 9), self.at(3, 12))
        panel = self.show("week")
        self.press(panel, "Set fixed time")
        panel.get_by_label("Date", exact=True).fill(self.day(0).isoformat())
        expect(panel.get_by_text("This is before the earliest start. Edit the step's dates first.")).to_be_visible()
        expect(panel.locator(FIX)).to_be_disabled()
        panel.get_by_label("Date", exact=True).fill(self.day(3).isoformat())
        panel.get_by_label("Start time", exact=True).fill("11:00")
        expect(panel.locator("form .step-trouble")).to_contain_text(
            "This block will finish 45 minutes after the deadline."
        )
        expect(panel.locator(FIX)).to_be_enabled()
        self.assert_no_js_errors()

    def test_an_exact_time_on_something_else_says_what_it_overlaps(self) -> None:
        Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=self.at(1, 10), duration_minutes=60)
        replan()
        panel = self.show("week")
        self.press(panel, "Set fixed time")
        panel.get_by_label("Date", exact=True).fill(self.day(1).isoformat())
        panel.get_by_label("Start time", exact=True).fill("10:00")
        self.fix(panel)
        self.saved("Overlaps with “Dentist”.")
        self.assertEqual(self.next_part().start, self.at(1, 10))
        self.assert_no_js_errors()

    def test_an_exact_time_says_what_it_would_overlap_before_it_is_saved(self) -> None:
        Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=self.at(1, 10), duration_minutes=60)
        replan()
        stood = self.next_part().start
        panel = self.show("week")
        self.press(panel, "Set fixed time")
        warned = panel.locator("form .step-trouble")
        panel.get_by_label("Date", exact=True).fill(self.day(1).isoformat())
        panel.get_by_label("Start time", exact=True).fill("10:00")
        expect(warned).to_contain_text("This block will overlap “Dentist” by 1 hour.")
        expect(panel.locator(FIX)).to_be_enabled()  # a warning, not a refusal
        self.assert_accessible()
        panel.get_by_label("Start time", exact=True).fill("09:00")
        expect(warned).to_contain_text("This block will overlap “Dentist” by 45 minutes.")
        panel.get_by_label("Start time", exact=True).fill("12:00")  # free: the warning goes
        expect(warned).not_to_contain_text("overlap")

        self.press(panel, "Cancel")
        self.assertEqual((self.next_part().start, self.next_part().pinned), (stood, False))
        self.assertFalse(Revision.objects.exists())  # asking saves nothing
        self.assert_no_js_errors()

    def _drop(self, day: int, hour: int) -> None:
        """Drag the step's block to an hour of a day of its week."""
        self.page.goto(self.url(f"{reverse('planner:week')}?start={self.monday}"))
        box = self.page.locator(".week-event", has_text="Kant").first.bounding_box()
        column = self.page.locator(".week-col").nth(day).bounding_box()
        assert box is not None and column is not None
        start = timezone.localtime(self.next_part().start)
        by = (hour - start.hour - start.minute / 60) * column["height"] / 18
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(column["x"] + column["width"] / 2, box["y"] + 8 + by, steps=8)
        self.page.mouse.up()

    def test_a_drop_outside_the_window_asks_first(self) -> None:
        editing.set_window(self.step, self.at(1, 10), self.at(2, 14))
        asked, monday = self.page.locator(".week-scope"), self.day(0)

        self._drop(0, 10)
        expect(asked).to_contain_text(
            f"This will also change the step's earliest start to {monday:%A} {monday.day} {monday:%B} at 10:00."
        )
        asked.get_by_role("button", name="Cancel").click()
        expect(asked).to_have_count(0)
        self.assertEqual(self.stored().not_before, self.at(1, 10))

        self._drop(2, 13)
        expect(asked).to_contain_text("This block will finish 45 minutes after the deadline.")
        asked.get_by_role("button", name="Fix it here anyway").click()
        self.saved("Kant")
        self.assertEqual(self.next_part().start, self.at(2, 13))

        self._drop(0, 10)
        asked.get_by_role("button", name="Fix it here anyway").click()
        self.saved("Kant")
        expect(self.page.locator(".week-col").first.locator(".week-event.pinned")).to_have_count(1)
        self.assertEqual(self.stored().not_before, self.at(0, 10))  # the window went along
        self.assert_no_js_errors()

    # --- progress

    def test_a_total_is_entered_from_either_page_and_finishes_the_step(self) -> None:
        for view, other in (VIEWS, VIEWS[::-1]):
            with self.subTest(view):
                before = self.show(view)
                expect(before.locator(".step-progress")).to_have_text(
                    "0 of 7 questions completed · 1 h 45 min remaining"
                )
                self.press(before, "Log progress")
                before.locator("input[name=reached]").fill("3")
                before.locator("select[name=resume]").select_option("two_hours")
                self.press(before, "Save progress")
                self.saved("Work resumes")

                panel = self.show(other)
                expect(panel.locator(".step-progress")).to_contain_text("3 of 7 questions completed")
                # when it goes on shows there
                expect(panel.locator(".step-window")).not_to_contain_text("No start date")
                self.press(panel, "Log progress")
                total, said = panel.locator("input[name=reached]"), panel.locator("form .step-said")
                total.fill("3")
                expect(panel.get_by_text("Enter a total from 4 to 7.")).to_be_visible()
                expect(panel.get_by_role("button", name="Save progress")).to_be_disabled()
                total.fill("5")
                expect(said).to_have_text("2 more questions · 2 remaining")
                self.press(panel, "Save progress")
                self.saved("Work resumes")
                done = self.step.parts.filter(done_at__isnull=False).order_by("index")
                self.assertEqual([part.amount for part in done], [3, 2])

                panel = self.show(view)
                self.press(panel, "Log progress")
                total = panel.locator("input[name=reached]")
                total.fill("7")
                expect(panel.locator("form .step-said")).to_have_text("2 more questions · Step completed")
                expect(panel.locator("select[name=resume]")).to_be_hidden()
                self.press(panel, "Save progress")
                self.saved("Step completed")
                self.assertIsNotNone(self.stored().done_at)

                for _ in range(3):  # back to the beginning
                    latest = self.step.parts.filter(done_at__isnull=False).order_by("-index").first()
                    assert latest is not None
                    editing.set_part_done(latest, False)
                editing.set_window(self.step, None, None)
        self.assert_no_js_errors()

    def test_time_only_work_keeps_its_minutes(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(amount=None, unit="")
        for view in VIEWS:
            with self.subTest(view):
                panel = self.show(view)
                left = panel.locator(".step-progress")
                expect(left).to_contain_text("remaining")
                expect(left).not_to_contain_text("completed")
                self.press(panel, "Log progress")
                panel.locator("input[name=minutes]").fill("2")
                expect(panel.get_by_role("button", name="Save progress")).to_be_disabled()
                panel.locator("input[name=minutes]").fill("20")
                expect(panel.locator("form .step-said")).to_contain_text("20 min worked · ")
                self.press(panel, "Save progress")
                self.saved("20 minutes completed · Work resumes")
        self.assertEqual(self.step.parts.filter(done_at__isnull=False).count(), 2)
        self.assert_no_js_errors()

    def test_several_parts_are_finished_in_order_and_reopened(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(
            duration_minutes=140, splittable=True, min_part_minutes=70, amount=None, unit=""
        )
        for day in (0, 1):  # an hour and a quarter free on two days
            for begins, hours in ((0, 9), (10.25, 13.75)):
                start = self.at(day, 0) + timedelta(hours=begins)
                Series.objects.create(
                    title="Busy", kind=Series.Kind.SINGLE, start=start, duration_minutes=int(hours * 60)
                )
        replan()
        self.assertEqual(self.step.parts.count(), 2)
        last = self.step.parts.order_by("index").last()
        assert last is not None
        self.page.goto(self.url(f"{reverse('planner:week')}?start={self.monday}#part-{last.pk}"))
        dialog = self.page.locator(".week-detail")
        expect(dialog.locator(".modal-part")).to_have_text("Block 2 of 2")
        expect(dialog).to_contain_text("Complete block 1 first.")
        expect(dialog.get_by_role("button", name="Log progress")).to_have_count(0)
        expect(self.show("week", self.later)).to_contain_text("Complete “Kant” first.")

        panel = self.show("series")
        expect(panel.locator(".step-upcoming")).to_have_count(2)
        expect(panel.get_by_role("button", name="Log progress")).to_have_count(1)  # for the next one only
        self.press(panel, "Complete block 1")  # as a screen reader hears it
        expect(panel.locator(".step-upcoming")).to_have_count(1)
        expect(panel.get_by_role("button", name="Complete step")).to_be_visible()
        recorded = panel.locator(".step-completed")
        expect(recorded.locator("li")).to_be_hidden()
        recorded.locator("summary").click()
        expect(recorded.locator("li")).to_contain_text(re.compile(r"Block 1 · .+ · 1 h 10 min"))
        self.press(panel, "Reopen block 1")
        expect(panel.locator(".step-upcoming")).to_have_count(2)
        self.assert_no_js_errors()

    # --- notes, and moving between the pages

    def test_notes_are_written_in_the_week_and_read_on_both_pages(self) -> None:
        dialog = self.show("week")
        self.press(dialog, EDIT)
        notes = dialog.get_by_label("Description", exact=True)
        expect(notes).to_be_focused()
        notes.fill("Section I\nand the preface")
        self.press(dialog, "Save changes")
        self.saved("Description saved for “Kant”.")
        expect(self.show("series").locator(".step-description")).to_have_text("Section I\nand the preface")
        dialog = self.show("week")
        expect(dialog.locator(".step-description")).to_have_text("Section I\nand the preface")
        self.press(dialog, EDIT)
        notes.fill("Something else")
        self.press(dialog, "Cancel")
        expect(dialog.locator(".step-description")).to_have_text("Section I\nand the preface")
        self.assert_no_js_errors()

    def test_the_pages_lead_to_each_other(self) -> None:
        self.show("week").locator("h3 .modal-step").click()  # the title
        panel = self.page.locator(f"#step-{self.step.pk}")
        expect(panel.locator(".step-progress")).to_be_visible()
        panel.get_by_role("link", name="Open in week").click()
        expect(self.page.locator(".week-detail h3")).to_contain_text("Kant")
        self.show("series").get_by_role("link", name="Edit step").click()
        self.page.fill("#id_title", "Kant I")
        self.page.get_by_role("button", name="Save changes").click()
        expect(panel.locator(".step-progress")).to_be_visible()  # back to the step, open
        expect(panel.locator(".step-title")).to_have_text("Kant I")
        self.assert_no_js_errors()

    # --- one editor at a time

    def test_a_draft_is_never_thrown_away_by_something_else(self) -> None:
        held = "Save or cancel this edit first."
        dialog = self.show("week")
        self.press(dialog, EDIT)
        self.press(dialog, "Set fixed time")  # nothing typed: the other one opens instead
        expect(dialog.locator("form[data-editor]")).to_have_count(1)
        self.press(dialog, "Cancel")
        self.press(dialog, EDIT)
        due = dialog.get_by_label("Deadline, date")
        due.fill(self.day(5).isoformat())
        tries = {
            "another editor": lambda: self.press(dialog, "Set fixed time"),
            "the cross": lambda: dialog.locator(".modal-close").click(),
            "Escape": lambda: due.press("Escape"),
            "the backdrop": lambda: self.page.mouse.click(5, 5),
            "a link": lambda: dialog.locator("h3 .modal-step").click(),
        }
        for name, attempt in tries.items():
            with self.subTest(name):
                attempt()
                expect(dialog.get_by_text(held)).to_be_visible()
                expect(due).to_have_value(self.day(5).isoformat())
                due.dispatch_event("input")
                expect(dialog.get_by_text(held)).to_be_hidden()
        self.press(dialog, "Cancel")

        panel = self.show("series")
        self.press(panel, "Log progress")
        total = panel.locator("input[name=reached]")
        total.fill("3")
        panel.get_by_role("link", name="Edit step").click()
        expect(panel.get_by_text(held)).to_be_visible()
        panel.locator("summary").first.click()  # folded away and back, it is still there
        panel.locator("summary").first.click()
        expect(total).to_have_value("3")
        self.press(panel, "Cancel")
        self.assertFalse(Revision.objects.exists())
        self.assert_no_js_errors()

    def test_it_is_worked_by_keyboard_alone(self) -> None:
        dialog = self.show("week")
        dialog.get_by_role("button", name=EDIT).focus()
        self.page.keyboard.press("Enter")
        expect(dialog.get_by_label("Description", exact=True)).to_be_focused()
        dialog.get_by_label("Deadline, date").fill(self.day(5).isoformat())
        dialog.get_by_label("Deadline, date").press("Enter")
        self.saved("Dates saved for “Kant”.")
        expect(self.page.locator(".week-event", has_text="Kant")).to_be_focused()
        self.assertEqual(self.stored().deadline, self.at(6, 0))
        # Tab stays inside the dialog, also from a text field
        dialog = self.show("week")
        self.press(dialog, EDIT)
        for _ in range(12):
            self.page.keyboard.press("Tab")
            self.assertTrue(self.page.evaluate("document.activeElement.closest('.week-detail') !== null"))
        self.assert_no_js_errors()

    # --- room and reading

    def test_every_editor_fits_a_narrow_phone_and_reads_well(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(description="Answer the prompt on the first section. " * 4)
        Series.objects.filter(pk=self.chain.pk).update(deadline=self.at(6, 12))
        replan()
        editors = {
            "week": [EDIT, "Set fixed time", "Log progress"],
            "series": ["Log progress"],
        }
        for size in (NARROW, {"width": 1280, "height": 900}):
            self.page.set_viewport_size(size)  # type: ignore[arg-type]  # a plain dict of the two
            for view, names in editors.items():
                panel = self.show(view)
                self.assert_fits(panel)
                self.assert_accessible()
                for name in names:
                    with self.subTest(size=size["width"], view=view, editor=name):
                        self.press(panel, name)
                        self.assert_fits(panel)
                        self.assert_accessible()
                        self.press(panel, "Cancel")
        self.page.set_viewport_size(NARROW)  # type: ignore[arg-type]
        panel = self.show("week")
        self.press(panel, EDIT)
        boxes = [panel.locator("fieldset").nth(n).bounding_box() for n in (0, 1)]
        assert boxes[0] is not None and boxes[1] is not None
        self.assertGreaterEqual(boxes[1]["y"], boxes[0]["y"] + boxes[0]["height"])  # one group under the other
        self.assert_no_js_errors()

    def test_its_editors_read_as_the_edit_forms_do(self) -> None:
        """Labels in upright semibold, values in regular, and a date with its time beside it."""
        styles = (
            "all => all.map((each) => [getComputedStyle(each).fontWeight, getComputedStyle(each).fontStyle].join())"
        )
        for size in (NARROW, {"width": 1280, "height": 900}):
            self.page.set_viewport_size(size)  # type: ignore[arg-type]  # a plain dict of the two
            panel = self.show("week")
            for name in (EDIT, "Set fixed time", "Log progress"):
                with self.subTest(size=size["width"], editor=name):
                    self.press(panel, name)
                    editor = panel.locator("form[data-editor]")
                    labels = editor.locator("label, legend .step-line > span").evaluate_all(styles)
                    self.assertEqual(set(labels), {"600,normal"})
                    self.assertEqual(set(editor.locator(".form-control").evaluate_all(styles)), {"400,normal"})
                    for pair in editor.locator(".field-when").all():
                        day, clock = (pair.locator(f"input[type={kind}]").bounding_box() for kind in ("date", "time"))
                        assert day is not None and clock is not None
                        self.assertAlmostEqual(day["y"], clock["y"], delta=1)
                        self.assertLessEqual(clock["x"] + clock["width"] - day["x"], 291)
                    if name == "Log progress" and size != NARROW:
                        amount, resume = (
                            editor.locator(each).bounding_box() for each in ("input[name=reached]", "select")
                        )
                        assert amount is not None and resume is not None
                        self.assertAlmostEqual(amount["y"] + amount["height"], resume["y"] + resume["height"], delta=1)
                    self.press(panel, "Cancel")
        self.assert_no_js_errors()

    def test_it_is_worked_by_touch(self) -> None:
        browser = self.page.context.browser
        assert browser is not None
        context = browser.new_context(has_touch=True, is_mobile=True, viewport={"width": 320, "height": 780})
        self.addCleanup(context.close)
        context.add_cookies(self.page.context.cookies())  # type: ignore[arg-type]  # what one gives, the other takes
        self.page = context.new_page()
        self.page.on("pageerror", lambda error: self.js_errors.append(str(error)))
        panel = self.show("week")
        panel.get_by_role("button", name=EDIT).tap()
        sizes = panel.locator("form :is(textarea, input:not([type=hidden]))").evaluate_all(
            "fields => fields.map((field) => parseFloat(getComputedStyle(field).fontSize))"
        )
        self.assertEqual(sizes, [16] * 5)  # smaller, and an iPhone zooms in on them
        panel.get_by_label("Deadline, date").fill(self.day(5).isoformat())
        panel.get_by_role("button", name="Save changes").tap()
        self.saved("Dates saved for “Kant”.")
        self.assertEqual(self.stored().deadline, self.at(6, 0))
        self.assert_no_js_errors()
