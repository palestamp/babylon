from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series, Step
from planner.services.scheduler import Occurrence, replan
from planner.services.windows import days_said
from planner.services.yearview import Month, Year, add_months, build_year, month_of

from .helpers import AMS, NOW, PRESET, FrozenClockMixin, at, make_chain, make_work

DECEMBER = date(2026, 12, 1)


def chain(pk: int = 1, title: str = "Ethics", **fields: Any) -> Series:
    return Series(title=title, kind=Series.Kind.CHAIN, pk=pk, color=PRESET, **fields)


def part(series: Series, start: datetime, hours: int = 1, position: int = 1, **fields: Any) -> Occurrence:
    step = Step(series=series, position=position, title=f"Step {position}")
    return Occurrence(series, start, start.replace(hour=start.hour + hours), step=step, **fields)


def year_of(*occurrences: Occurrence, now: datetime = NOW, finished: set[int] | None = None) -> Year:
    return build_year(occurrences, DECEMBER, now, AMS, finished or set())


def month(year: Year, day: date) -> Month:
    """The month that holds the week of `day`."""
    return next(m for m in year.months if any(w.monday <= day <= w.sunday for w in m.weeks))


class MonthTests(TestCase):
    def test_add_months_crosses_years_both_ways(self) -> None:
        self.assertEqual(add_months(date(2026, 12, 1), 1), date(2027, 1, 1))
        self.assertEqual(add_months(date(2026, 3, 15), -6), date(2025, 9, 1))
        self.assertEqual(add_months(date(2026, 6, 1), 0), date(2026, 6, 1))

    def test_a_week_belongs_to_the_month_of_its_thursday(self) -> None:
        self.assertEqual(month_of(date(2026, 11, 30)), date(2026, 12, 1))  # Thursday 3 December
        self.assertEqual(month_of(date(2026, 12, 28)), date(2026, 12, 1))  # Thursday 31 December
        self.assertEqual(month_of(date(2027, 3, 29)), date(2027, 4, 1))  # Thursday 1 April


