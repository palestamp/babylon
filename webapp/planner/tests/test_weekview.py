from datetime import date, datetime, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from planner.models import Series, Step
from planner.services.scheduler import Limits, Occurrence, replan
from planner.services.weekview import DAY_END, DAY_START, Day, build_week, monday_of

from .dialogs import dialogs
from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain, make_work

MONDAY = date(2026, 12, 7)


def occurrence(start: datetime, end: datetime, **fields: Any) -> Occurrence:
    series = Series(title="Event", kind=Series.Kind.SINGLE, pk=1, color="#0666c0")
    return Occurrence(series, start, end, **fields)


def week_of(*occurrences: Occurrence, now: datetime = NOW) -> Any:
    return build_week(occurrences, MONDAY, now, AMS)


class LayoutTests(TestCase):
    def test_a_fixed_event_that_has_ended_is_marked_over(self) -> None:
        day = week_of(
            occurrence(at(12, 7, 7), at(12, 7, 8)), occurrence(at(12, 7, 11), at(12, 7, 12)), now=at(12, 7, 9)
        ).days[0]

        self.assertEqual([block.over for block in day.blocks], [True, False])

    def test_a_block_is_sized_in_proportion_to_its_duration(self) -> None:
        day = week_of(occurrence(at(12, 7, 9), at(12, 7, 10, 30))).days[0]

        (block,) = day.blocks
        self.assertAlmostEqual(block.top, (9 * 60 - DAY_START) / (DAY_END - DAY_START) * 100)
        self.assertAlmostEqual(block.top, 16.667, places=2)
        self.assertAlmostEqual(block.height, 8.333, places=2)
        self.assertEqual((block.left, block.width), (0, 100))
        self.assertEqual(block.label, "Event")

    def test_a_card_leads_with_the_step_and_names_the_chain_once(self) -> None:
        for chain, step, context in (
            ("UoL Ethics", "GMM Preface", "UoL Ethics"),
            ("Ulysses", "Ulysses 13 — Nausicaa", ""),  # the step's name says it already
            ("Ulysses", "ulysses", ""),
            ("Art", "Artists of the Renaissance", "Art"),  # another word
        ):
            with self.subTest(chain=chain, step=step):
                series = Series(title=chain, kind=Series.Kind.CHAIN, pk=1)
                placed = Occurrence(
                    series, at(12, 7, 9), at(12, 7, 10), step=Step(series=series, position=1, title=step)
                )
                (block,) = week_of(placed).days[0].blocks
                self.assertEqual((block.name, block.context), (step, context))

        (event,) = week_of(occurrence(at(12, 7, 9), at(12, 7, 10))).days[0].blocks
        self.assertEqual((event.name, event.context), ("Event", ""))

    def test_an_event_ending_at_midnight_fills_to_the_bottom(self) -> None:
        (block,) = week_of(occurrence(at(12, 7, 22), at(12, 8, 0))).days[0].blocks

        self.assertAlmostEqual(block.top + block.height, 100)
        self.assertFalse(block.runs_on)

    def test_an_event_that_crosses_midnight_continues_in_the_next_column(self) -> None:
        week = week_of(occurrence(at(12, 7, 23, 30), at(12, 8, 8, 40)))

        (evening,) = week.days[0].blocks
        (morning,) = week.days[1].blocks
        self.assertTrue(evening.runs_on)
        self.assertFalse(evening.from_before)
        self.assertAlmostEqual(evening.top + evening.height, 100)
        self.assertTrue(morning.from_before)
        self.assertEqual(morning.top, 0)  # clipped at 06:00
        self.assertAlmostEqual(morning.height, (8 * 60 + 40 - DAY_START) / 1080 * 100)

    def test_what_is_wholly_outside_the_hours_is_dropped(self) -> None:
        week = week_of(occurrence(at(12, 7, 1), at(12, 7, 5)))

        self.assertEqual(week.days[0].blocks, [])

    def test_other_weeks_are_left_out(self) -> None:
        week = week_of(occurrence(at(12, 14, 9), at(12, 14, 10)), occurrence(at(12, 6, 9), at(12, 6, 10)))

        self.assertEqual([len(day.blocks) for day in week.days], [0] * 7)

    def test_overlapping_visible_events_share_the_width(self) -> None:
        week = week_of(
            occurrence(at(12, 7, 9), at(12, 7, 11)),
            occurrence(at(12, 7, 10), at(12, 7, 12)),
            occurrence(at(12, 7, 14), at(12, 7, 15)),
        )

        first, second, later = week.days[0].blocks
        self.assertEqual((first.left, first.width), (0, 50))
        self.assertEqual((second.left, second.width), (50, 50))
        self.assertEqual((later.left, later.width), (0, 100))  # a separate group keeps the whole width

    def test_events_that_only_touch_do_not_share_a_row(self) -> None:
        week = week_of(occurrence(at(12, 7, 9), at(12, 7, 10)), occurrence(at(12, 7, 10), at(12, 7, 11)))

        self.assertEqual([b.width for b in week.days[0].blocks], [100, 100])


