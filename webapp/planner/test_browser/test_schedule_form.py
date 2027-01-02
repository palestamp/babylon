"""When an event is, in its form and in that of a further time: one compact stack (`.claude/rules/planner-pages.md`)."""

from datetime import datetime, time, timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import FloatRect, Locator, Page, expect

from planner.models import EventTime, Series, Step
from planner.services.scheduler import replan
from planner.test_browser.test_planner import zone_at
from webapp.harness import BrowserTestCase, browser_test


def box(found: Locator) -> FloatRect:
    there = found.bounding_box()
    assert there is not None
    return there


def bottom(found: Locator) -> float:
    return box(found)["y"] + box(found)["height"]


@override_settings(TIME_ZONE=zone_at(13))
@browser_test
class TestScheduleForm(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        start = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=3), time(20)))
        self.gym = Series.objects.create(
            title="Gym", kind=Series.Kind.RECURRING, rrule="FREQ=WEEKLY;BYDAY=TU,TH", start=start, duration_minutes=120
        )
        self.saturday = EventTime.objects.create(
            series=self.gym, start=start - timedelta(hours=3), duration_minutes=120, rrule="FREQ=WEEKLY;BYDAY=SA,SU"
        )
        replan()
        self.forms = [
            self.url(reverse("planner:series_edit", args=[self.gym.pk])),
            self.url(reverse("planner:event_time_edit", args=[self.saturday.pk])),
        ]

    def _open(self, page: Page, url: str) -> None:
        page.goto(url)
        expect(page.locator("#repeat")).to_have_value("custom")
        expect(page.locator(".repeat-days")).to_be_visible()

    def _assert_fits(self, page: Page) -> None:
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        width = page.evaluate("innerWidth")
        for day in page.locator(".repeat-days .days label").all():
            self.assertLessEqual(box(day)["x"] + box(day)["width"], width)

    def test_the_stack_is_compact_and_its_fields_line_up(self) -> None:
        for url in self.forms:
            with self.subTest(url):
                self._open(self.page, url)
                find = self.page.locator
                start, clock, length = (find(f"#id_{name}") for name in ("start_0", "start_1", "duration_minutes"))
                self.assertAlmostEqual(box(start)["y"], box(length)["y"], delta=2)
                self.assertAlmostEqual(box(length)["x"] - box(clock)["x"] - box(clock)["width"], 20, delta=1)
                for first, last in ((start, find("#id_until_0")), (clock, find("#id_until_1"))):
                    self.assertAlmostEqual(box(first)["x"], box(last)["x"], delta=0.5)
                    self.assertAlmostEqual(box(first)["width"], box(last)["width"], delta=0.5)
                self.assertAlmostEqual(box(find("#repeat"))["width"], box(start)["width"], delta=5)

                # 20px between groups, 8px between the rows of one
                self.assertAlmostEqual(
                    box(find("label[for=repeat]"))["y"] - bottom(find(".schedule-when")), 20, delta=0.5
                )
                lines = find(".repeat-line:visible")
                self.assertAlmostEqual(box(lines.nth(0))["y"] - bottom(find("#repeat")), 8, delta=0.5)
                self.assertAlmostEqual(box(lines.nth(1))["y"] - bottom(lines.nth(0)), 8, delta=0.5)
                self.assertAlmostEqual(box(find(".repeat-days .days"))["x"], box(find("#repeat-every"))["x"], delta=0.5)
        self.assert_no_js_errors()

    def test_labels_lead_and_what_reads_as_a_sentence_doesnt(self) -> None:
        self._open(self.page, self.forms[0])
        weights = "found => [getComputedStyle(found).fontWeight, getComputedStyle(found).fontStyle]"
        for label in ("label[for=id_title]", "label[for=repeat]", "#other-times > label"):
            self.assertEqual(self.page.locator(label).evaluate(weights), ["600", "normal"], label)
        for said in ("label[for=repeat-every]", ".repeat-days > span"):
            self.assertEqual(self.page.locator(said).evaluate(weights), ["400", "normal"], said)

    def test_what_splitting_brings_is_a_field_of_its_own_under_it(self) -> None:
        chain = Series.objects.create(title="Ethics", kind=Series.Kind.CHAIN)
        step = Step.objects.create(series=chain, position=1, title="Kant", duration_minutes=120)
        replan()
        self.page.goto(self.url(reverse("planner:step_edit", args=[step.pk])))
        choice, minimum = self.page.get_by_label("Allow splitting"), self.page.get_by_label("Minimum block duration")
        expect(minimum).to_be_hidden()
        choice.check()
        expect(minimum).to_be_visible()
        self.assertGreater(box(minimum)["y"], bottom(self.page.locator("#id_splittable_helptext")))
        self.assertAlmostEqual(box(minimum)["x"], box(self.page.locator("#id_duration_minutes"))["x"], delta=0.5)
        words = self.page.locator(".check-line label")
        style = "found => [getComputedStyle(found).fontWeight, getComputedStyle(found).fontStyle]"
        self.assertEqual(words.evaluate(style), ["400", "normal"])
        self.assert_no_js_errors()

    def test_every_checkbox_has_its_words_beside_it(self) -> None:
        synced = Series.objects.create(
            title="Standup",
            kind=Series.Kind.SINGLE,
            start=self.gym.start,
            duration_minutes=15,
            google_event_id="standup",
        )
        chain = Series.objects.create(title="Ethics", kind=Series.Kind.CHAIN)
        for series, names in (
            (self.gym, ("Draining", "Show in year view")),
            (synced, ("Draining", "Show in year view")),
            (chain, ("Draining",)),
        ):
            self.page.goto(self.url(reverse("planner:series_edit", args=[series.pk])))
            for name in names:
                with self.subTest(series.title, name=name):
                    words = self.page.locator(".check-line label", has_text=name)
                    there, mark = box(words), box(words.locator("input"))
                    self.assertLess(there["height"], 24)  # on one line with its box
                    self.assertAlmostEqual(there["y"] + there["height"] / 2, mark["y"] + mark["height"] / 2, delta=1)
                    self.assertAlmostEqual(there["x"], box(self.page.locator(".list-section-title"))["x"], delta=1)
        self.assert_no_js_errors()

    def test_it_fits_a_narrow_screen(self) -> None:
        self.page.set_viewport_size({"width": 320, "height": 740})
        for url in self.forms:
            with self.subTest(url):
                self._open(self.page, url)
                self._assert_fits(self.page)
                self.assertGreater(
                    box(self.page.locator("#id_duration_minutes"))["y"], bottom(self.page.locator("#id_start_0"))
                )

    def test_fields_are_large_enough_for_a_finger(self) -> None:
        browser = self.page.context.browser
        assert browser is not None
        context = browser.new_context(has_touch=True, is_mobile=True, viewport={"width": 320, "height": 740})
        self.addCleanup(context.close)
        context.add_cookies(self.page.context.cookies())  # type: ignore[arg-type]  # what one gives, the other takes
        phone = context.new_page()
        for url in self.forms:
            with self.subTest(url):
                self._open(phone, url)
                self._assert_fits(phone)
                for name in ("#id_start_0", "#id_start_1", "#id_duration_minutes", "#repeat", "#repeat-every"):
                    self.assertGreaterEqual(box(phone.locator(name))["height"], 44, name)
                    self.assertEqual(phone.locator(name).evaluate("found => getComputedStyle(found).fontSize"), "16px")
                days, on = phone.locator(".repeat-days .days"), phone.locator(".repeat-days > span")
                self.assertGreaterEqual(box(days)["y"], bottom(on))
                self.assertAlmostEqual(box(days)["x"], box(on)["x"], delta=0.5)
