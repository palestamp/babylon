from datetime import date, datetime, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series, Step
from planner.services.scheduler import Occurrence, replan
from planner.services.yearview import COLUMNS, Row, Year, add_months, build_year, month_of

from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain, make_work

DECEMBER = date(2026, 12, 1)


def chain(pk: int = 1, title: str = "Ethics", **fields: Any) -> Series:
    return Series(title=title, kind=Series.Kind.CHAIN, pk=pk, color="#336699", **fields)


def part(series: Series, start: datetime, hours: int = 1, position: int = 1, **fields: Any) -> Occurrence:
    step = Step(series=series, position=position, title=f"Step {position}")
    return Occurrence(series, start, start.replace(hour=start.hour + hours), step=step, **fields)


def year_of(*occurrences: Occurrence, now: datetime = NOW, finished: set[int] | None = None) -> Year:
    return build_year(occurrences, DECEMBER, now, AMS, finished or set())


def row(year: Year, day: date) -> Row:
    """The row that holds the week of `day`."""
    return next(r for r in year.rows if any(w.monday <= day < w.monday + timedelta(days=7) for w in r.weeks))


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
    def test_the_weeks_run_on_five_to_a_row_none_twice_and_no_gaps(self) -> None:
        year = year_of()

        mondays = [w.monday for r in year.rows for w in r.weeks]
        self.assertEqual(mondays[0], date(2026, 11, 30))  # the week of Thursday 3 December opens December
        self.assertTrue(all(b - a == timedelta(days=7) for a, b in zip(mondays, mondays[1:], strict=False)))
        self.assertTrue(all(len(r.weeks) == COLUMNS for r in year.rows))  # the last row is filled up as well
        self.assertEqual(len(mondays), 55)  # December to November is 52 weeks; three more fill the last row
        self.assertEqual((year.first, year.last), (date(2026, 12, 1), date(2027, 12, 1)))
        self.assertEqual((year.previous, year.next), (date(2025, 12, 1), date(2027, 12, 1)))
        opening = {w.monday: w.opens for r in year.rows for w in r.weeks if w.opens}
        self.assertEqual(len(opening), 13)  # December to December
        self.assertEqual(opening[date(2026, 11, 30)], date(2026, 12, 1))
        self.assertEqual(opening[date(2027, 2, 1)], date(2027, 2, 1))
        self.assertEqual(opening[date(2027, 3, 29)], date(2027, 4, 1))  # Thursday 1 April
        first = year.rows[0]
        self.assertEqual([w.current for w in first.weeks], [False, True, False, False, False])  # NOW: 7 Dec
        self.assertEqual(first.weeks[0].number, 49)
        self.assertAlmostEqual(first.now_left or 0, (1 + 7 / 24 / 7) * 20)  # Monday 07:00 of the second week
        self.assertEqual([r.now_left is None for r in year.rows].count(False), 1)

    def test_a_chain_is_a_bar_over_its_weeks_carried_on_into_the_next_row(self) -> None:
        ethics = chain()
        first, later = part(ethics, at(12, 15, 18)), part(ethics, at(1, 13, 18, year=2027), position=2, late=True)

        year = year_of(later, first)

        (top,) = year.rows[0].bars
        self.assertEqual((top.start, top.end), (2, 5))  # 14 Dec to the end of the row
        self.assertEqual((top.from_before, top.runs_on), (False, True))
        self.assertEqual([m.occurrence for m in top.marks], [first])
        self.assertAlmostEqual(top.marks[0].left, (1 + 18 / 24) / 21 * 100)  # Tuesday 18:00 of three weeks
        self.assertAlmostEqual(top.marks[0].width, 1 / 24 / 21 * 100)
        self.assertEqual(top.marks[0].label, "1. Step 1")
        (below,) = year.rows[1].bars  # 4 Jan, 11 Jan, ...
        self.assertEqual((below.start, below.end, below.from_before, below.runs_on), (0, 2, True, False))
        self.assertEqual((below.left, below.width), (0, 40))
        self.assertIs(below.entry, top.entry)
        self.assertEqual((top.entry.first, top.entry.times, top.entry.late), (first.start, 2, True))
        self.assertEqual([e.series for e in year.entries], [ethics])

    def test_a_chain_spans_the_window_when_its_parts_lie_on_both_sides(self) -> None:
        ethics = chain()
        inside = part(ethics, at(12, 8, 18))

        year = year_of(part(ethics, at(11, 3, 18)), inside, part(ethics, at(2, 1, 18, year=2028)))

        (bar,) = year.rows[0].bars
        self.assertEqual([m.occurrence for m in bar.marks], [inside])
        self.assertTrue(bar.from_before and bar.runs_on)
        self.assertTrue(all(len(r.bars) == 1 for r in year.rows))

    def test_bars_that_share_weeks_stack_in_lanes(self) -> None:
        long, short, after = chain(1, "Long"), chain(2, "Short"), chain(3, "After")

        bars = (
            year_of(
                part(long, at(12, 1, 18)),
                part(long, at(12, 22, 18)),
                part(short, at(12, 15, 18)),
                part(after, at(1, 13, 18, year=2027)),
                part(after, at(12, 29, 18)),
            )
            .rows[0]
            .bars
        )

        self.assertEqual([(b.entry.series.title, b.lane) for b in bars], [("Long", 0), ("After", 0), ("Short", 1)])

    def test_events_no_room_and_finished_chains(self) -> None:
        event = Occurrence(Series(title="Work", kind=Series.Kind.RECURRING, pk=9), at(12, 8, 9), at(12, 8, 17))
        done = part(chain(), at(12, 1, 18), done=True, late=True)  # finished late: no longer late
        no_room = part(chain(2, "Ulysses"), at(12, 9, 18), no_room=True, late=True)

        year = year_of(event, done, no_room, finished={1})

        (only,) = year.entries
        self.assertEqual(only.series.title, "Ethics")
        self.assertTrue(only.finished)
        self.assertFalse(only.late)
        self.assertEqual(year.rows[0].lanes, 1)  # the finished chain; no room takes none

    def test_an_event_shown_on_the_year_is_a_bar_for_each_run_of_weeks(self) -> None:
        holiday = Series(title="Holiday", kind=Series.Kind.RECURRING, pk=7, show_on_year=True)
        away = Occurrence(holiday, at(12, 26, 10), at(1, 5, 10, year=2027))  # Saturday to Tuesday ten days on
        later = Occurrence(holiday, at(3, 3, 9, year=2027), at(3, 3, 17, year=2027))

        year = year_of(away, later)

        (top,) = year.rows[0].bars
        self.assertEqual((top.start, top.end, top.from_before, top.runs_on), (3, 5, False, True))
        (mark,) = top.marks
        self.assertAlmostEqual(mark.left, (5 + 10 / 24) / 14 * 100)  # from Saturday 10:00 of the 21 Dec week...
        self.assertAlmostEqual(mark.left + mark.width, 100)  # ...to the end of the row
        self.assertEqual(mark.label, "Holiday")
        (below,) = year.rows[1].bars
        self.assertEqual((below.start, below.end, below.from_before, below.runs_on), (0, 1, True, False))
        (march,) = row(year, date(2027, 3, 3)).bars  # a run of its own
        self.assertEqual((march.start, march.end, march.from_before, march.runs_on), (3, 4, False, False))
        self.assertEqual(year.entries[0].times, 2)

    def test_an_events_days_read_as_one_stretch_and_a_chains_parts_stay_apart(self) -> None:
        holiday = Series(title="Paris", kind=Series.Kind.RECURRING, pk=7, show_on_year=True)
        days = [Occurrence(holiday, at(1, day, 8, year=2027), at(1, day, 22, year=2027)) for day in (11, 12, 13)]
        # three days on: a stretch of its own
        back = Occurrence(holiday, at(1, 16, 8, year=2027), at(1, 16, 22, year=2027))
        ethics = chain()
        evenings = [part(ethics, at(1, day, 18, year=2027), position=day) for day in (11, 12)]

        year = year_of(*days, back, *evenings)

        week = row(year, date(2027, 1, 11))
        (paris,) = [bar for bar in week.bars if bar.entry.series.title == "Paris"]
        stretch, alone = paris.marks
        # 11 Jan 08:00 to 13 Jan 22:00
        self.assertEqual((stretch.occurrence.start, stretch.end), (days[0].start, days[-1].end))
        bar_days = (paris.end - paris.start) * 7
        self.assertAlmostEqual(stretch.width, (2 + 14 / 24) / bar_days * 100)  # its days and the nights between them
        self.assertEqual((alone.occurrence.start, alone.end), (back.start, back.end))
        (chain_bar,) = [bar for bar in week.bars if bar.entry.chain]
        self.assertEqual(len(chain_bar.marks), 2)  # a chain's parts are each their own mark


class YearPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def get(self, **params: str) -> Any:
        return self.client.get(reverse("planner:year"), params)

    def test_the_page_shows_each_chain_and_links_to_it(self) -> None:
        make_work()
        driving = make_chain(2, window_start=time(18), window_end=time(22))
        replan()

        response = self.get()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dec 2026 – Dec 2027")
        self.assertContains(response, reverse("planner:series_detail", args=[driving.pk]))
        self.assertContains(response, 'class="year-mark', count=2)
        self.assertContains(response, '<a class="year-bar', count=1)  # the work event has no bar
        self.assertContains(response, 'class="year-now"', count=1)
        self.assertContains(response, "?month=2025-12")  # previous
        self.assertContains(response, "?month=2027-12")  # next
        self.assertContains(response, f"{reverse('planner:week')}?start=2026-11-30")  # December's first week

    def test_month_moves_the_window_and_nonsense_falls_back_to_now(self) -> None:
        self.assertContains(self.get(month="2027-06"), "Jun 2027 – Jun 2028")
        for bad in ("soon", "2027-13", "0001-01", "9999-12"):
            with self.subTest(bad):
                self.assertContains(self.get(month=bad), "Dec 2026 – Dec 2027")

    def test_an_event_is_on_the_year_only_when_you_ask_and_a_chain_always(self) -> None:
        common = {"priority": "1", "color": "#336699", "show_on_year": "on"}
        event = {**common, "kind": "single", "start_0": "2026-12-26", "start_1": "10:00", "duration_minutes": "600"}
        self.client.post(reverse("planner:series_new"), {**event, "title": "Holiday"})
        self.client.post(reverse("planner:series_new"), {**event, "title": "Dentist", "show_on_year": ""})
        chain = {**common, "kind": "chain", "weekdays": ["0"], "window_start": "18:00", "window_end": "22:00"}
        self.client.post(reverse("planner:series_new"), {**chain, "title": "Ethics"})

        shown = dict(Series.objects.values_list("title", "show_on_year"))
        self.assertEqual(shown, {"Holiday": True, "Dentist": False, "Ethics": False})  # a chain is always there
        page = self.get()
        self.assertContains(page, '<a class="year-bar year-event', count=1)  # not the shared sheet's boxed .event
        self.assertContains(page, ">Holiday<")
        self.assertNotContains(page, ">Dentist<")

    def test_an_empty_year_says_so(self) -> None:
        self.assertContains(self.get(), "Nothing in these months")

    def test_the_old_week_address_leads_to_the_week(self) -> None:
        response = self.client.get("/planner/week/?start=2026-12-07")

        self.assertRedirects(response, f"{reverse('planner:week')}?start=2026-12-07")
