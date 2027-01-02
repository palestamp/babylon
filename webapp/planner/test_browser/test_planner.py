import re
from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.forms import deadline_at
from planner.models import DayBudget, GoogleSync, Label, Revision, Series, Skip, Step, StepPart
from planner.palette import PRESETS
from planner.services import config, editing, work_calendar
from planner.services.scheduler import replan
from planner.tests.helpers import hours_label
from webapp.harness import BrowserTestCase, browser_test


def zone_at(hour: int) -> str:
    """A time zone where it is this hour of the day now."""
    offset = (hour - datetime.now(UTC).hour + 12) % 24 - 12
    return f"Etc/GMT{-offset:+d}"  # (the sign is the other way round in these names)


# For each block: the sides of the triangle in its corner (0: none), whether it lies flush there in the colour of a solid
# 7px bar, and the texts it touches.
TRIANGLES = """blocks => blocks.map(block => {
    const corner = getComputedStyle(block, '::after'), own = getComputedStyle(block);
    const there = corner.clipPath.startsWith('polygon') && corner.pointerEvents === 'none'; // (not the handles)
    const size = there ? parseFloat(corner.width) : 0;
    const flush = own.borderLeftStyle === 'solid' && own.borderLeftWidth === '7px' && (!there ||
        (corner.width === corner.height && corner.top === '0px' && corner.right === '0px' &&
         corner.backgroundColor === own.borderLeftColor && own.borderTopWidth === '0px' && own.borderRightWidth === '0px'));
    const box = block.getBoundingClientRect(), range = document.createRange();
    const touched = [...block.querySelectorAll('.week-title, .week-time, .week-mark, .week-context')].filter(part => {
        range.selectNodeContents(part);
        const seen = part.closest('.week-text').getBoundingClientRect();
        return [...range.getClientRects()].some(line => line.top < Math.min(box.top + size, seen.bottom) &&
            Math.min(line.right, part.getBoundingClientRect().right, seen.right) > box.right - size + 0.5);
    });
    return [size, flush, touched.map(part => part.textContent)];
})"""