class WeekFrameTests(TestCase):
    def test_a_week_has_seven_days_from_monday(self) -> None:
        week = week_of()

        self.assertEqual([d.date for d in week.days], [MONDAY + timedelta(days=n) for n in range(7)])
        self.assertEqual(week.sunday, date(2026, 12, 13))
        self.assertEqual((week.previous, week.next), (date(2026, 11, 30), date(2026, 12, 14)))
        self.assertEqual(week.hours[0], 6)
        self.assertEqual(week.hours[-1], 23)

    def test_the_hour_marks_sit_where_the_blocks_do(self) -> None:
        marks = dict(week_of().hour_marks)

        self.assertEqual(marks[6], 0)
        self.assertAlmostEqual(marks[9], 16.667, places=2)  # the same top as a block starting at 09:00
        block = week_of(occurrence(at(12, 7, 9), at(12, 7, 10))).days[0].blocks[0]
        self.assertAlmostEqual(marks[9], block.top)

    def test_any_day_rounds_to_its_monday(self) -> None:
        self.assertEqual(monday_of(date(2026, 12, 9)), MONDAY)
        self.assertEqual(monday_of(date(2026, 12, 13)), MONDAY)
        self.assertEqual(monday_of(MONDAY), MONDAY)

    def test_today_is_marked_and_the_now_line_sits_at_the_time(self) -> None:
        week = week_of(now=at(12, 9, 12))  # Wednesday noon

        today = [d for d in week.days if d.today]
        self.assertEqual([d.date for d in today], [date(2026, 12, 9)])
        self.assertAlmostEqual(today[0].now_top, (12 * 60 - DAY_START) / 1080 * 100)
        self.assertTrue(all(d.now_top is None for d in week.days if not d.today))

    def test_no_now_line_outside_the_hours(self) -> None:
        week = week_of(now=at(12, 9, 3))

        self.assertIsNone([d for d in week.days if d.today][0].now_top)

    def test_a_week_without_today_has_no_marker(self) -> None:
        week = build_week([], date(2027, 1, 4), NOW, AMS)

        self.assertFalse(any(d.today for d in week.days))

    def test_the_label_names_the_step_and_part(self) -> None:
        chain = make_chain(0)
        step = Step.objects.create(series=chain, position=3, title="Ch8", duration_minutes=60)
        entry = Occurrence(chain, at(12, 7, 18), at(12, 7, 19), step=step, part=1, parts=2)
        whole = Occurrence(chain, at(12, 8, 18), at(12, 8, 19), step=step)

        week = week_of(entry, whole)

        self.assertEqual(week.days[0].blocks[0].label, "Driving theory · Ch8 · Block 1 of 2")
        self.assertEqual(week.days[1].blocks[0].label, "Driving theory · Ch8")


def monday_of_step(chain: Series) -> date:
    """The Monday of the week its first step landed in (whatever the time of day the tests run at)."""
    start = chain.steps.get().start
    assert start is not None
    return monday_of(timezone.localdate(start))


class WeekPageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def get(self, **params: str) -> Any:
        return self.client.get(reverse("planner:week"), params)

    def test_the_week_has_seven_columns_and_navigation(self) -> None:
        response = self.get(start="2026-12-09")  # a Wednesday

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="week-col', count=7)
        self.assertContains(response, "7 Dec – 13 Dec 2026")
        self.assertContains(response, "?start=2026-11-30")
        self.assertContains(response, "?start=2026-12-14")

    def test_a_bad_date_falls_back_to_this_week(self) -> None:
        response = self.get(start="soon")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["week"].monday, monday_of(timezone.localdate()))

    def test_a_block_links_to_its_series_and_shows_what_it_is(self) -> None:
        monday = monday_of(timezone.localdate())
        work = make_work(draining=True, start=datetime.combine(monday, datetime.min.time(), tzinfo=AMS))

        response = self.get(start=monday.isoformat())

        self.assertContains(response, reverse("planner:series_detail", args=[work.pk]))
        self.assertContains(response, '<span class="week-title">Work</span>')  # two colours: no series colour
        self.assertNotContains(response, 'class="planner-tag"')  # no dots on the calendar
        self.assertContains(response, '<span class="week-end">–')  # the end time is part of the block

    def test_the_panel_of_a_step_shows_its_description(self) -> None:
        chain = make_chain(steps=1)
        chain.steps.update(description="Ak 4:387-392, pp. 18-19")
        replan()
        start = chain.steps.get().start
        assert start is not None

        response = self.get(start=timezone.localtime(start).date().isoformat())

        found = [d["step"].get("description") for d in dialogs(response.content.decode()).values() if "step" in d]
        self.assertEqual(found, ["Ak 4:387-392, pp. 18-19"])

    def test_an_event_wholly_under_another_stays_and_can_be_moved_or_skipped(self) -> None:
        monday = monday_of(timezone.localdate()) + timedelta(days=7)  # all of it still to come
        ten = datetime.combine(monday + timedelta(days=1), datetime.min.time().replace(hour=10), tzinfo=AMS)
        Series.objects.create(title="Big", kind=Series.Kind.SINGLE, priority=9, start=ten, duration_minutes=60)
        yoga = Series.objects.create(
            title="Yoga", kind=Series.Kind.RECURRING, priority=1, start=ten, duration_minutes=60, rrule="FREQ=DAILY"
        )

        page = self.get(start=monday.isoformat()).content.decode()
        detail = self.client.get(reverse("planner:series_detail", args=[yoga.pk])).content.decode()

        self.assertIn('aria-label="Overlaps with “Big”, 10:00–11:00.">!</span>', page)
        marked = page[page.index("week-event fixed overlaps") :].split(">", 1)[0]
        self.assertIn('data-kind="occurrence"', marked)  # it can be dragged and opened (#188)
        self.assertIn(reverse("planner:occurrence_skip", args=[yoga.pk]), page)
        noted = detail[detail.index("Overlaps with “Big”, 10:00–11:00.") :]
        self.assertIn("Skip this event", noted.split("planner-item", 1)[0])

    def test_blocks_partly_under_a_higher_priority_are_marked_and_say_where(self) -> None:
        monday = monday_of(timezone.localdate())
        ten = datetime.combine(monday + timedelta(days=1), datetime.min.time().replace(hour=10), tzinfo=AMS)
        Series.objects.create(title="Big", kind=Series.Kind.SINGLE, priority=9, start=ten, duration_minutes=60)
        Series.objects.create(
            title="Small", kind=Series.Kind.SINGLE, priority=1, start=ten + timedelta(minutes=30), duration_minutes=60
        )

        page = self.get(start=monday.isoformat()).content.decode()

        self.assertEqual(page.count("week-event fixed overlaps"), 1)
        self.assertIn('aria-label="Overlaps with “Big”, 10:30–11:00.">!</span>', page)

    def test_late_blocks_get_the_late_style(self) -> None:
        chain = make_chain(1, deadline=timezone.now() - timedelta(days=30), opens=time(9), closes=time(11))
        replan()

        page = self.get(start=monday_of_step(chain).isoformat()).content.decode()

        self.assertIn("week-event late", page)
        self.assertIn("The projected finish is after the project", page)

    def test_finished_parts_are_dimmed(self) -> None:
        chain = make_chain(1, opens=time(9), closes=time(11))
        replan()
        chain.steps.update(done_at=timezone.now())

        page = self.get(start=monday_of_step(chain).isoformat()).content.decode()

        self.assertRegex(page, r'class="week-event[^"]* done')

    def test_the_planner_has_its_own_header_tabs_and_leads_home(self) -> None:
        week = self.get()
        overview = self.client.get(reverse("planner:series_list"))

        for response in (week, overview):
            for name in ("series_list", "week", "year", "settings"):
                self.assertContains(response, reverse(f"planner:{name}"))
            self.assertContains(response, f'<a href="{reverse("home")}" title="home">')  # the title leads home
            self.assertNotContains(
                response, f'href="{reverse("planner:priorities")}"'
            )  # priorities live on the settings page
        self.assertContains(week, 'class="nav-link active" href="/planner/"')
        self.assertContains(overview, 'class="nav-link active" href="/planner/series/"')