class LayoutTests(TestCase):
    def test_the_months_hold_each_week_once_and_end_after_twelve(self) -> None:
        ethics = chain()
        inside = part(ethics, at(12, 8, 18))
        # its parts lie on both sides of the months shown, so its line runs through all of them
        work = [part(ethics, at(11, 3, 18, year=2025)), inside, part(ethics, at(2, 1, 18, year=2028))]
        for first, count in ((DECEMBER, 52), (date(2026, 1, 1), 53)):
            with self.subTest(first=first):
                year = build_year(work, first, NOW, AMS)
                self.assertEqual([m.first for m in year.months], [add_months(first, n) for n in range(12)])
                self.assertTrue(all(month_of(w.monday) == m.first for m in year.months for w in m.weeks))
                mondays = [w.monday for m in year.months for w in m.weeks]
                self.assertEqual(mondays, [mondays[0] + timedelta(days=7 * n) for n in range(count)])
                self.assertTrue(all(len(m.tracks) == 1 for m in year.months))

        year = build_year(work, DECEMBER, NOW, AMS)
        self.assertEqual((year.previous, year.next), (date(2025, 12, 1), date(2027, 12, 1)))
        self.assertEqual(year.last, date(2027, 11, 1))
        december = year.months[0]
        self.assertEqual([w.current for w in december.weeks], [False, True, False, False, False])  # NOW: 7 Dec
        self.assertEqual((december.weeks[0].number, december.weeks[0].sunday), (49, date(2026, 12, 6)))
        self.assertAlmostEqual(december.now_left or 0, (1 + 7 / 24 / 7) * 20)  # Monday 07:00 of the second week
        self.assertTrue(all(m.now_left is None for m in year.months[1:]))
        ((bar,),) = [t.bars for t in december.tracks]
        self.assertEqual((bar.left, bar.width, [m.occurrence for m in bar.marks]), (0, 100, [inside]))
        self.assertEqual(year.months[1].tracks[0].bars[0].width, 80)  # January's four weeks leave the fifth slot blank

    def test_the_months_end_with_the_last_that_shows_something_and_keep_the_gaps(self) -> None:
        holiday = Series(title="Paris", kind=Series.Kind.SINGLE, pk=2, show_on_year=True)
        trip = Occurrence(holiday, at(2, 26, 9, year=2027), at(3, 3, 17, year=2027))
        hidden = Occurrence(Series(pk=3, kind=Series.Kind.SINGLE), at(5, 1, 9, year=2027), at(5, 1, 10, year=2027))

        year = year_of(part(chain(), at(12, 14, 12)), trip, hidden)

        self.assertEqual([len(m.tracks) for m in year.months], [1, 0, 1, 1])
        self.assertEqual((year.last, year.next), (date(2027, 3, 1), date(2027, 12, 1)))
        nothing = year_of(hidden)
        self.assertEqual((nothing.months, nothing.last), ([], date(2027, 11, 1)))  # the end of what was searched

    def test_a_chain_is_a_line_over_its_weeks_carried_on_into_the_next_month(self) -> None:
        ethics = chain()
        first, later = part(ethics, at(12, 15, 18)), part(ethics, at(1, 13, 18, year=2027), position=2, late=True)

        year = year_of(later, first)

        top, below = (m.tracks[0] for m in year.months)
        (bar,) = top.bars
        self.assertEqual((bar.left, bar.width), (40, 60))  # 14 Dec to the end of the month
        self.assertEqual([m.occurrence for m in bar.marks], [first])
        self.assertAlmostEqual(bar.marks[0].left, (1 + 18 / 24) / 21 * 100)  # Tuesday 18:00 of three weeks
        self.assertAlmostEqual(bar.marks[0].width, 1 / 24 / 21 * 100)
        self.assertEqual(bar.marks[0].label, "Step 1")
        self.assertEqual([(b.left, b.width) for b in below.bars], [(0, 40)])  # 4 Jan and 11 Jan
        self.assertIs(below.entry, top.entry)
        self.assertEqual((top.entry.first, top.entry.times, top.entry.late), (first.start, 2, True))
        self.assertEqual([e.series for e in year.entries], [ethics])

    def test_marks_follow_the_local_clock_when_it_changes(self) -> None:
        sunday = part(chain(), at(3, 28, 18, year=2027).astimezone(UTC))  # summer time began that night

        (track,) = month(year_of(sunday), date(2027, 3, 28)).tracks

        self.assertAlmostEqual(track.bars[0].marks[0].left, (6 + 18 / 24) / 7 * 100)

    def test_projects_come_before_events_each_by_its_start(self) -> None:
        holiday = Series(title="Paris", kind=Series.Kind.SINGLE, pk=1, show_on_year=True)
        year = year_of(
            Occurrence(holiday, at(12, 1, 9), at(12, 1, 17)),
            part(chain(2, "Later"), at(12, 15, 18)),
            part(chain(3, "Sooner"), at(12, 8, 18)),
        )

        self.assertEqual([t.entry.series.title for t in year.months[0].tracks], ["Sooner", "Later", "Paris"])

    def test_events_no_room_and_finished_chains(self) -> None:
        event = Occurrence(Series(title="Work", kind=Series.Kind.RECURRING, pk=9), at(12, 8, 9), at(12, 8, 17))
        done = part(chain(), at(12, 1, 18), done=True, late=True)  # finished late: no longer late
        no_room = part(chain(2, "Ulysses"), at(12, 9, 18), no_room=True, late=True)

        year = year_of(event, done, no_room, finished={1})

        (only,) = year.entries
        self.assertEqual(only.series.title, "Ethics")
        self.assertTrue(only.finished)
        self.assertFalse(only.late)

    def test_an_event_shown_on_the_year_has_a_bar_for_each_run_of_weeks_on_one_line(self) -> None:
        holiday = Series(title="Holiday", kind=Series.Kind.RECURRING, pk=7, show_on_year=True)
        away = Occurrence(holiday, at(12, 26, 10), at(1, 5, 10, year=2027))  # Saturday to Tuesday ten days on
        later = Occurrence(holiday, at(1, 20, 9, year=2027), at(1, 20, 17, year=2027))

        year = year_of(away, later)

        december, january = (m.tracks for m in year.months)
        ((top,),) = [t.bars for t in december]
        self.assertEqual((top.left, top.width), (60, 40))
        (mark,) = top.marks
        self.assertAlmostEqual(mark.left, (5 + 10 / 24) / 14 * 100)  # from Saturday 10:00 of the 21 Dec week...
        self.assertAlmostEqual(mark.left + mark.width, 100)  # ...to the end of the month
        self.assertEqual(mark.label, "Holiday")
        (line,) = january
        self.assertEqual([(b.left, b.width) for b in line.bars], [(0, 20), (40, 20)])  # carried on; a new run
        self.assertEqual(line.entry.times, 2)

    def test_an_events_days_read_as_one_stretch_and_a_chains_parts_stay_apart(self) -> None:
        holiday = Series(title="Paris", kind=Series.Kind.RECURRING, pk=7, show_on_year=True)
        days = [Occurrence(holiday, at(1, day, 8, year=2027), at(1, day, 22, year=2027)) for day in (11, 12, 13)]
        # three days on: a stretch of its own
        back = Occurrence(holiday, at(1, 16, 8, year=2027), at(1, 16, 22, year=2027))
        ethics = chain()
        evenings = [part(ethics, at(1, day, 18, year=2027), position=day) for day in (11, 12)]

        year = year_of(*days, back, *evenings)

        project, paris = month(year, date(2027, 1, 11)).tracks
        stretch, alone = paris.bars[0].marks
        # 11 Jan 08:00 to 13 Jan 22:00
        self.assertEqual((stretch.occurrence.start, stretch.end), (days[0].start, days[-1].end))
        self.assertAlmostEqual(stretch.width, (2 + 14 / 24) / 7 * 100)  # its days and the nights between them
        self.assertEqual((alone.occurrence.start, alone.end), (back.start, back.end))
        self.assertEqual(len(project.bars[0].marks), 2)  # a chain's parts are each their own mark


class YearPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def get(self, **params: str) -> Any:
        return self.client.get(reverse("planner:year"), params)

    def test_the_page_shows_each_chain_and_links_to_it(self) -> None:
        make_work()
        driving = make_chain(2, opens=time(18), closes=time(22))
        replan()

        response = self.get()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h2>Dec 2026</h2>")  # one month, named once
        self.assertContains(response, 'class="track-sheet"', count=1)
        self.assertContains(response, reverse("planner:series_detail", args=[driving.pk]))
        self.assertContains(response, 'class="year-mark', count=2)
        for step in driving.steps.all():  # each tick leads to its step
            self.assertContains(response, f"{reverse('planner:series_detail', args=[driving.pk])}#step-{step.pk}")
        self.assertContains(response, '<div class="year-track"', count=1)  # the work event has no line
        self.assertContains(response, 'class="year-now"', count=1)
        self.assertContains(response, "?month=2025-12")  # previous
        self.assertContains(response, "?month=2027-12")  # next
        self.assertContains(response, f"{reverse('planner:week')}?start=2026-11-30")  # December's first week

    def test_month_moves_the_window_and_nonsense_falls_back_to_now(self) -> None:
        self.assertContains(self.get(month="2027-06"), "Jun 2027 – May 2028")
        for bad in ("soon", "2027-13", "0001-01", "9999-12"):
            with self.subTest(bad):
                self.assertContains(self.get(month=bad), "Dec 2026 – Nov 2027")

    def test_it_opens_on_the_month_that_holds_this_week(self) -> None:
        with patch("django.utils.timezone.now", return_value=at(1, 1, 12, year=2027)):  # a Friday: December's week
            self.client.force_login(get_user_model().objects.get())  # (the session of `setUp` is over by then)
            self.assertContains(self.get(), "Dec 2026 – Nov 2027")

    def test_an_event_is_on_the_year_only_when_you_ask_and_a_chain_always(self) -> None:
        common = {"priority": "1", "color": PRESET, "show_on_year": "on"}
        event = {**common, "kind": "single", "start_0": "2026-12-26", "start_1": "10:00", "duration_minutes": "600"}
        self.client.post(reverse("planner:series_new"), {**event, "title": "Holiday"})
        self.client.post(reverse("planner:series_new"), {**event, "title": "Dentist", "show_on_year": ""})
        chain = {**common, "kind": "chain", "weekdays": ["0"]}
        self.client.post(reverse("planner:series_new"), {**chain, "title": "Ethics"})

        shown = dict(Series.objects.values_list("title", "show_on_year"))
        self.assertEqual(shown, {"Holiday": True, "Dentist": False, "Ethics": False})  # a chain is always there
        page = self.get()
        self.assertContains(page, '<div class="year-track year-event', count=1)  # not the shared sheet's boxed .event
        self.assertContains(page, ">Holiday<")
        self.assertNotContains(page, ">Dentist<")

    def test_an_empty_year_says_so(self) -> None:
        page = self.get()

        self.assertContains(page, "No scheduled work or events to display for this period.")
        self.assertContains(page, "<h2>Dec 2026 – Nov 2027</h2>")  # what was searched
        self.assertNotContains(page, "track-sheet")

    def test_the_old_week_address_leads_to_the_week(self) -> None:
        response = self.client.get("/planner/week/?start=2026-12-07")

        self.assertRedirects(response, f"{reverse('planner:week')}?start=2026-12-07")


class DaysTests(TestCase):
    def test_days_are_said_on_one_line(self) -> None:
        for last, said in (
            (at(12, 7, 17), "7 December 2026"),
            (at(12, 9), "7 December – 9 December 2026"),
            (at(1, 3, year=2027), "7 December 2026 – 3 January 2027"),
        ):
            with self.subTest(said):
                self.assertEqual(days_said(at(12, 7, 9), last), said)