# Unpinned work is planned from now on, and the week shows 06:00 to 24:00: at night it would lie out of sight, and there
# would be no evening left to move it to.
@override_settings(TIME_ZONE=zone_at(13))
@browser_test
class TestPlanner(BrowserTestCase):
    def test_form_shows_the_fields_of_the_chosen_kind(self) -> None:
        self.page.goto(self.url(reverse("planner:series_new")))

        expect(self.page.locator("#id_start_0")).to_be_visible()
        expect(self.page.locator(".repeat-every")).to_be_hidden()
        self.page.select_option(".repeat-choice", "custom")
        expect(self.page.locator(".repeat-every")).to_be_visible()
        self.page.goto(self.url(reverse("planner:series_new") + "?kind=chain"))
        expect(self.page.locator("#id_start_0")).to_be_hidden()
        expect(self.page.locator("#id_not_before_0")).to_be_visible()
        self.assert_no_js_errors()

    def test_create_weekly_event_and_reopen_its_repeat_picker(self) -> None:
        self.page.goto(self.url(reverse("planner:series_new")))
        self.page.fill("#id_title", "Swim")
        self.page.fill("#id_start_0", (timezone.localdate() + timedelta(days=1)).isoformat())
        self.page.fill("#id_start_1", "12:00")
        self.page.fill("#id_duration_minutes", "45")
        self.page.select_option(".repeat-choice", "FREQ=WEEKLY")
        self.page.get_by_role("button", name="Create event").click()
        expect(self.page.locator(".series-title h2")).to_have_text("Swim")
        self.assertEqual(Series.objects.get(title="Swim").rrule, "FREQ=WEEKLY")
        self.page.get_by_role("link", name="Edit event").click()
        self.page.locator(".event-times summary").click()
        expect(self.page.locator(".repeat-choice")).to_have_value("FREQ=WEEKLY")
        expect(self.page.locator(".repeat-every")).to_be_hidden()
        self.assert_no_js_errors()

    def test_a_custom_repeat_is_chosen_in_words(self) -> None:
        wednesday = date(2031, 1, 29)
        self.page.goto(self.url(reverse("planner:series_new")))
        self.page.fill("#id_title", "Run")
        self.page.fill("#id_start_0", wednesday.isoformat())
        self.page.fill("#id_start_1", "12:00")
        self.page.fill("#id_duration_minutes", "45")
        self.page.select_option(".repeat-choice", "custom")
        fields, rule = self.page.locator(".repeat-custom"), self.page.locator("#id_rrule")
        expect(rule).to_have_value("FREQ=WEEKLY;BYDAY=WE")  # the day it starts on
        fields.get_by_label("Mon", exact=True).check()
        expect(rule).to_have_value("FREQ=WEEKLY;BYDAY=MO,WE")
        fields.get_by_label("Wed", exact=True).uncheck()
        expect(fields).to_contain_text("The first event is on the first selected day after the start date.")
        fields.get_by_label("Every").fill("2")
        expect(rule).to_have_value("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO")

        fields.get_by_label("Days, weeks, months or years").select_option("MONTHLY")
        expect(rule).to_have_value("FREQ=MONTHLY;INTERVAL=2")
        expect(fields).to_contain_text("Months without a 29th are skipped.")
        fields.get_by_label("On", exact=True).select_option("-1")
        fields.get_by_label("Weekday").select_option("FR")
        boxes = self.boxes(
            *(fields.locator(f"{name} >> visible=true").first for name in ("input[type=number]", "select"))
        )
        self.assertAlmostEqual(boxes[0]["y"] + boxes[0]["height"], boxes[1]["y"] + boxes[1]["height"], delta=1)
        expect(rule).to_have_value("FREQ=MONTHLY;INTERVAL=2;BYDAY=-1FR")
        self.assert_accessible()
        self.page.get_by_role("button", name="Create event").click()
        expect(self.page.get_by_title("Edit time")).to_contain_text("Every two months on the last Friday")

        self.page.get_by_role("link", name="Edit event").click()
        self.page.locator(".event-times summary").click()
        fields = self.page.locator(".event-times .repeat-custom")
        expect(self.page.locator(".repeat-choice")).to_have_value("custom")
        expect(fields.get_by_label("Every")).to_have_value("2")
        expect(fields.get_by_label("On", exact=True)).to_have_value("-1")
        expect(fields.get_by_label("Weekday")).to_have_value("FR")
        expect(self.page.locator(".event-times .repeat-choice option", has_text="Current rule")).to_have_count(0)
        self.assert_no_js_errors()

    def test_a_rule_the_form_cant_say_stays_until_another_is_chosen(self) -> None:
        rule = "FREQ=DAILY;COUNT=3"
        event = Series.objects.create(
            title="Course", kind=Series.Kind.RECURRING, start=timezone.now(), duration_minutes=60, rrule=rule
        )
        self.page.goto(self.url(reverse("planner:series_edit", args=[event.pk])))
        line = self.page.locator("#time-first")
        line.locator("summary").click()
        expect(line.locator(".repeat-choice")).to_have_value("other")
        expect(line.get_by_text(rule)).to_be_visible()
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.locator(".series-title h2")).to_have_text("Course")
        event.refresh_from_db()
        self.assertEqual(event.rrule, rule)

        self.page.get_by_title("Edit time").click()
        line.locator(".repeat-choice").select_option("FREQ=DAILY")
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_title("Edit time")).to_contain_text("Daily")
        self.assert_no_js_errors()

    def test_the_planner_opens_on_the_week_and_the_year_shows_each_chain(self) -> None:
        chain = Series.objects.create(
            title="Driving theory", kind=Series.Kind.CHAIN, label=hours_label(time(18), time(22))
        )
        Step.objects.create(series=chain, position=1, title="Signs", duration_minutes=60)
        replan()

        self.page.goto(self.url("/planner/"))
        expect(self.page.locator(".week")).to_be_visible()
        self.page.click("ul.nav-tabs >> text=year")

        track = self.page.locator(".year-track")
        expect(track).to_have_count(1)
        expect(track.locator(".year-mark")).to_have_count(1)
        track.locator(".track-title").click()
        expect(self.page.locator(".series-title h2")).to_have_text("Driving theory")
        self.assert_no_js_errors()

    def test_build_a_chain_and_work_through_it(self) -> None:
        self.page.goto(self.url(reverse("planner:series_list")))
        self.page.click("text=New project")
        expect(self.page.locator("#id_title")).to_be_visible()
        self.wait_for_scripts()
        self.page.fill("#id_title", "Driving theory")
        self.page.click("button:has-text('Create')")

        expect(self.page.locator(".series-title h2")).to_have_text("Driving theory")
        self.wait_for_scripts()
        for title in ("Signs", "Priority rules"):
            add = self.page.locator("#step-add")
            add.click()
            dialog = self.page.get_by_role("dialog", name="New step")
            expect(dialog.get_by_label("Title")).to_be_focused()
            dialog.get_by_label("Title").fill(title)
            dialog.get_by_role("button", name="Add step").click()
            expect(dialog).to_be_hidden()
            expect(self.page.locator(".step", has_text=title)).to_have_count(1)
            expect(add).to_be_focused()  # to add the next
        expect(self.page.locator(".step")).to_have_count(2)
        self.assertEqual(Step.objects.filter(series__title="Driving theory", start__isnull=False).count(), 2)

        self.page.locator(".step summary").first.click()  # the steps are closed at first
        self.page.locator(".step").first.get_by_role("button", name="Complete step").click()
        expect(self.page.locator(".step.is-done")).to_have_count(1)
        finished = self.page.locator(".steps-finished .step")  # below the steps still to do
        expect(finished.get_by_role("button", name="Reopen step")).to_be_hidden()
        finished.get_by_text("Completed work (1)").click()
        expect(finished.get_by_role("button", name="Reopen step")).to_be_visible()

        self.page.locator("#steps .step summary").click()
        self.page.locator("#steps .step").get_by_role("link", name="Edit step").click()
        self.accept_dialogs()
        self.page.get_by_role("button", name="Delete step").click()
        expect(self.page.locator(".step")).to_have_count(1)
        self.assert_no_js_errors()

    def test_delete_series_returns_to_the_agenda(self) -> None:
        series = Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, start="2099-01-01T10:00Z", duration_minutes=60
        )
        self.page.goto(self.url(reverse("planner:series_detail", args=[series.pk])))
        expect(self.page.get_by_role("button", name="Delete event")).to_have_count(0)  # it is on the edit page
        self.page.get_by_role("link", name="Edit event").click()
        expect(self.page.get_by_role("button", name="Delete event")).to_be_visible()
        self.wait_for_scripts()

        self.accept_dialogs()
        self.page.get_by_role("button", name="Delete event").click()

        self.page.wait_for_url(self.url(reverse("planner:series_list")))
        self.assertFalse(Series.objects.exists())

    def test_a_new_step_is_kept_until_it_is_cancelled_or_saved(self) -> None:
        chain = Series.objects.create(title="Ethics", kind=Series.Kind.CHAIN)
        self.page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))
        dialog, title = self.page.get_by_role("dialog", name="New step"), self.page.locator("#step-new [name=title]")
        self.page.click("#step-add")
        self.assert_accessible()
        title.fill("x" * 41)
        dialog.get_by_role("button", name="Add step").click()
        expect(dialog.get_by_role("alert").last).to_contain_text("Use up to 40 characters.")

        self.page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        self.page.click("#step-add")
        expect(title).to_have_value("x" * 41)
        dialog.get_by_role("button", name="Cancel").click()
        self.page.click("#step-add")
        expect(title).to_have_value("")
        self.assertFalse(chain.steps.exists())

    def test_a_duration_that_cannot_be_planned_is_said_while_it_is_typed(self) -> None:
        config.save({"max_block_minutes": 60})
        chain = Series.objects.create(title="Ethics", kind=Series.Kind.CHAIN)
        self.page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))
        self.page.click("#step-add")
        dialog = self.page.locator("#step-new")
        trouble = dialog.locator(".step-trouble")
        expect(trouble).to_be_hidden()
        for minutes, minimum, said in (
            ("90", None, "longer than the maximum block duration of 60 minutes"),
            ("90", "60", "Set the minimum to 45 or less."),
            ("90", "45", None),
            ("40", "45", "can't exceed the step duration"),
        ):
            with self.subTest(minutes=minutes, minimum=minimum):
                dialog.locator("[name=duration_minutes]").fill(minutes)
                dialog.locator("[name=splittable]").set_checked(minimum is not None)
                if minimum is not None:
                    dialog.locator("[name=min_part_minutes]").fill(minimum)
                if said is None:
                    expect(trouble).to_be_hidden()
                else:
                    expect(trouble).to_contain_text(said)
        dialog.locator("[name=duration_minutes]").fill("50")
        dialog.locator("[name=min_part_minutes]").fill("30")
        expect(dialog).to_contain_text("This step stays one block of 50 minutes")
        expect(trouble).to_be_hidden()
        self.assert_no_js_errors()

    def test_a_split_step_shows_its_parts(self) -> None:
        # an hour free each evening: a two-hour step that may be split needs two evenings
        chain = Series.objects.create(
            title="Mock exams",
            kind=Series.Kind.CHAIN,
            label=hours_label(time(19), time(20)),
            not_before=timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1),
        )  # from tomorrow, so the test doesn't depend on the time of day
        self.page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))

        self.page.click("#step-add")
        expect(self.page.locator("input[name=min_part_minutes]")).to_be_hidden()
        self.page.fill("input[name=title]", "Full run")
        self.page.fill("input[name=duration_minutes]", "120")
        self.page.check("input[name=splittable]")
        expect(self.page.locator("input[name=min_part_minutes]")).to_be_visible()
        self.page.click("#step-new button[type=submit]")

        step, parts = self.page.locator(".step"), self.page.locator(".step-upcoming")
        expect(step).to_have_count(1)
        expect(parts).to_have_count(0)  # the steps are closed at first
        step.locator(".step-row").click()
        expect(parts).to_have_count(2)
        expect(parts.first).to_contain_text("1 of 2")
        step.get_by_role("button", name="Complete block").click()
        expect(parts).to_have_count(1)  # what was open stays open
        step.get_by_text("Completed work (1)").click()
        expect(step.get_by_role("button", name="Reopen block 1")).to_be_visible()
        step.locator(".step-row").click()
        expect(parts.first).to_be_hidden()
        self.assert_no_js_errors()

    def test_at_night_work_waits_until_after_sleep(self) -> None:
        with override_settings(TIME_ZONE=zone_at(1)):
            now = timezone.localtime()
            Series.objects.create(
                title="Sleep",
                kind=Series.Kind.RECURRING,
                start=(now - timedelta(days=1)).replace(hour=23, minute=0, second=0, microsecond=0),
                duration_minutes=8 * 60,
                rrule="FREQ=DAILY",
                priority=5,
            )
            chain = Series.objects.create(title="Course", kind=Series.Kind.CHAIN)
            Step.objects.create(series=chain, position=1, title="Essay", duration_minutes=60)
            replan()
            self.page.goto(self.url(reverse("planner:week")))

            today = self.page.locator(f'.week-col[data-date="{now.date().isoformat()}"]')
            work = today.locator(".week-event", has_text="Essay")
            expect(work).to_contain_text("07:00")
            work.click()
            expect(self.page.locator(".week-modal:visible")).to_contain_text("Essay")
            self.assert_no_js_errors()

    def test_a_part_opens_in_its_week_and_is_moved_there(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        later = timezone.now() + timedelta(days=15)  # not the week the planner opens on
        step = Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=60, not_before=later)
        replan()
        self.page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))

        self.page.locator(".step summary").click()
        self.page.get_by_role("link", name="Open in week").click()
        dialog = self.page.locator(".week-modal:visible")
        expect(dialog).to_contain_text("Ch1")
        self.assertNotIn("#", self.page.url)  # a reload shows the week alone
        dialog.get_by_role("button", name="Set fixed time").click()
        target = timezone.localtime(later).replace(hour=17, minute=30)
        dialog.get_by_label("Date", exact=True).fill(f"{target:%Y-%m-%d}")
        dialog.get_by_label("Start time", exact=True).fill("17:30")
        expect(dialog).to_contain_text("Ends at 18:30.")
        dialog.locator("form button[type=submit]", has_text="Set fixed time").click()  # (the link has the same name)

        expect(self.page.locator(".week-event.pinned")).to_contain_text("17:30")
        expect(self.page.locator(".week-modal:visible")).to_have_count(0)
        self.assertTrue(step.parts.get().pinned)
        self.assert_no_js_errors()

    def test_move_one_occurrence_of_a_recurring_event(self) -> None:
        series = Series.objects.create(
            title="Therapy",
            kind=Series.Kind.RECURRING,
            start=timezone.localtime().replace(hour=17, minute=0, second=0, microsecond=0) + timedelta(days=1),
            duration_minutes=50,
            rrule="FREQ=WEEKLY",
        )
        self.page.goto(self.url(reverse("planner:series_detail", args=[series.pk])))

        self.page.get_by_role("button", name="Move", exact=True).first.click()
        self.page.fill(
            "input[aria-label='Date'] >> nth=0",
            (timezone.localdate() + timedelta(days=4)).isoformat(),
        )
        self.page.get_by_role("button", name="Save changes").first.click()

        expect(self.page.get_by_text("Originally scheduled for").first).to_be_visible()
        self.assert_no_js_errors()

    def _priorities(self) -> list[list[str]]:
        rows = self.page.locator(".planner-level")
        return [rows.nth(n).locator(".planner-chip:not(.ghost) a").all_text_contents() for n in range(rows.count())]

    def test_priorities_are_dragged_and_moved_with_the_keyboard(self) -> None:
        for title in ("Reading", "French", "Piano"):
            Series.objects.create(title=title, kind=Series.Kind.CHAIN, priority=5)
        page = self.page
        page.goto(self.url(reverse("planner:series_list") + "?view=priorities"))
        self.assertEqual(self._priorities(), [["Reading", "French", "Piano"]])
        french, rows = page.locator(".planner-chip", has_text="French"), page.locator(".planner-level")

        french.drag_to(page.locator(".planner-gap").first)
        expect(rows).to_have_count(2)
        self.assertEqual(self._priorities(), [["French"], ["Reading", "Piano"]])

        # held and let go with Escape, or dropped where it is: nothing changes, and its link doesn't open
        box = french.bounding_box()
        assert box is not None
        for key in ("Escape", ""):
            page.mouse.move(box["x"] + 20, box["y"] + 8)
            page.mouse.down()
            page.mouse.move(box["x"] + 60, box["y"] + 9, steps=3)
            expect(page.locator(".planner-chip.ghost")).to_have_count(1)
            if key:
                page.keyboard.press(key)
                expect(page.locator(".planner-chip.ghost")).to_have_count(0)
            page.mouse.up()
        expect(page.locator(".planner-chip.ghost")).to_have_count(0)
        self.assertEqual(self._priorities(), [["French"], ["Reading", "Piano"]])
        self.assertIn("view=priorities", page.url)

        french.drag_to(rows.nth(1))
        expect(rows).to_have_count(1)

        french.get_by_role("link").focus()
        for press, wanted in (
            ("Alt+ArrowDown", [["Reading", "Piano"], ["French"]]),
            ("Alt+ArrowUp", [["Reading", "French", "Piano"]]),
            ("Alt+ArrowUp", [["French"], ["Reading", "Piano"]]),
        ):
            with page.expect_navigation():
                page.keyboard.press(press)
            expect(french.get_by_role("link")).to_be_focused()  # to go on pressing
            self.assertEqual(self._priorities(), wanted)
        page.keyboard.press("Alt+ArrowUp")  # it is at the top
        french.get_by_role("link").click()
        expect(page.locator(".series-title h2")).to_have_text("French")
        self.assert_no_js_errors()

    def test_the_head_of_the_labels_has_its_button_on_the_line_of_the_title(self) -> None:
        self.page.goto(self.url(reverse("planner:series_list") + "?view=availability"))
        gaps = self.page.get_by_role("link", name="New schedule").evaluate(
            """button => {
                const text = document.createRange(), box = button.getBoundingClientRect();
                text.selectNodeContents(button);
                const line = text.getBoundingClientRect();
                return [line.top - box.top, box.bottom - line.bottom];
            }"""
        )
        self.assertAlmostEqual(gaps[0], gaps[1], delta=1)  # in the middle of its frame

    @override_settings(GOOGLE_WORK_CALENDAR_ID="me@work.example.com")
    def test_a_work_calendar_that_can_not_be_read_takes_your_working_hours(self) -> None:
        every_day = hours_label(time(7), time(22))
        tomorrow = timezone.localdate() + timedelta(days=1)
        noon = datetime.combine(tomorrow, time(12), tzinfo=timezone.get_current_timezone())
        work_calendar.series().busy_times.create(start=noon, end=noon + timedelta(hours=1))
        GoogleSync.objects.create(calendar_id="me@work.example.com", busy=True, synced_at=timezone.now())
        config.set_work_hours(every_day)
        week = self.url(reverse("planner:week") + f"?start={tomorrow.isoformat()}")
        column = self.page.locator(f".week-col[data-date='{tomorrow.isoformat()}']")

        self.page.goto(week)
        expect(self.page.locator(".planner-unread")).to_have_count(0)
        expect(column.locator(".week-event.google")).to_have_count(1)
        expect(column.locator(".week-event.assumed")).to_have_count(0)

        header = self.page.locator(".week-head").nth(tomorrow.weekday())
        header.locator(".week-budget summary").click()
        header.get_by_role("button", name="Take day off").click()
        expect(column.locator(".week-event.google")).to_have_count(0)
        self.page.locator("#messages").get_by_role("button", name="Undo").click()
        expect(column.locator(".week-event.google")).to_have_count(1)

        GoogleSync.objects.update(synced_at=timezone.now() - timedelta(hours=2))
        self.page.goto(week)
        expect(column.locator(".week-event.google")).to_have_count(3)
        expect(column.locator(".week-event.assumed")).to_have_count(2)  # before the meeting, and after it
        for event, sides in ((".google:not(.assumed)", [14]), (".assumed", [0, 0])):
            found = column.locator(f".week-event{event}").evaluate_all(TRIANGLES)
            self.assertEqual([size for size, _, _ in found], sides)
        column.locator(".week-event.assumed").first.click()
        dialog = self.page.locator(".week-detail:visible")
        expect(dialog).to_contain_text("Work calendar")
        expect(dialog.get_by_role("button", name="Move", exact=True)).to_have_count(0)
        self.page.keyboard.press("Escape")

        self.page.locator(".planner-unread a").click()
        hours = self.page.get_by_label("Working hours")
        expect(hours).to_have_value(str(every_day.pk))
        hours.select_option("")
        self.page.locator(".planner-hours button").click()
        expect(self.page.get_by_label("Working hours")).to_have_value("")
        expect(self.page.locator("#google .planner-unread")).to_contain_text(
            "Using default working hours, Monday to Friday, 08:00–18:00."
        )
        self.assert_no_js_errors()

    @override_settings(
        GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json",
        GOOGLE_CALENDAR_ID="me@example.com",
        GOOGLE_WORK_CALENDAR_ID="me@work.example.com",
    )
    def test_the_google_table_stays_inside_the_page(self) -> None:
        address = "planner-service-account@a-long-project-123456.iam.gserviceaccount.com"
        with patch("planner.services.google_sync.service_account_email", return_value=address):
            self.page.goto(self.url(reverse("planner:settings")))
        expect(self.page.locator("#google")).to_contain_text(address)

        for details in self.page.locator("#google summary", has_text="Connection details").all():
            details.click()  # the long address is in there
        for viewport in ("desktop", "mobile"):
            self.set_viewport(viewport)
            overflows = self.page.evaluate(
                "[...document.querySelectorAll('#google table, #google .connection code')]"
                ".map(one => one.getBoundingClientRect().right"
                " - document.querySelector('#google').getBoundingClientRect().right)"
            )
            self.assertEqual(len(overflows), 4)
            self.assertLessEqual(max(overflows), 0.5, viewport)

    def test_finish_a_step_from_the_week_panel(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, label=hours_label(time(9), time(11)))
        Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=30)
        Step.objects.create(series=chain, position=2, title="Ch2", duration_minutes=30)
        replan()
        placed = timezone.localdate(chain.steps.get(position=1).start)  # whichever day it landed on
        monday = placed - timedelta(days=placed.weekday())
        week = self.url(reverse("planner:week") + f"?start={monday.isoformat()}")
        self.page.goto(week)

        self.page.locator(".week-event", has_text="Ch1").first.click()
        dialog = self.page.locator(".week-detail:visible")
        dialog.get_by_role("button", name="Complete step").click()

        expect(self.page.locator(".week-detail:visible")).to_have_count(0)
        self.page.goto(self.url(reverse("planner:series_list")))
        expect(self.page.get_by_text("1 of 2")).to_be_visible()
        self.assert_no_js_errors()

    def test_finish_some_pages_of_a_part_from_the_week_panel(self) -> None:
        today = timezone.localdate()
        monday = today + timedelta(days=7 - today.weekday())
        opens = timezone.make_aware(datetime.combine(monday, time(9)))
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, not_before=opens)
        step = Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=60, amount=100, unit="pages")
        replan()
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        self.page.locator(".week-event", has_text="Ch1").click()
        dialog = self.page.locator(".week-detail:visible")
        dialog.get_by_role("button", name="Log progress").click()
        amount, said = dialog.get_by_label("Total pages completed"), dialog.locator("form .step-said")
        expect(amount).to_be_focused()
        for typed, preview in [
            ("50", "50 more pages · 50 remaining"),
            ("100", "100 more pages · Step completed"),
            ("101", ""),
        ]:
            amount.fill(typed)
            expect(said).to_have_text(preview)
        expect(dialog.get_by_text("Enter a total from 1 to 100.")).to_be_visible()
        expect(dialog.get_by_role("button", name="Save progress")).to_be_disabled()
        amount.fill("50")
        dialog.get_by_role("button", name="Save progress").click()

        expect(self.page.locator("#messages")).to_contain_text("50 of 100 pages completed · Work resumes")
        self.assertEqual(step.parts.get(done_at__isnull=False).amount, 50)

        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.locator(".week-event:not(.is-done)", has_text="Ch1").last.click()
        expect(dialog.locator(".step-progress")).to_have_text("50 of 100 pages completed · 30 min remaining")
        dialog.get_by_role("button", name="Log progress").click()
        expect(dialog.get_by_text("Previously completed · 50 pages")).to_be_visible()
        amount.fill("75")
        expect(said).to_have_text("25 more pages · 25 remaining")
        self.assert_no_js_errors()

    def test_finish_half_of_a_part_from_the_week_panel(self) -> None:
        today = timezone.localdate()
        monday = today + timedelta(days=7 - today.weekday())
        opens = timezone.make_aware(datetime.combine(monday, time(9)))
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, not_before=opens)
        step = Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=120)
        replan()
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        self.page.locator(".week-event", has_text="Ch1").click()
        dialog = self.page.locator(".week-detail:visible")
        whole, some = self.boxes(
            *(dialog.get_by_role("button", name=name) for name in ("Complete step", "Log progress"))
        )
        self.assertAlmostEqual(whole["y"], some["y"], delta=0.1)  # on one line
        self.assertAlmostEqual(whole["height"], some["height"], delta=0.1)
        dialog.get_by_role("button", name="Log progress").click()
        expect(dialog.locator("input[name=minutes]")).to_have_value("60")
        expect(dialog.locator("form .step-said")).to_have_text("1 h worked · 1 h remaining")
        self.page.keyboard.press("Escape")  # nothing typed: only the editor closes
        expect(dialog.get_by_role("button", name="Log progress")).to_be_focused()
        dialog.get_by_role("button", name="Log progress").click()
        dialog.get_by_role("button", name="Save progress").click()

        expect(self.page.locator("#messages")).to_contain_text("1 hour completed · Work resumes")
        self.assertEqual(step.parts.filter(done_at__isnull=False).count(), 1)
        self.assertEqual(step.parts.filter(done_at__isnull=True).count(), 1)

        finished = step.parts.get(done_at__isnull=False)  # it was really done the day before
        earlier = timezone.localdate() - timedelta(days=1)
        earlier_monday = earlier - timedelta(days=earlier.weekday())
        shown = timezone.localdate(finished.start) - timedelta(days=timezone.localdate(finished.start).weekday())
        self.page.goto(self.url(reverse("planner:week") + f"?start={shown.isoformat()}"))
        self.page.locator(".week-event.done", has_text="Ch1").click()
        dialog = self.page.locator(".week-detail:visible")
        expect(dialog).to_contain_text("Recorded time")
        dialog.get_by_role("button", name="Correct time").click()
        dialog.locator("input[name=when_0]").fill(earlier.isoformat())
        dialog.get_by_role("button", name="Save time").click()

        expect(self.page.locator(".week-detail:visible")).to_have_count(0)  # saved: the week was swapped in
        expect(self.page.locator(".page-head h2")).to_contain_text(f"{earlier_monday.day} ")
        expect(self.page.locator(".week-event.done", has_text="Ch1")).to_have_count(1)
        finished.refresh_from_db()
        self.assertEqual(timezone.localdate(finished.start), earlier)
        self.assert_no_js_errors()

    def test_a_changed_date_is_saved_before_finishing_and_the_week_follows_it(self) -> None:
        today = timezone.localdate()
        monday = today + timedelta(days=7 - today.weekday())
        opens = timezone.make_aware(datetime.combine(monday, time(9)))
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, not_before=opens)
        step = Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=60)
        replan()
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.evaluate("window.__loaded = true")

        self.page.locator(".week-event", has_text="Ch1").click()
        dialog = self.page.locator(".week-detail:visible")
        expect(dialog.get_by_role("button", name="Complete step")).to_be_enabled()
        target = monday + timedelta(days=8)
        dialog.get_by_role("button", name="Set fixed time").click()
        expect(dialog.get_by_role("button", name="Complete step")).to_have_count(0)  # one thing at a time
        dialog.get_by_label("Date", exact=True).fill(target.isoformat())
        self.page.keyboard.press("Escape")
        dialog.locator(".modal-close").click()
        expect(dialog.get_by_text("Save or cancel this edit first.")).to_be_visible()
        dialog.locator("form button[type=submit]", has_text="Set fixed time").click()

        shown = monday + timedelta(days=7)
        expect(self.page.locator(".week-col").nth(1).locator(".week-event.pinned", has_text="Ch1")).to_have_count(1)
        expect(self.page.locator(".page-head h2")).to_contain_text(f"{shown.day} {shown:%b}")
        expect(self.page).to_have_url(self.url(reverse("planner:week") + f"?start={shown.isoformat()}"))
        self.assertTrue(self.page.evaluate("window.__loaded === true"))
        part = step.parts.get()
        self.assertEqual((timezone.localdate(part.start), part.done_at), (target, None))

        self.page.keyboard.press("Control+z")  # undone, on the week now shown
        expect(self.page.locator(".week-event", has_text="Ch1")).to_have_count(0)
        expect(self.page).to_have_url(self.url(reverse("planner:week") + f"?start={shown.isoformat()}"))
        self.assert_no_js_errors()

    def test_unpin_a_part_from_the_week_panel(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, label=hours_label(time(9), time(11)))
        Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=30)
        replan()
        part = chain.steps.get().parts.get()
        editing.place_part(part, part.start)  # pinned where it is
        placed = timezone.localdate(chain.steps.get().start)  # whichever day it landed on
        monday = placed - timedelta(days=placed.weekday())
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        self.page.locator(".week-event", has_text="Ch1").first.click()
        self.page.locator(".week-detail:visible").get_by_role("button", name="Schedule automatically").click()

        expect(self.page.locator(".week-detail:visible")).to_have_count(0)  # back on the week, panel closed
        self.assertFalse(chain.steps.get().parts.get().pinned)
        self.assert_no_js_errors()

    def test_pick_a_colour_with_the_mouse_and_the_keyboard(self) -> None:
        self.page.goto(self.url(reverse("planner:label_new")))
        self.page.fill("#id_name", "Reading")
        self.page.get_by_title("Klein", exact=True).click()
        self.page.keyboard.press("ArrowRight")  # one group, like any radio buttons
        expect(self.page.get_by_role("radio", name="Vermilion", exact=True)).to_be_checked()
        self.page.click("button:has-text('Create')")

        expect(self.page.get_by_text("Reading")).to_be_visible()
        self.assertEqual(Label.objects.get().color, next(color for color, name in PRESETS if name == "Vermilion"))
        self.assert_no_js_errors()

    def test_the_small_week_of_a_schedule_follows_its_form(self) -> None:
        columns = self.page.locator(".label-map-column")

        def drawn() -> list[list[list[int]]]:
            """What lies on each day, from and to which percent of it."""
            found: list[list[list[int]]] = columns.evaluate_all(
                """columns => columns.map(column => [...column.children].map(block =>
                    [parseFloat(block.style.top), parseFloat(block.style.top) + parseFloat(block.style.height)].map(Math.round)))"""
            )
            return found

        self.page.goto(self.url(reverse("planner:label_new")))
        title = self.page.locator(".label-map-head [aria-pressed=true]")
        expect(title).to_have_text("This week")
        self.assertEqual(drawn(), [[]] * 7)
        self.page.fill("#id_name", "Nights")
        self.page.fill("#id_time_start", "18:00")
        self.page.fill("#id_time_end", "06:00")
        expect(title).to_have_text("Every week")
        self.assertEqual([sorted(day) for day in drawn()], [[[0, 25], [75, 100]]] * 7)
        for day in range(6):
            self.page.locator(f"[name=weekdays][value='{day}']").uncheck()
        self.assertEqual(drawn(), [[[0, 25]], *[[]] * 5, [[75, 100]]])  # Sunday evening, and Monday morning
        self.page.get_by_title("Klein", exact=True).click()
        klein = columns.last.locator("i").evaluate("block => getComputedStyle(block).backgroundColor")
        self.page.get_by_title("Vermilion", exact=True).click()
        self.assertNotEqual(
            columns.last.locator("i").evaluate("block => getComputedStyle(block).backgroundColor"), klein
        )
        self.page.click("button:has-text('Create')")
        nights = Label.objects.get()

        self.page.goto(self.url(reverse("planner:label_new")))
        self.page.locator("#id_all_time").check()
        expect(self.page.locator(".label-map")).to_have_class("label-map all")
        self.assertEqual(drawn(), [[]] * 7)  # nothing is left out
        self.page.locator(f"[name=outside][value='{nights.pk}']").check()
        self.assertEqual(drawn()[6], [[75, 100]])
        self.page.goto(self.url(reverse("planner:label_edit", args=[nights.pk])))
        self.assertEqual(drawn()[6], [[75, 100]])
        self.assert_accessible()
        self.assert_no_js_errors()

    def test_hours_that_do_not_repeat_have_no_end_date(self) -> None:
        work = Label.objects.create(name="Work")
        self.page.goto(self.url(reverse("planner:label_time_new", args=[work.pk])))
        end = self.page.locator("[name=last_day]")
        self.page.fill("[name=time_start]", "08:00")
        self.page.fill("[name=time_end]", "09:00")
        end.fill("2020-01-01")
        self.page.get_by_role("button", name="Clear end date").click()
        expect(end).to_have_value("")
        end.fill("2020-01-01")  # before the start date, but it won't count
        for box in self.page.locator("[name=weekdays]").all():
            box.uncheck()
        expect(end).to_be_hidden()
        self.assert_accessible()
        self.page.get_by_role("button", name="Add hours").click()

        expect(self.page.locator("#times")).to_contain_text("08:00–09:00")
        given = work.times.get()
        self.assertEqual((given.rrule, given.until), ("", None))
        self.assert_no_js_errors()

    def test_a_projects_form_shows_its_schedule_and_its_days_together(self) -> None:
        evenings = Label.objects.create(name="Evenings")
        start = timezone.localtime().replace(hour=18, minute=0, second=0, microsecond=0) - timedelta(days=7)
        evenings.times.create(start=start, duration_minutes=180, rrule="FREQ=DAILY")
        self.page.goto(self.url(reverse("planner:series_new") + "?kind=chain"))
        week, blocks = self.page.locator(".label-map"), self.page.locator(".label-map-column i")
        expect(week).to_have_class("label-map all")  # any time
        expect(blocks).to_have_count(0)

        self.page.select_option("#id_label", label="Evenings")
        expect(week).to_have_class("label-map")
        expect(blocks).to_have_count(7)
        unused = self.page.locator(".label-map-day.unused")
        expect(unused).to_have_count(0)
        self.page.locator("[name=weekdays][value='6']").uncheck()
        expect(unused).to_have_count(1)
        expect(unused.locator("i")).to_have_count(1)  # still there, but pale
        week.get_by_role("button", name="Next week").click()
        names = week.locator(".label-map-head button")
        expect(names).to_have_text(["This week", "Next week"])  # each keeps its place
        expect(names.last).to_have_attribute("aria-pressed", "true")
        expect(unused).to_have_count(1)
        week.get_by_role("button", name="This week").click()
        expect(names.first).to_have_attribute("aria-pressed", "true")
        self.assert_accessible()
        self.assert_no_js_errors()

    def test_work_is_spread_only_until_a_deadline(self) -> None:
        self.page.goto(self.url(reverse("planner:series_new") + "?kind=chain"))
        self.page.fill("#id_title", "Ethics")
        spread = self.page.get_by_label("Spread evenly")
        expect(spread).to_be_hidden()
        self.page.fill("#id_deadline_0", (timezone.localdate() + timedelta(days=9)).isoformat())
        spread.check()
        self.page.get_by_role("button", name="Clear deadline").click()
        expect(spread).to_be_hidden()
        self.page.get_by_role("button", name="Create project").click()  # what is hidden doesn't stand in the way
        expect(self.page.locator(".series-title h2")).to_have_text("Ethics")
        self.assertFalse(Series.objects.get(title="Ethics").spread)
        self.assert_no_js_errors()

    def test_a_missed_deadline_is_flagged(self) -> None:
        chain = Series.objects.create(
            title="Thesis", kind=Series.Kind.CHAIN, deadline=timezone.now() + timedelta(hours=1)
        )
        Step.objects.create(series=chain, position=1, title="Draft", duration_minutes=60)
        Step.objects.create(
            series=chain, position=2, title="Edit", duration_minutes=60, not_before=timezone.now() + timedelta(days=3)
        )
        replan()
        self.page.goto(self.url(reverse("planner:series_list")))

        expect(self.page.locator(".series-table .chip-late")).to_contain_text("late")
        self.page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))
        expect(self.page.locator(".step.is-late .step-title", has_text="Edit")).to_have_count(
            1
        )  # the step behind the deadline
        self.assert_no_js_errors()

    def test_a_chain_can_wait_for_several_chains(self) -> None:
        for title in ("Theory", "Reading", "Exam prep"):
            Series.objects.create(title=title, kind=Series.Kind.CHAIN)
        self.page.goto(self.url(reverse("planner:series_new") + "?kind=chain"))
        self.page.fill("#id_title", "Practice")
        self.page.locator("#depends-on summary").click()
        self.page.locator("#depends-on").get_by_label("Theory").check()
        self.page.locator("#depends-on").get_by_label("Reading").check()
        expect(self.page.locator("#depends-on input:checked")).to_have_count(2)
        self.page.click("button:has-text('Create')")

        expect(self.page.locator(".chips")).to_contain_text("Depends on ")
        expect(self.page.locator(".chips")).to_contain_text("Theory")
        expect(self.page.locator(".chips")).to_contain_text("Reading")
        self.assertEqual(Series.objects.get(title="Practice").depends_on.count(), 2)
        self.assert_no_js_errors()

    def test_a_draining_series_has_pinstripes_and_a_legend(self) -> None:
        self.page.goto(self.url(reverse("planner:series_new")))

        self.page.fill("#id_title", "Lecture")
        self.page.check("#id_draining")
        self.page.fill("#id_start_0", (timezone.localdate() + timedelta(days=1)).isoformat())
        self.page.fill("#id_start_1", "10:00")
        self.page.fill("#id_duration_minutes", "60")
        self.page.click("button:has-text('Create')")

        expect(self.page.locator(".series-title h2 .draining-name")).to_have_text("Lecture")
        expect(self.page.locator(".chips")).to_contain_text("Draining")

        Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        self.set_viewport("mobile")
        for query in ("", "?view=priorities"):
            with self.subTest(query=query):
                self.page.goto(self.url(reverse("planner:series_list") + query))
                legend = self.page.locator(".draining-legend .draining-name")
                expect(legend).to_be_visible()
                expect(legend).to_have_text("Draining")
                lecture = self.page.get_by_role("link", name="Lecture (draining)", exact=True)
                expect(lecture).to_have_class("draining-name")
                stripes = lecture.evaluate("link => getComputedStyle(link).backgroundImage")
                self.assertIn("repeating-linear-gradient", stripes)
                self.assertEqual(stripes, legend.evaluate("label => getComputedStyle(label).backgroundImage"))
                reading = self.page.get_by_role("link", name="Reading", exact=True)
                expect(reading).to_be_visible()
                self.assertEqual(reading.evaluate("link => getComputedStyle(link).backgroundImage"), "none")
                self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        self.assert_no_js_errors()

    def test_the_week_grid_sizes_blocks_in_proportion(self) -> None:
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday())
        day = monday + timedelta(days=2)  # Wednesday
        for title, hour, minutes in (("Short", 9, 90), ("Long", 13, 180)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                start=datetime.combine(day, time(hour), tzinfo=timezone.get_current_timezone()),
                duration_minutes=minutes,
            )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        expect(self.page.locator(".week-col")).to_have_count(7)
        short = self.page.locator(".week-event", has_text="Short").bounding_box()
        long = self.page.locator(".week-event", has_text="Long").bounding_box()
        assert short is not None and long is not None
        self.assertAlmostEqual(long["height"] / short["height"], 2.0, delta=0.05)  # 180 min against 90 min
        self.assertLess(short["y"], long["y"])  # 09:00 is above 13:00

        expect(self.page.locator(".week-detail:visible")).to_have_count(0)
        self.page.locator(".week-event", has_text="Short").click()
        expect(self.page.locator(".week-detail:visible")).to_have_count(1)  # a panel opens instead of leaving the page
        self.page.locator(".week-detail:visible").get_by_title("Open event").click()
        self.assertRegex(self.page.url, r"/planner/series/\d+/")

    def test_the_title_of_a_step_in_the_dialog_opens_the_step(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        Step.objects.create(series=chain, position=1, title="Novel", duration_minutes=60)
        essay = Step.objects.create(series=chain, position=2, title="Essay", duration_minutes=60)
        replan()
        essay.refresh_from_db()
        assert essay.start is not None
        day = timezone.localtime(essay.start).date()
        self.page.goto(self.url(reverse("planner:week") + f"?start={day.isoformat()}"))

        self.page.locator(".week-event", has_text="Essay").click()
        self.page.locator(".week-detail").get_by_role("link", name="Essay", exact=True).click()

        expect(self.page).to_have_url(self.url(reverse("planner:series_detail", args=[chain.pk]) + f"#step-{essay.pk}"))
        expect(self.page.locator(f"#step-{essay.pk} .step-detail")).to_be_visible()

    def test_the_reason_opens_by_click_and_by_tap_and_fits_in_the_dialog(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        title = "Write the outline of the general project"
        step = Step.objects.create(series=chain, position=1, title=title, duration_minutes=60)
        replan()
        step.refresh_from_db()
        assert step.start is not None
        browser = self.page.context.browser
        assert browser is not None
        context = browser.new_context(has_touch=True)
        self.addCleanup(context.close)
        context.add_cookies(self.page.context.cookies())  # type: ignore[arg-type]  # what one gives, the other takes
        touch = context.new_page()
        touch.on("pageerror", lambda error: self.js_errors.append(str(error)))
        week = self.url(f"{reverse('planner:week')}?start={timezone.localdate(step.start)}#part-{step.parts.get().pk}")

        for page, width in ((self.page, 1200), (touch, 375), (touch, 320)):
            page.set_viewport_size({"width": width, "height": 800})
            page.goto("about:blank")  # another size alone would leave the last dialog open
            page.goto(week)
            dialog = page.locator(".week-detail")
            asked = dialog.get_by_text("Why this time?")
            reason = dialog.locator(".modal-why p")
            expect(reason).to_be_hidden()  # closed at first
            if page is touch:
                asked.tap()
            else:
                asked.click()
            expect(reason).to_be_visible()
            expect(reason).to_have_text(re.compile(r"\w+.*\.$"))  # a sentence
            for text in (reason.inner_text(), "“Work” is scheduled until 18:00. " * 12):
                with self.subTest(width=width, length=len(text)):
                    reason.evaluate("(element, text) => { element.textContent = text; }", text)
                    box, around = reason.bounding_box(), dialog.bounding_box()
                    heading = dialog.locator("h3").bounding_box()
                    assert box is not None and around is not None and heading is not None
                    self.assertGreaterEqual(box["x"], around["x"])
                    self.assertLessEqual(box["x"] + box["width"], around["x"] + around["width"])
                    self.assertGreaterEqual(box["y"], heading["y"] + heading["height"])  # under the title, not over it
                    self.assertLessEqual(reason.evaluate("element => element.scrollWidth - element.clientWidth"), 0)
                    self.assertLessEqual(dialog.evaluate("element => element.scrollWidth - element.clientWidth"), 0)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
            asked.click()
            expect(reason).to_be_hidden()
        self.assert_no_js_errors()

    def test_a_week_block_can_be_dragged_to_another_day_and_time(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        dentist = Series.objects.create(
            title="Dentist",
            kind=Series.Kind.SINGLE,
            start=datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz),
            duration_minutes=60,
        )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        self.page.evaluate("window.__loaded = true")  # a reload would lose it
        box = self.page.locator(".week-event", has_text="Dentist").bounding_box()
        friday = self.page.locator(".week-col").nth(4).bounding_box()
        assert box is not None and friday is not None
        grab_x, grab_y = box["x"] + box["width"] / 2, box["y"] + 8
        self.page.mouse.move(grab_x, grab_y)
        self.page.mouse.down()
        self.page.mouse.move(friday["x"] + friday["width"] / 2, grab_y + 2 * friday["height"] / 18, steps=8)
        self.page.mouse.up()

        expect(self.page.locator(".week-col").nth(4).locator(".week-event.pinned", has_text="Dentist")).to_have_count(1)
        moved = Skip.objects.get(series=dentist).moved_to
        self.assertEqual(moved, datetime.combine(monday + timedelta(days=4), time(12), tzinfo=tz))
        self.assertTrue(self.page.evaluate("window.__loaded === true"))  # saved in the background: no reload
        self.assert_no_js_errors()

    def test_a_label_holds_its_chain_and_takes_it_along(self) -> None:
        self.page.goto(self.url(reverse("planner:series_list") + "?view=availability"))
        self.page.click("#labels >> text=New schedule")
        self.page.fill("#id_name", "Reading")
        self.page.fill("#id_time_start", "20:00")
        self.page.fill("#id_time_end", "22:00")
        self.page.click("button:has-text('Create')")
        expect(self.page.locator("#labels")).to_contain_text("Every day, 20:00–22:00")

        self.page.goto(self.url(reverse("planner:series_new")))
        expect(self.page.locator("#id_label")).to_be_hidden()  # only a chain has one
        self.page.goto(self.url(reverse("planner:series_new") + "?kind=chain"))
        self.page.fill("#id_title", "Ulysses")
        self.page.select_option("#id_label", label="Reading")
        self.page.click("button:has-text('Create')")
        chain = Series.objects.get(title="Ulysses")
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        Series.objects.filter(pk=chain.pk).update(not_before=datetime.combine(monday, time(0), tzinfo=tz))
        Step.objects.create(series=chain, position=1, title="Telemachus", duration_minutes=60)
        replan()
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        column = self.page.locator(".week-col").first
        block, strip = column.locator(".week-event", has_text="Telemachus"), column.locator(".week-label")
        expect(block).to_contain_text("20:00")
        expect(self.page.locator(".week-label-tint")).to_have_count(7)
        strip.scroll_into_view_if_needed()
        there, edge, day = block.bounding_box(), strip.bounding_box(), column.bounding_box()
        assert there is not None and edge is not None and day is not None
        self.assertLessEqual(there["x"] + there["width"], edge["x"] + 0.5)  # they lie side by side

        grab_x, grab_y = edge["x"] + edge["width"] / 2, edge["y"] + 10
        self.page.mouse.move(grab_x, grab_y)
        self.page.mouse.down()
        self.page.mouse.move(grab_x, grab_y - 4 * day["height"] / 18, steps=8)
        self.page.mouse.up()
        self.page.get_by_role("button", name="These hours only", exact=True).click()

        expect(block).to_contain_text("16:00")  # the chain follows
        strip.click()
        dialog = self.page.locator(".week-modal:visible")
        expect(dialog).to_contain_text("Reading")
        dialog.get_by_role("button", name="Skip these hours").click()
        expect(column.locator(".week-label")).to_have_count(0)
        expect(self.page.locator(".week-col").nth(1).locator(".week-event", has_text="Telemachus")).to_have_count(1)

        self.page.locator(".week-label").last.click()  # its handle: the tint is empty time, like any other
        expect(dialog).to_contain_text("Reading")

        self.page.goto(self.url(reverse("planner:series_list") + "?view=availability"))
        self.page.click("[aria-label='Edit schedule Reading']")
        self.accept_dialogs()
        self.page.get_by_role("button", name="Delete schedule").click()
        expect(self.page.locator("#labels")).not_to_contain_text("Reading")
        self.assert_no_js_errors()

    def test_hours_that_overlap_are_one_block_and_each_can_be_skipped(self) -> None:
        reading = Label.objects.create(name="Reading")
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        for begins, minutes in ((time(17), 380), (time(21, 30), 150)):
            start = datetime.combine(monday, begins, tzinfo=timezone.get_current_timezone())
            reading.times.create(start=start, duration_minutes=minutes, rrule="FREQ=WEEKLY;BYDAY=MO")
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        strip, dialog = self.page.locator(".week-label"), self.page.locator(".week-modal:visible")
        expect(strip).to_have_count(1)

        strip.click()
        expect(dialog).to_contain_text("17:00–00:00")
        expect(dialog.get_by_role("button", name="Skip these hours")).to_have_count(0)
        dialog.get_by_role("button", name="21:30–00:00").click()
        expect(strip).to_have_class(re.compile("selected"))
        self.page.keyboard.press("Escape")
        expect(strip).to_be_focused()

        strip.click()
        dialog.get_by_role("button", name="21:30–00:00").click()
        dialog.get_by_role("button", name="Skip these hours").click()
        expect(strip).to_have_attribute("title", "Reading · 17:00–23:20")
        expect(strip).to_have_attribute("data-move", "1")  # one time again, so it can be dragged
        self.assert_no_js_errors()

    def _hold_beside_the_days(self) -> tuple[Series, date, float]:
        """Drag the dentist (Wednesday 10:00) past Sunday and hold until the next week shows."""
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        start = datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz)
        dentist = Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=start, duration_minutes=60)
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        box = self.page.locator(".week-event", has_text="Dentist").bounding_box()
        sunday = self.page.locator(".week-col").nth(6).bounding_box()
        assert box is not None and sunday is not None
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(sunday["x"] + sunday["width"] + 6, box["y"] + 8, steps=8)
        expect(self.page.locator(".week-drag-time")).to_have_text("Hold for the next week")
        following = monday + timedelta(days=7)
        expect(self.page.locator(f".week-col[data-date='{following.isoformat()}']")).to_have_count(1)
        return dentist, following, box["y"] + 8

    def test_a_block_held_at_the_edge_is_dragged_into_the_next_week(self) -> None:
        dentist, following, y = self._hold_beside_the_days()
        tuesday = self.page.locator(".week-col").nth(1).bounding_box()
        assert tuesday is not None

        self.page.mouse.move(tuesday["x"] + tuesday["width"] / 2, y + 2 * tuesday["height"] / 18, steps=8)
        self.page.mouse.up()

        expect(self.page.locator(".week-col").nth(1).locator(".week-event.pinned", has_text="Dentist")).to_have_count(1)
        expect(self.page.locator(".week-event", has_text="Dentist")).to_have_count(1)  # nothing left hanging
        tz = timezone.get_current_timezone()
        expected = datetime.combine(following + timedelta(days=1), time(12), tzinfo=tz)
        self.assertEqual(Skip.objects.get(series=dentist).moved_to, expected)
        self.assertIn(following.isoformat(), self.page.url)
        self.assert_no_js_errors()

    def test_escape_brings_a_block_and_its_week_back(self) -> None:
        dentist, following, _ = self._hold_beside_the_days()

        self.page.keyboard.press("Escape")
        self.page.mouse.up()

        expect(self.page.locator(".week-col").nth(2).locator(".week-event", has_text="Dentist")).to_have_count(1)
        expect(self.page.locator(".week-event", has_text="Dentist")).to_have_count(1)
        self.assertIn((following - timedelta(days=7)).isoformat(), self.page.url)
        self.assertFalse(Skip.objects.filter(series=dentist).exists())
        self.assert_no_js_errors()

    def _drag_a_part_to_the_next_day(self, choice: str) -> Step:
        """A step of two parts next week, on Monday and Tuesday; Monday's is dragged to Tuesday, two hours later."""
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        chain = Series.objects.create(
            title="Course",
            kind=Series.Kind.CHAIN,
            label=hours_label(time(10), time(14)),
            not_before=datetime.combine(monday, time(10), tzinfo=tz),
        )
        step = Step.objects.create(
            series=chain, position=1, title="Essay", duration_minutes=360, splittable=True, min_part_minutes=60
        )
        replan()
        self.assertEqual([timezone.localdate(p.start) for p in step.parts.order_by("index")][0], monday)
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        box = self.page.locator(".week-col").nth(0).locator(".week-event", has_text="Essay").first.bounding_box()
        column = self.page.locator(".week-col").nth(1).bounding_box()
        assert box is not None and column is not None
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(column["x"] + column["width"] / 2, box["y"] + 8 + 2 * column["height"] / 18, steps=8)
        self.page.mouse.up()
        self.page.get_by_role("button", name=choice, exact=True).click()
        expect(self.page.locator(".week-scope")).to_have_count(0)
        return step

    def test_a_whole_step_is_dragged_later_and_undone(self) -> None:
        step = self._drag_a_part_to_the_next_day("Start remaining work here")

        columns = self.page.locator(".week-col")
        expect(columns.nth(0).locator(".week-event", has_text="Essay")).to_have_count(0)
        expect(columns.nth(1).locator(".week-event", has_text="Essay")).not_to_have_count(0)
        step.refresh_from_db()
        first = step.parts.order_by("index").first()
        assert step.not_before is not None and first is not None
        self.assertEqual(timezone.localtime(step.not_before).time(), time(12))
        self.assertGreaterEqual(first.start, step.not_before)
        self.assertFalse(step.parts.filter(pinned=True).exists())

        self.page.locator("#messages").get_by_role("button", name="Undo").click()

        expect(columns.nth(0).locator(".week-event", has_text="Essay")).not_to_have_count(0)
        step.refresh_from_db()
        self.assertIsNone(step.not_before)
        self.assert_no_js_errors()

    def test_only_one_part_of_a_step_is_dragged_and_pinned(self) -> None:
        step = self._drag_a_part_to_the_next_day("Fix this block here")

        expect(self.page.locator(".week-col").nth(1).locator(".week-event.pinned", has_text="Essay")).to_have_count(1)
        step.refresh_from_db()
        self.assertIsNone(step.not_before)
        self.assertEqual(timezone.localtime(step.parts.get(pinned=True).start).time(), time(12))
        self.assert_no_js_errors()

    def test_cancelling_the_choice_leaves_the_step_alone(self) -> None:
        step = self._drag_a_part_to_the_next_day("Cancel")

        expect(self.page.locator(".week-col").nth(0).locator(".week-event", has_text="Essay")).not_to_have_count(0)
        step.refresh_from_db()
        self.assertIsNone(step.not_before)
        self.assertFalse(step.parts.filter(pinned=True).exists())
        self.assert_no_js_errors()

    def test_a_step_starts_later_from_the_dialog(self) -> None:
        chain = Series.objects.create(title="Course", kind=Series.Kind.CHAIN)
        step = Step.objects.create(series=chain, position=1, title="Essay", duration_minutes=60)
        replan()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday())
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.locator(".week-event", has_text="Essay").first.click()
        dialog = self.page.get_by_role("dialog")

        dialog.get_by_role("button", name="Edit description and dates").click()
        later = timezone.localdate() + timedelta(days=9)
        dialog.get_by_label("Earliest start, date").fill(later.isoformat())
        dialog.get_by_role("button", name="Save changes").click()

        expect(dialog).to_have_count(0)
        expect(self.page.locator("#messages")).to_contain_text("Dates saved for “Essay”.")
        expect(self.page).to_have_url(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))  # it stays
        step.refresh_from_db()
        assert step.not_before is not None and step.start is not None
        self.assertEqual(timezone.localdate(step.not_before), later)
        self.assertGreaterEqual(step.start, step.not_before)
        self.assert_no_js_errors()

    def _drag_recurring_block(self, name: str) -> Series:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        series = Series.objects.create(
            title="Yoga",
            kind=Series.Kind.RECURRING,
            rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
            start=datetime.combine(monday - timedelta(days=14), time(10), tzinfo=tz),
            duration_minutes=60,
        )
        replan()
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        box = self.page.locator(".week-col").nth(1).locator(".week-event", has_text="Yoga").bounding_box()
        col = self.page.locator(".week-col").nth(1).bounding_box()
        assert box is not None and col is not None
        grab_x, grab_y = box["x"] + box["width"] / 2, box["y"] + 8
        self.page.mouse.move(grab_x, grab_y)
        self.page.mouse.down()
        self.page.mouse.move(grab_x, grab_y + 2 * col["height"] / 18, steps=8)
        self.page.mouse.up()
        self.page.get_by_role("button", name=name).click()
        return series

    def test_dragging_a_recurring_block_asks_which_events_to_change(self) -> None:
        series = self._drag_recurring_block("This and following events")

        expect(self.page.locator(".week-scope")).to_have_count(0)
        expect(self.page.locator(".week-col").nth(1).locator(".week-event", has_text="Yoga")).to_have_text(
            "Yoga 12:00–13:00"
        )
        self.assertEqual(series.retimes.count(), 1)
        self.assert_no_js_errors()

    def test_an_event_gets_a_second_time_that_is_dragged_by_itself(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        gym = Series.objects.create(
            title="Gym",
            kind=Series.Kind.RECURRING,
            rrule="FREQ=WEEKLY;BYDAY=TU,TH",
            start=datetime.combine(monday + timedelta(days=1), time(20), tzinfo=tz),
            duration_minutes=120,
        )
        replan()
        self.page.goto(self.url(reverse("planner:series_edit", args=[gym.pk])))
        self.page.get_by_role("button", name="Add time").click()
        line = self.page.locator("#time-new-1")
        line.locator("[name$=start_0]").fill((monday + timedelta(days=5)).isoformat())
        line.locator("[name$=start_1]").fill("17:00")
        line.locator(".repeat-choice").select_option("custom")
        expect(line.get_by_label("Sat")).to_be_checked()
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_title("Edit time")).to_have_text(["Tue, Thu, 20:00–22:00", "Sat, 17:00–19:00"])
        saturday = gym.times.get()
        self.assertEqual(saturday.rrule, "FREQ=WEEKLY;BYDAY=SA")

        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        column = self.page.locator(".week-col").nth(5)
        block = column.locator(".week-event", has_text="Gym")
        block.scroll_into_view_if_needed()
        box, col = block.bounding_box(), column.bounding_box()
        assert box is not None and col is not None
        grab_x, grab_y = box["x"] + box["width"] / 2, box["y"] + 8
        self.page.mouse.move(grab_x, grab_y)
        self.page.mouse.down()
        self.page.mouse.move(grab_x, grab_y - 2 * col["height"] / 18, steps=8)
        self.page.mouse.up()
        self.page.get_by_role("button", name="All events at this time", exact=True).click(timeout=5000)
        expect(block).to_have_text("Gym 15:00–17:00")
        saturday.refresh_from_db()
        gym.refresh_from_db()
        self.assertEqual((timezone.localtime(saturday.start).hour, gym.skips.count(), gym.retimes.count()), (15, 0, 0))
        assert gym.start is not None
        self.assertEqual(timezone.localtime(gym.start).hour, 20)

        block.click()
        self.page.get_by_role("button", name="Skip this event").click()
        expect(block).to_have_count(0)
        self.assertEqual(saturday.skips.count(), 1)

        self.page.goto(self.url(f"{reverse('planner:series_edit', args=[gym.pk])}#time-{saturday.pk}"))
        self.page.locator(f"#time-{saturday.pk}").get_by_label("Delete this time").check()
        self.page.get_by_role("button", name="Save changes").click()
        expect(self.page.get_by_title("Edit time")).to_have_text(["Tue, Thu, 20:00–22:00"])
        self.assert_no_js_errors()

    def test_cancelling_the_choice_leaves_a_recurring_block_alone(self) -> None:
        series = self._drag_recurring_block("Cancel")

        self.assertEqual(series.retimes.count() + series.skips.count(), 0)
        self.assert_no_js_errors()

    def test_clicking_a_block_does_not_change_its_size(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        Series.objects.create(
            title="Dentist",
            kind=Series.Kind.SINGLE,
            start=datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz),
            duration_minutes=90,
        )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        block = self.page.locator(".week-event", has_text="Dentist")
        block.scroll_into_view_if_needed()
        before = block.bounding_box()
        assert before is not None

        block.click(position={"x": 20, "y": 10})  # in the middle
        self.page.keyboard.press("Escape")  # close the dialog it opened
        block.click(position={"x": 20, "y": before["height"] - 2})  # and on the resize edge, without dragging

        after = block.bounding_box()
        assert after is not None
        self.assertAlmostEqual(after["height"], before["height"], delta=0.5)
        self.assert_no_js_errors()

    def test_the_block_dialog_opens_closes_and_saves_without_a_reload(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        dentist = Series.objects.create(
            title="Dentist",
            kind=Series.Kind.SINGLE,
            start=datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz),
            duration_minutes=60,
        )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.evaluate("window.__loaded = true")

        self.page.locator(".week-event", has_text="Dentist").click()
        dialog = self.page.locator(".week-detail:visible")
        expect(dialog).to_have_count(1)
        expect(dialog.locator("input[name=end]")).to_be_hidden()  # dragging is the usual way
        dialog.get_by_role("button", name="Move", exact=True).click()
        expect(dialog.locator("input[name=end]")).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.page.locator(".week-detail:visible")).to_have_count(0)

        self.page.locator(".week-event", has_text="Dentist").click()
        expect(dialog.locator("input[name=end]")).to_be_hidden()  # built anew: nothing is left open
        dialog.get_by_role("button", name="Move", exact=True).click()
        self.page.locator(".week-detail:visible").locator("input[name=end]").fill("11:30")
        self.page.locator(".week-detail:visible").get_by_role("button", name="Save changes").click()

        expect(self.page.locator(".week-detail:visible")).to_have_count(0)  # saved and closed
        self.assertEqual(Skip.objects.get(series=dentist).duration_minutes, 90)
        self.assertTrue(self.page.evaluate("window.__loaded === true"))  # no reload
        self.assert_no_js_errors()

    def test_one_dialog_serves_every_block_on_a_phone(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        for title, hour in (("Dentist", 10), ("Barber", 14)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                start=datetime.combine(monday, time(hour), tzinfo=tz),
                duration_minutes=60,
            )
        chain = Series.objects.create(
            title="Reading",
            kind=Series.Kind.CHAIN,
            not_before=datetime.combine(monday + timedelta(days=1), time(9), tzinfo=tz),
        )
        Step.objects.create(series=chain, position=1, title="Novel", duration_minutes=60, amount=80, unit="pages")
        replan()
        self.page.set_viewport_size({"width": 375, "height": 800})
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        dialog = self.page.locator(".week-detail")

        for title in ("Dentist", "Barber", "Dentist"):
            block = self.page.locator(".week-event", has_text=title)
            block.click()
            expect(dialog).to_have_count(1)
            expect(dialog.locator("h3")).to_contain_text(title)
            expect(dialog.locator(".modal-close")).to_be_focused()
            self.page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            expect(block).to_be_focused()

        self.page.locator(".week-event", has_text="Novel").click()
        expect(dialog).to_contain_text("0 of 80 pages completed")
        dialog.get_by_role("button", name="Log progress").click()
        dialog.get_by_label("Total pages completed").fill("20")
        expect(dialog.locator("form .step-said")).to_have_text("20 more pages · 60 remaining")
        dialog.get_by_role("button", name="Cancel").click()
        dialog.locator(".modal-close").click()

        wrap = self.page.locator(".week-wrap")
        for end in ("11:30", "11:45"):  # saved twice over: each save is sent once, and the day stays in view
            self.page.locator(".week-event", has_text="Dentist").click()
            dialog.get_by_role("button", name="Move", exact=True).click()
            dialog.get_by_label("End time").fill(end)
            wrap.evaluate("(element) => { element.scrollLeft = 40 }")
            with self.page.expect_response(lambda response: response.url.endswith("/planner/place/")):
                dialog.get_by_role("button", name="Save changes").click()
            expect(dialog).to_have_count(0)
            expect(self.page.locator(".week-event", has_text="Dentist")).to_contain_text("10:00")
            self.assertEqual(wrap.evaluate("(element) => element.scrollLeft"), 40)
        self.assertEqual(Skip.objects.get().duration_minutes, 105)
        self.assertEqual(Revision.objects.count(), 2)
        self.assert_no_js_errors()

    def test_a_drag_can_be_undone_from_the_toast_and_from_the_keyboard(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        start = datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz)
        dentist = Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=start, duration_minutes=60)
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.evaluate("window.__loaded = true")

        for undo in ("toast", "keyboard"):
            box = self.page.locator(".week-event", has_text="Dentist").bounding_box()
            friday = self.page.locator(".week-col").nth(4).bounding_box()
            assert box is not None and friday is not None
            self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
            self.page.mouse.down()
            self.page.mouse.move(friday["x"] + friday["width"] / 2, box["y"] + 8 + friday["height"] / 18, steps=8)
            self.page.mouse.up()
            expect(self.page.locator(".week-col").nth(4).locator(".week-event", has_text="Dentist")).to_have_count(1)
            self.assertTrue(Skip.objects.filter(series=dentist).exists())

            if undo == "toast":
                self.page.locator("#messages").get_by_role("button", name="Undo").click()
            else:
                self.page.keyboard.press("Control+z")
            expect(self.page.locator(".week-col").nth(2).locator(".week-event", has_text="Dentist")).to_have_count(1)
            self.assertFalse(Skip.objects.filter(series=dentist).exists())
            self.assertTrue(self.page.evaluate("window.__loaded === true"))  # no reload either way
        self.assert_no_js_errors()

    def test_steps_can_be_re_arranged_by_keyboard_mouse_and_touch(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        # a finished step before them, shown elsewhere: places still count from it
        Step.objects.create(series=chain, position=1, title="Zero", duration_minutes=30, done_at=timezone.now())
        for position, title in enumerate(("One", "Two", "Three"), start=2):
            Step.objects.create(series=chain, position=position, title=title, duration_minutes=30)
        replan()
        page = self.page
        page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))
        steps = page.locator("#steps .step-title")

        page.locator(".step-handle").nth(2).press("ArrowUp")
        expect(steps).to_have_text(["One", "Three", "Two"])
        expect(page.locator(".step-handle").nth(1)).to_be_focused()  # to go on pressing
        page.keyboard.press("ArrowUp")
        expect(steps).to_have_text(["Three", "One", "Two"])

        grip, first = page.locator(".step-handle").nth(2).bounding_box(), steps.nth(0).bounding_box()
        assert grip is not None and first is not None
        page.mouse.move(grip["x"] + 5, grip["y"] + 5)
        page.mouse.down()
        page.mouse.move(grip["x"] + 5, first["y"] + 20, steps=4)
        page.mouse.move(grip["x"] + 5, first["y"] - 2)
        expect(page.locator(".step").nth(0)).to_have_class("step drop-before")
        page.keyboard.press("Escape")  # not after all
        page.mouse.up()
        expect(page.locator(".drop-before")).to_have_count(0)
        expect(steps).to_have_text(["Three", "One", "Two"])

        touch = page.context.new_cdp_session(page)
        x, y = grip["x"] + 5, grip["y"] + 5
        touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for to in (y - 20, first["y"] + 10, first["y"] - 2):
            touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": to}]})
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        expect(steps).to_have_text(["Two", "Three", "One"])

        grip, last = (
            page.locator(".step-handle").nth(0).bounding_box(),
            page.locator("#steps .step").nth(2).bounding_box(),
        )
        assert grip is not None and last is not None
        page.mouse.move(grip["x"] + 5, grip["y"] + 5)
        page.mouse.down()
        page.mouse.move(grip["x"] + 5, last["y"] + last["height"] - 2, steps=4)
        page.mouse.up()
        expect(steps).to_have_text(["Three", "One", "Two"])
        self.assert_no_js_errors()

    def test_the_chains_page_shows_a_steps_dates_and_saves_without_a_reload(self) -> None:
        day = timezone.localdate() + timedelta(days=9)
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        for position, title in enumerate(("One, with a longer name", "Two"), start=1):
            Step.objects.create(series=chain, position=position, title=title, duration_minutes=30 * position * position)
        editing.set_window(Step.objects.get(title="Two"), None, deadline_at(day, None))
        page = self.page
        page.goto(self.url(reverse("planner:series_detail", args=[chain.pk])))
        page.evaluate("window.sameDocument = true")
        # the columns line up, whatever the lengths
        edges = page.locator("#steps .step-length").evaluate_all(
            "cells => cells.map((cell) => Math.round(cell.getBoundingClientRect().right))"
        )
        self.assertEqual(len(set(edges)), 1, edges)
        first, second = page.locator("#steps .step").nth(0), page.locator("#steps .step").nth(1)
        said = f"{day:%a} {day.day} {day:%b}"
        year = f" {day.year}" if day.year != timezone.localdate().year else ""  # only the line says another year
        expect(second.locator(".step-due")).to_have_text(f"Deadline {said}{year}")
        second.locator("summary").click()
        expect(second.locator(".step-window")).to_contain_text(said)
        expect(second.get_by_role("button", name="Edit description and dates")).to_have_count(0)  # "Edit step" has them
        first.locator("summary").click()
        expect(first.locator(".step-window")).to_contain_text("from “Two”")
        first.get_by_role("button", name="Log progress").click()
        first.get_by_label("Minutes worked").fill("10")
        first.get_by_role("button", name="Save progress").click()

        expect(page.locator("#messages")).to_contain_text("Undo")
        expect(second.locator(".step-window")).to_contain_text(said)  # what was open stays open
        page.locator("#messages").get_by_role("button", name="Undo").click()
        expect(page.locator("#messages")).to_contain_text("Undid")
        self.assertTrue(page.evaluate("window.sameDocument"))
        page.locator(".step-handle").nth(1).press("ArrowUp")  # the swapped list still re-orders
        expect(page.locator("#steps .step-title")).to_have_text(["Two", "One, with a longer name"])
        self.assert_no_js_errors()

    def test_rest_buffers_show_after_draining_blocks_and_follow_a_drag(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        Series.objects.create(
            title="Lecture",
            kind=Series.Kind.SINGLE,
            draining=True,
            start=datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz),
            duration_minutes=120,
        )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        expect(self.page.locator(".week-rest:not(.ghost)")).to_have_count(1)  # always there, faintly
        block = self.page.locator(".week-event", has_text="Lecture")
        box = block.bounding_box()
        assert box is not None

        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 60, steps=6)

        expect(self.page.locator(".week-page.busy")).to_have_count(1)
        ghost = self.page.locator(".week-rest.ghost")
        expect(ghost).to_have_count(1)  # follows the block while it is dragged
        moved = block.bounding_box()
        shown = ghost.bounding_box()
        assert moved is not None and shown is not None
        self.assertAlmostEqual(shown["y"], moved["y"] + moved["height"], delta=1.5)
        self.page.keyboard.press("Escape")
        self.page.mouse.up()
        self.assert_no_js_errors()

    def test_the_rest_of_a_dragged_block_is_not_left_at_its_old_time(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        for title, day in (("Lecture", 1), ("Seminar", 3)):
            Series.objects.create(
                title=title,
                kind=Series.Kind.RECURRING,
                rrule="FREQ=WEEKLY",
                draining=True,
                start=datetime.combine(monday + timedelta(days=day), time(10), tzinfo=tz),
                duration_minutes=120,
            )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        column = self.page.locator(".week-col")
        own, other = (column.nth(day).locator(".week-rest") for day in (1, 3))
        ghost = self.page.locator(".week-rest.ghost")
        block = self.page.locator(".week-event", has_text="Lecture")

        def drag(edge: bool) -> None:
            expect(own).to_be_visible()
            box = block.bounding_box()
            assert box is not None
            x, y = box["x"] + box["width"] / 2, box["y"] + (box["height"] - 2 if edge else box["height"] / 2)
            self.page.mouse.move(x, y)
            self.page.mouse.down()
            self.page.mouse.move(x, y + 60, steps=6)
            expect(ghost).to_be_visible()
            expect(own).to_be_hidden()
            expect(other).to_be_visible()

        for edge in (False, True):  # moved, and resized
            drag(edge)
            self.page.keyboard.press("Escape")
            self.page.mouse.up()
            expect(ghost).to_have_count(0)
            expect(own).to_be_visible()

        drag(edge=False)
        self.page.mouse.up()
        question = self.page.get_by_role("dialog", name="Apply changes to")
        expect(question).to_be_visible()
        expect(own).to_be_hidden()  # not before it is known what becomes of it
        question.get_by_role("button", name="Cancel").click()
        expect(own).to_be_visible()

        drag(edge=False)
        self.page.mouse.up()
        question.get_by_role("button", name="This event").first.click()
        expect(self.page.locator(".week-event.away")).to_have_count(0)  # saved: the week is drawn anew
        expect(own).to_be_visible()
        self.assertTrue(Skip.objects.filter(series__title="Lecture", moved_to__isnull=False).exists())
        self.assert_no_js_errors()

    def test_a_block_can_be_resized_from_its_bottom_edge(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        dentist = Series.objects.create(
            title="Dentist",
            kind=Series.Kind.SINGLE,
            start=datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz),
            duration_minutes=60,
        )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.evaluate("window.__loaded = true")
        block = self.page.locator(".week-event", has_text="Dentist")
        block.scroll_into_view_if_needed()
        box = block.bounding_box()
        column = self.page.locator(".week-col").nth(2).bounding_box()
        assert box is not None and column is not None
        hour = column["height"] / 18

        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 3)
        self.page.mouse.down()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 3 + hour, steps=8)
        self.page.mouse.up()

        expect(self.page.locator(".week-event", has_text="Dentist")).to_have_attribute("data-minutes", "120")  # saved
        self.assertEqual(self.page.locator(".week-event.pinned", has_text="Dentist").count(), 0)  # only a start counts
        skip = Skip.objects.get(series=dentist)
        self.assertEqual(skip.duration_minutes, 120)
        self.assertEqual(skip.moved_to, skip.original_start)  # only its length changed
        after = self.page.locator(".week-event", has_text="Dentist").bounding_box()
        assert after is not None
        self.assertAlmostEqual(after["height"] / box["height"], 2.0, delta=0.1)
        self.assertTrue(self.page.evaluate("window.__loaded === true"))
        self.assert_no_js_errors()

    def test_a_block_can_be_resized_from_its_top_edge(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        ten = datetime.combine(monday + timedelta(days=2), time(10), tzinfo=tz)
        dentist = Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=ten, duration_minutes=60)
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        block = self.page.locator(".week-event", has_text="Dentist")
        block.scroll_into_view_if_needed()
        before, column = block.bounding_box(), self.page.locator(".week-col").nth(2).bounding_box()
        assert before is not None and column is not None
        x, top, hour = before["x"] + before["width"] / 2, before["y"] + 3, column["height"] / 18
        bottom = before["y"] + before["height"]

        for by, drop in ((-hour, False), (3 * hour, False), (-hour, True)):  # the second: past its end
            with self.subTest(by=by, drop=drop):
                self.page.mouse.move(x, top)
                self.page.mouse.down()
                self.page.mouse.move(x, top + by, steps=8)
                dragged = block.bounding_box()
                assert dragged is not None
                self.assertAlmostEqual(dragged["y"] + dragged["height"], bottom, delta=1.5)  # its end stays
                if not drop:
                    self.page.keyboard.press("Escape")
                    self.assertEqual(block.bounding_box(), before)
                    self.page.wait_for_timeout(100)  # a hand lets go later: that is no click, which would open it
                else:
                    expect(self.page.locator(".week-drag-time")).to_have_text("From 09:00 · 2 h")
                self.page.mouse.up()
                expect(self.page.locator(".week-modal")).to_have_count(0)

        expect(block).to_have_attribute("data-minutes", "120")  # saved
        expect(block).to_contain_text("09:00–11:00")
        skip = Skip.objects.get(series=dentist)
        self.assertEqual((skip.moved_to, skip.duration_minutes), (ten - timedelta(hours=1), 120))
        self.assert_no_js_errors()

    def test_the_top_edge_of_a_steps_block_fixes_its_new_start(self) -> None:
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        ten = datetime.combine(monday + timedelta(days=1), time(10), tzinfo=timezone.get_current_timezone())
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        step = Step.objects.create(
            series=chain, position=1, title="Ch1", duration_minutes=240, splittable=True, min_part_minutes=30
        )
        replan()
        first = step.parts.order_by("start").first()
        assert first is not None
        editing.place_part(first, ten, 60)
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        block = self.page.locator(".week-col").nth(1).locator(f".week-event[data-id='{first.pk}']")
        block.scroll_into_view_if_needed()
        box, column = block.bounding_box(), self.page.locator(".week-col").nth(1).bounding_box()
        assert box is not None and column is not None
        x, top = box["x"] + box["width"] / 2, box["y"] + 3

        self.page.mouse.move(x, top)
        self.page.mouse.down()
        self.page.mouse.move(x, top + column["height"] / 36, steps=8)  # half an hour later
        self.page.mouse.up()

        # not "Start remaining work here?", which a move to later asks
        expect(block).to_contain_text("10:30–11:00")
        expect(self.page.locator(".week-scope")).to_have_count(0)
        first.refresh_from_db()
        self.assertEqual(
            (first.start, first.end, first.pinned), (ten + timedelta(minutes=30), ten + timedelta(hours=1), True)
        )
        self.assert_no_js_errors()

    def test_resizing_a_block_that_began_the_day_before_keeps_its_edge_under_the_pointer(self) -> None:
        tz = timezone.get_current_timezone()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        sleep = Series.objects.create(
            title="Sleep",
            kind=Series.Kind.SINGLE,
            start=datetime.combine(monday + timedelta(days=1), time(23, 30), tzinfo=tz),
            duration_minutes=550,  # until 08:40: only 06:00-08:40 of it shows on Wednesday
        )
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        block = self.page.locator(".week-col").nth(2).locator(".week-event", has_text="Sleep")
        block.scroll_into_view_if_needed()
        box = block.bounding_box()
        column = self.page.locator(".week-col").nth(2).bounding_box()
        assert box is not None and column is not None
        hour = column["height"] / 18

        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 3)
        self.page.mouse.down()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 3 + hour, steps=8)
        dragged = block.bounding_box()
        assert dragged is not None
        self.assertAlmostEqual(dragged["y"], box["y"], delta=1.5)
        self.assertAlmostEqual(dragged["height"], box["height"] + hour, delta=hour / 6)
        self.page.mouse.up()

        expect(block).to_have_attribute("data-minutes", "610")  # saved: the whole length, an hour more
        self.assertEqual(Skip.objects.get(series=sleep).duration_minutes, 610)

        # the evening it begins on: the other way round, the part after midnight stays
        evening = self.page.locator(".week-col").nth(1).locator(".week-event", has_text="Sleep")
        evening.scroll_into_view_if_needed()
        shown = evening.bounding_box()
        assert shown is not None
        self.page.mouse.move(shown["x"] + shown["width"] / 2, shown["y"] + 3)
        self.page.mouse.down()
        self.page.mouse.move(shown["x"] + shown["width"] / 2, shown["y"] + 3 - hour, steps=8)
        self.page.mouse.up()
        expect(evening).to_have_attribute("data-minutes", "670")
        expect(evening).to_contain_text("22:30")
        self.assert_no_js_errors()

    def test_a_refused_drop_explains_itself_and_puts_the_block_back(self) -> None:
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        # start next Monday at 09:00 whatever the time now: the week grid only draws 06:00-24:00, and both steps
        # must land inside it, on the same week
        today = timezone.localdate()
        monday_morning = datetime.combine(today + timedelta(days=7 - today.weekday()), time(9))
        first = Step.objects.create(
            series=chain,
            position=1,
            title="Ch1",
            duration_minutes=60,
            not_before=timezone.make_aware(monday_morning),
        )
        second = Step.objects.create(series=chain, position=2, title="Ch2", duration_minutes=60)
        replan()
        StepPart.objects.filter(step=first).update(pinned=True)  # a pin is what a later part can't go before
        first.refresh_from_db()
        second.refresh_from_db()
        assert first.start is not None and second.start is not None
        monday = timezone.localdate(first.start) - timedelta(days=timezone.localdate(first.start).weekday())
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.page.evaluate("window.__loaded = true")

        late = self.page.locator(".week-event", has_text="Ch2")
        late.scroll_into_view_if_needed()  # the mouse only reaches what is on screen
        early = self.page.locator(".week-event", has_text="Ch1").bounding_box()
        box = late.bounding_box()
        assert early is not None and box is not None
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(early["x"] + early["width"] / 2, early["y"] + 4, steps=8)
        self.page.mouse.up()
        asked = self.page.locator(".week-scope")  # it is told of the overlap first
        expect(asked).to_contain_text("This block will overlap “Ch1” by")
        asked.get_by_role("button", name="Fix it here anyway").click()

        expect(self.page.locator("#messages")).to_contain_text("“Ch1” is fixed until")
        expect(self.page.locator("#messages .alert")).to_be_in_viewport()
        self.assertTrue(self.page.evaluate("window.__loaded === true"))
        second.refresh_from_db()
        self.assertEqual(second.start, StepPart.objects.get(step=second).start)
        self.assertFalse(StepPart.objects.get(step=second).pinned)
        self.assert_no_js_errors()

    def test_work_without_room_stands_before_the_pin_and_can_be_dragged_to_a_free_time(self) -> None:
        today = timezone.localdate()
        monday = today + timedelta(days=7 - today.weekday())
        opens = timezone.make_aware(datetime.combine(monday, time(9)))
        chain = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN, not_before=opens)
        first = Step.objects.create(series=chain, position=1, title="Ch1", duration_minutes=60)
        second = Step.objects.create(series=chain, position=2, title="Ch2", duration_minutes=60)
        replan()
        editing.place_part(second.parts.get(), opens)  # nothing can be planned before it
        self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))

        squeezed = self.page.locator(".week-event.no-room")
        expect(squeezed).to_have_count(1)
        expect(squeezed).to_contain_text("Unscheduled")
        expect(squeezed).to_contain_text("Ch1")
        squeezed.scroll_into_view_if_needed()
        box = squeezed.bounding_box()
        pin = self.page.locator(".week-event.pinned").bounding_box()
        assert box is not None and pin is not None
        self.assertAlmostEqual(box["y"] + box["height"], pin["y"], delta=2)  # it ends where the pin begins

        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8 - box["height"], steps=8)  # an hour earlier
        self.page.mouse.up()

        expect(self.page.locator(".week-event.no-room")).to_have_count(0)
        part = first.parts.get()
        self.assertEqual((part.start, part.pinned, part.no_room), (opens - timedelta(hours=2), True, False))
        self.assert_no_js_errors()

    @override_settings(PLANNER_MAX_DAILY_MINUTES=300)
    def test_a_day_gets_a_budget_of_its_own_from_the_week(self) -> None:
        self.page.goto(self.url(reverse("planner:week") + "?start=2030-01-07"))
        monday = self.page.locator(".week-head").first.locator(".week-budget")
        expect(monday.locator("summary")).to_contain_text("0 h / 5 h")

        monday.locator("summary").click()
        monday.locator("input[name=minutes]").fill("120")
        monday.locator("button:has-text('Save changes')").click()

        monday = self.page.locator(".week-head").first.locator(".week-budget")  # the week was swapped in place
        expect(monday).to_have_class("week-budget own")
        expect(monday.locator("summary")).to_contain_text("0 h / 2 h")
        monday.locator("summary").click()
        monday.locator("button:has-text('Restore default')").click()
        expect(self.page.locator(".week-head").first.locator("summary")).to_contain_text("0 h / 5 h")
        self.assert_no_js_errors()

    def test_opening_the_budget_of_a_day_closes_the_other(self) -> None:
        self.page.goto(self.url(reverse("planner:week") + "?start=2030-01-07"))
        monday, tuesday = (self.page.locator(".week-budget").nth(day) for day in (0, 1))

        monday.locator("summary").click()
        expect(monday.locator("form")).to_be_visible()
        tuesday.locator("summary").click()

        expect(tuesday.locator("form")).to_be_visible()
        expect(monday.locator("form")).to_be_hidden()
        self.assert_no_js_errors()

    @override_settings(PLANNER_MAX_DAILY_MINUTES=300)
    def test_a_day_is_given_an_unlimited_budget_and_the_default_again(self) -> None:
        self.page.goto(self.url(reverse("planner:week") + "?start=2030-01-07"))
        monday = self.page.locator(".week-head").first.locator(".week-budget")
        minutes, unlimited = monday.get_by_label("Budget (min)"), monday.get_by_label("Unlimited")
        said = monday.locator(".week-budget-said")

        monday.locator("summary").click()
        expect(minutes).to_have_value("300")
        expect(unlimited).not_to_be_checked()
        expect(monday.get_by_role("button", name="Restore default")).to_have_count(0)
        minutes.fill("0")
        expect(said).to_have_text(
            "The planner won't schedule draining work automatically on this day. Fixed activities will remain."
        )
        unlimited.check()
        expect(minutes).to_be_disabled()
        expect(said).to_be_empty()
        self.assert_accessible()
        monday.get_by_role("button", name="Save changes").click()

        expect(self.page.locator("#messages")).to_contain_text("energy budget changed to Unlimited.")
        expect(monday.locator("summary")).to_contain_text("0 h · Unlimited")
        expect(monday.locator("summary")).to_contain_text("· Custom")
        self.assertIsNone(DayBudget.objects.get().minutes)

        monday.locator("summary").click()  # it opens as it was saved
        expect(unlimited).to_be_checked()
        expect(minutes).to_be_disabled()
        monday.get_by_role("button", name="Restore default").click()
        expect(self.page.locator("#messages")).to_contain_text("energy budget restored to the default.")
        expect(monday.locator("summary")).to_contain_text("0 h / 5 h")
        expect(monday.locator("summary")).not_to_contain_text("Custom")
        self.assertFalse(DayBudget.objects.exists())
        self.assert_no_js_errors()

    def test_the_week_can_be_paged(self) -> None:
        self.page.goto(self.url(reverse("planner:week") + "?start=2026-12-09"))
        expect(self.page.locator(".page-head h2")).to_contain_text("7 Dec")

        self.page.click("#week-next")
        expect(self.page.locator(".page-head h2")).to_contain_text("14 Dec")
        self.page.click("#week-previous")
        self.page.click("#week-previous")
        expect(self.page.locator(".page-head h2")).to_contain_text("30 Nov")
        self.assert_no_js_errors()

    def test_a_card_shows_whole_lines_and_keeps_its_time_when_it_has_room(self) -> None:
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday())
        day = datetime.combine(monday + timedelta(days=2), time(), tzinfo=timezone.get_current_timezone())
        long_name = "Prolegomena excerpt: Kant on his general project (Ak 4:255-280, 27 pp) and the guide's chapter 4"
        for hour, minutes, title in (
            (7, 30, "Short"),
            (8, 30, long_name),
            (9, 45, "Short"),
            (10, 60, long_name),
            (12, 80, long_name),
            (14, 120, long_name),
        ):
            Series.objects.create(
                title=title,
                kind=Series.Kind.SINGLE,
                start=day + timedelta(hours=hour),
                duration_minutes=minutes,
            )
        replan()
        for viewport in ("laptop", "desktop"):
            with self.subTest(viewport=viewport):
                self.set_viewport(viewport)
                self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
                expect(self.page.locator(".week-event")).to_have_count(6)
                cards = self.page.locator(".week-event").evaluate_all(
                    """buttons => buttons.map(button => {
                        const text = button.querySelector('.week-text').getBoundingClientRect();
                        const line = parseFloat(getComputedStyle(button).lineHeight);
                        const shown = selector => {
                            const box = button.querySelector(selector).getBoundingClientRect();
                            return box.top >= text.top - 1 && box.bottom <= text.bottom + 1;
                        };
                        const lines = text.height / line;
                        return [Math.abs(lines - Math.round(lines)) < 0.05 &&
                                    text.bottom <= button.getBoundingClientRect().bottom + 0.5,
                                shown('.week-title'), shown('.week-when')];
                    })"""
                )
                # whole lines, the whole name box, the time: from two lines on (half an hour), one is kept for the time
                self.assertEqual(
                    cards,
                    [[True, True, True]] * 6,
                )

    def test_a_fixed_block_shows_its_name_and_its_star_at_any_size(self) -> None:
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        for weekday, lanes in enumerate((1, 2, 3)):  # how many blocks share the width of the day
            day = datetime.combine(monday + timedelta(days=weekday), time(), tzinfo=timezone.get_current_timezone())
            for _ in range(lanes):
                chain = Series.objects.create(title="UoL Ethics", kind=Series.Kind.CHAIN)
                step = Step.objects.create(
                    series=chain, position=1, title="Ulysses 12 — Cyclops", duration_minutes=165, splittable=True
                )
                for index, (hour, minutes) in enumerate(((8, 15), (10, 30), (12, 45), (14, 75))):
                    start = day + timedelta(hours=hour)
                    end = start + timedelta(minutes=minutes)
                    StepPart.objects.create(step=step, index=index, start=start, end=end, pinned=True)
        replan()
        for viewport in ("laptop", "desktop", "mobile"):
            with self.subTest(viewport=viewport):
                self.set_viewport(viewport)
                self.page.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
                expect(self.page.locator(".week-event.pinned")).to_have_count(24)
                hidden = self.page.locator(".week-event.pinned").evaluate_all(
                    """blocks => blocks.filter(block => {
                        const text = block.querySelector('.week-text').getBoundingClientRect();
                        const star = block.querySelector('.week-mark').getBoundingClientRect();
                        const name = block.querySelector('.week-title').getBoundingClientRect();
                        return name.width < 5 || !star.width || star.right > text.right + 0.5 || star.bottom > text.bottom + 1;
                    }).map(block => `${block.clientWidth} by ${block.clientHeight}, its name ${
                        block.querySelector('.week-title').clientWidth}`)"""
                )
                self.assertEqual(hidden, [])

    def test_synced_events_have_the_same_triangle_clear_of_their_text(self) -> None:
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday() + 7)  # over: paler, in step
        for weeks in (0, 2):  # a week that is over and one to come
            day = datetime.combine(
                monday + timedelta(days=2 + 7 * weeks), time(), tzinfo=timezone.get_current_timezone()
            )
            for title, hour, minutes, synced in (
                ("Work", 9, 480, False),
                ("Stas", 10, 15, True),  # these two share the column with Work
                ("Ceremonie naturalisatie", 14, 90, True),
                ("A check-in with a long name for one line", 18, 15, True),
                ("Long review", 19, 240, True),
            ):
                Series.objects.create(
                    title=title,
                    kind=Series.Kind.SINGLE,
                    priority=20 if synced else 30,
                    start=day + timedelta(hours=hour),
                    duration_minutes=minutes,
                    google_event_id=f"{title}-{weeks}" if synced else None,
                )
        replan()
        for weeks, viewport, pattern in (
            (0, "desktop", "grain"),
            (2, "desktop", "none"),
            (2, "desktop", "grain"),
            (2, "mobile", "grain"),
        ):
            with self.subTest(weeks=weeks, viewport=viewport, pattern=pattern):
                self.set_viewport(viewport)
                start = monday + timedelta(weeks=weeks)
                self.page.goto(self.url(reverse("planner:week") + f"?start={start.isoformat()}"))
                expect(self.page.locator(".week-event.google")).to_have_count(4)
                self.page.evaluate(
                    "name => { document.querySelector('[data-pattern]').dataset.pattern = name; }", pattern
                )
                self.assertEqual(
                    self.page.locator(".week-event").evaluate_all(TRIANGLES), [[0, True, []]] + [[14, True, []]] * 4
                )

        block = self.page.locator(".week-event.google", has_text="Long review")
        expect(block).to_have_accessible_name(re.compile("Long review.*from Google Calendar"))
        block.focus()
        self.page.keyboard.press("Shift+Tab")
        self.page.keyboard.press("Tab")
        expect(block).to_be_focused()
        self.assertNotEqual(block.evaluate("one => getComputedStyle(one).outlineStyle"), "none")
        self.assertEqual(block.evaluate_all(TRIANGLES), [[14, True, []]])
        self.assert_no_js_errors()

    def test_the_series_and_settings_pages_fit_a_phone(self) -> None:
        chain = Series.objects.create(
            title="Introduction to programming", kind=Series.Kind.CHAIN, label=hours_label(time(18), time(22))
        )
        Step.objects.create(series=chain, position=1, title="Variables", duration_minutes=60)
        replan()
        self.set_viewport("mobile")

        for name, args in (("series_list", []), ("settings", []), ("series_detail", [chain.pk])):
            with self.subTest(page=name):
                self.page.goto(self.url(reverse(f"planner:{name}", args=args)))
                overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                self.assertLessEqual(overflow, 0)
        self.page.goto(self.url(reverse("planner:series_list")))
        # stacked: the name has a line of its own, above the rest of its row
        cells = self.page.locator(".series-table tbody tr").first.locator("td")
        name_box, kind_box = cells.nth(0).bounding_box(), cells.nth(1).bounding_box()
        assert name_box is not None and kind_box is not None
        self.assertLessEqual(name_box["y"] + name_box["height"], kind_box["y"] + 0.5)
        self.assert_no_js_errors()

    def test_mobile_calendar_titles_and_navigation_use_separate_rows(self) -> None:
        self.set_viewport("mobile")
        for view in ("week", "year"):
            self.page.goto(self.url(reverse(f"planner:{view}") + "?start=2026-12-28&month=2026-12"))
            heading = self.page.locator(".page-head h2").bounding_box()
            nav = self.page.locator(".period-nav").bounding_box()
            assert heading and nav
            self.assertLess(heading["height"], 36)
            self.assertGreaterEqual(nav["y"], heading["y"] + heading["height"])

    def test_a_line_on_a_phone_has_its_facts_under_the_title(self) -> None:
        project = Series.objects.create(title="Reading", kind=Series.Kind.CHAIN)
        Step.objects.create(
            series=project,
            position=1,
            title="Complete practice exercises",
            duration_minutes=120,
            description="Review the answers and annotate the chapter.",
            deadline=timezone.now() + timedelta(days=2),
        )
        replan()
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("planner:series_detail", args=[project.pk])))
        step = self.page.locator("#steps .step")
        boxes = [step.locator(name).bounding_box() for name in (".step-length", ".step-next", ".step-due")]
        title = step.locator(".step-title").bounding_box()
        assert title is not None
        for box in boxes:
            assert box is not None and boxes[0] is not None
            self.assertGreaterEqual(box["y"], title["y"] + title["height"] - 1)
            self.assertLessEqual(box["y"], boxes[0]["y"] + boxes[0]["height"] + 1)  # two lines at most
            self.assertLessEqual(box["x"] + box["width"], 375)
        step.locator("summary").click()
        description = step.locator(".step-description").bounding_box()
        assert description is not None
        self.assertGreater(description["width"], 200)  # room to wrap

    def test_palette_fits_a_narrow_phone(self) -> None:
        self.page.set_viewport_size({"width": 320, "height": 720})
        self.page.goto(self.url(reverse("planner:series_new")))
        palette = self.page.locator(".swatches")
        expect(palette).to_be_visible()
        self.assertTrue(palette.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), 320)