class RestStripTests(TestCase):
    LIMITS = Limits(block=timedelta(hours=2), rest_per_hour=15)

    def block(self, hours: float, *, draining: bool = True, start_hour: int = 9, **fields: Any) -> Any:
        series = Series(title="Work", kind=Series.Kind.SINGLE, pk=1, draining=draining)
        start = at(12, 7, start_hour)
        entry = Occurrence(series, start, start + timedelta(hours=hours), **fields)
        return build_week([entry], MONDAY, NOW, AMS, limits=self.LIMITS).days[0].blocks[0]

    def test_a_draining_block_earns_rest_in_proportion_to_its_length(self) -> None:
        self.assertEqual(self.block(1).rest, 15)
        self.assertEqual(self.block(1.5).rest, 25)  # rounded up to the 5-minute grid

    def test_a_long_block_counts_as_at_most_the_block_limit(self) -> None:
        self.assertEqual(self.block(4).rest, 30)

    def test_what_does_not_drain_earns_none(self) -> None:
        self.assertEqual(self.block(1, draining=False).rest, 0)
        self.assertEqual(
            build_week([occurrence(at(12, 7, 9), at(12, 7, 10))], MONDAY, NOW, AMS).days[0].blocks[0].rest, 0
        )

    def test_the_strip_starts_where_the_block_ends_and_stops_at_midnight(self) -> None:
        strip = self.block(1)
        self.assertAlmostEqual(strip.rest_top, (10 * 60 - DAY_START) / (DAY_END - DAY_START) * 100)
        self.assertAlmostEqual(strip.rest_height, 15 / (DAY_END - DAY_START) * 100)
        late = self.block(2, start_hour=22)  # ends at midnight: no room left on this day
        self.assertEqual(late.rest_height, 0)


class RestStripPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_a_draining_block_has_a_strip_and_the_grid_carries_the_numbers(self) -> None:
        make_chain(1, draining=True)
        make_chain(1, title="Light", draining=False)
        replan(NOW)

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertEqual(page.count('class="week-rest"'), 1)
        self.assertIn("15 min of rest before the next draining activity.", page)
        self.assertIn('data-rest-per-hour="15"', page)
        self.assertIn('data-draining="1"', page)


class EnergyTests(SimpleTestCase):
    def test_energy_merges_events_pins_and_completed_work_before_splitting_at_midnight(self) -> None:
        event = Series(title="Workshop", pk=1, kind=Series.Kind.SINGLE, draining=True)
        project = Series(title="Reading", pk=2, kind=Series.Kind.CHAIN, draining=True)
        step = Step(pk=3, series=project)
        week = week_of(
            Occurrence(event, at(12, 7, 22), at(12, 8, 1)),
            Occurrence(event, at(12, 7, 23), at(12, 8, 0, 30)),
            Occurrence(project, at(12, 7, 21, 30), at(12, 7, 22, 30), step, done=True),
            Occurrence(project, at(12, 7, 23, 45), at(12, 8, 1, 15), step, pinned=True),
            Occurrence(project, at(12, 8, 10), at(12, 8, 11), step),
            Occurrence(project, at(12, 8, 11), at(12, 8, 12), step, no_room=True),
        )
        self.assertEqual([(day.drained, day.fixed_drained) for day in week.days[:2]], [(150, 150), (135, 75)])

    def test_what_the_day_says_about_its_energy(self) -> None:
        for drained, budget, text, fill, over in (
            (270, 300, "4 h 30 min / 5 h", 90, ""),
            (0, 0, "0 h / 0 h", None, ""),
            (60, 0, "1 h / 0 h", None, "1 h over"),
            (330, 300, "5 h 30 min / 5 h", 100, "30 min over"),
            (45, None, "45 min · Unlimited", None, ""),
        ):
            with self.subTest(drained=drained, budget=budget):
                day = Day(date(2026, 12, 7), drained=drained, budget=budget)

                self.assertEqual((day.energy, day.energy_fill, day.energy_over), (text, fill, over))


class OneDialogTests(FrozenClockMixin, TestCase):
    def test_the_page_has_one_dialog_however_many_blocks(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("one", password="p"))

        def page(events: int) -> str:
            Series.objects.all().delete()
            for n in range(events):
                Series.objects.create(
                    title=f"Event {n}",
                    kind=Series.Kind.SINGLE,
                    start=at(12, 8, 8) + timedelta(hours=n),
                    duration_minutes=45,
                )
            return self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        few, many = page(1), page(8)

        self.assertEqual(len(dialogs(many)), 8)

        def counted(page: str) -> tuple[int, int]:
            return page.count("<form"), page.count('role="dialog"')

        self.assertEqual(counted(few), counted(many))
        self.assertEqual(counted(many)[1], 2)  # a block's, and the one that adds
