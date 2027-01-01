"""Labels: names for time that say where the chains assigned to them may go."""

import json
from datetime import datetime, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from planner.forms import LabelForm, LabelTimeForm, SeriesForm
from planner.models import Label, LabelTime, Revision, Series, Step, StepPart
from planner.rules import golden
from planner.services import config, editing, history, priorities
from planner.services.overview import deleting, label_rows
from planner.services.scheduler import Limits, load, problem_from, replan, stored_problem
from planner.services.weekview import build_week
from planner.services.yearview import build_year
from planner.solver import solve

from .helpers import AMS, NOW, PRESET, FrozenClockMixin, at, make_chain, make_plan, make_work, moments
from .test_mcp import PlannerToolCase, rows

HOUR = timedelta(hours=1)


def make_label(name: str = "Reading", *outside: Label, **fields: Any) -> Label:
    label = Label.objects.create(name=name, **{"all_time": bool(outside), **fields})
    label.outside.set(outside)
    return label


def give(label: Label, start: datetime, minutes: int, rrule: str = "FREQ=DAILY", **fields: Any) -> LabelTime:
    return LabelTime.objects.create(label=label, start=start, duration_minutes=minutes, rrule=rrule, **fields)


def give_work(label: Label) -> LabelTime:
    """Mon-Fri 09:00-18:00."""
    return give(label, at(12, 7, 9), 540, "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")


def anywhere(steps: int = 1, minutes: int = 60, **fields: Any) -> Series:
    """A chain without hours of its own."""
    return make_chain(steps, minutes, **{"opens": None, "closes": None, **fields})


class LabelCase(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        config.save({"max_block_minutes": 0})  # so a step can fill the time it is given

    def starts(self, chain: Series) -> list[datetime]:
        return list(StepPart.objects.filter(step__series=chain).order_by("start").values_list("start", flat=True))

    def assert_goes(self, chain: Series, when: str) -> None:
        """Where a chain's parts are after a re-plan, which has to keep the golden rules."""
        replan(NOW)
        self.assertEqual(self.starts(chain), moments(when))
        problem = stored_problem(NOW)
        self.assertEqual([str(b) for b in golden.check(problem, solve(problem)).breaches], [])


class PlacingTests(LabelCase):
    def test_a_chain_stays_inside_its_label(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 21), 90)

        self.assert_goes(anywhere(3, label=reading), "7 21:00, 8 21:00, 9 21:00")

    def test_an_hour_covered_by_several_labels_takes_chains_of_each(self) -> None:
        reading, evening = make_label(), make_label("Evening")
        give(reading, at(12, 7, 21), 60)
        give(evening, at(12, 7, 20), 120)
        essay, book = (
            anywhere(2, label=evening, priority=11, title="Essay"),
            anywhere(1, label=reading, title="Book"),
        )
        unlabelled = anywhere(1, title="Letters", priority=1)

        self.assert_goes(essay, "7 20:00, 7 21:00")
        self.assert_goes(book, "8 21:00")  # the essay goes first and has that hour today
        self.assert_goes(unlabelled, "7 7:00")

    def test_all_time_except_a_label_grows_when_that_label_shrinks(self) -> None:
        work = make_label("Work")
        hours = give_work(work)
        essay = anywhere(1, 180, label=make_label("Free", work))
        project = anywhere(1, 180, label=work, title="Project")
        self.assert_goes(project, "7 9:00")
        self.assert_goes(essay, "7 18:00")

        editing.skip_occurrence(hours, at(12, 7, 9))

        self.assert_goes(project, "8 9:00")
        self.assert_goes(essay, "7 7:00")

    def test_times_of_a_label_add_up_and_may_touch_overlap_or_pass_midnight(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 10), 60, "")
        give(reading, at(12, 7, 11), 60, "")
        give(reading, at(12, 7, 11, 30), 60, "")
        book = anywhere(1, 150, label=reading)
        self.assert_goes(book, "7 10:00")

        Step.objects.filter(series=book).delete()
        reading.times.all().delete()
        give(reading, at(12, 7, 23), 180, "")
        Step.objects.create(series=book, position=1, title="Late", duration_minutes=120, splittable=True)
        self.assert_goes(book, "7 23:00, 8 0:00")

    def test_a_chains_own_days_narrow_its_label(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 18), 300)

        self.assert_goes(anywhere(2, label=reading, allowed_weekdays="12"), "8 18:00, 8 19:00")

    def test_an_event_in_the_time_of_a_label_is_planned_around(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 21), 120)
        Series.objects.create(title="Call", kind=Series.Kind.SINGLE, start=at(12, 7, 21), duration_minutes=30)

        self.assert_goes(anywhere(2, label=reading), "7 21:30, 8 21:00")

    def test_a_label_takes_no_time_and_gives_no_rest(self) -> None:
        give_work(make_label("Work"))
        replan(NOW)
        limits = Limits(rest_per_hour=30)
        chain = anywhere(1, title="Study", draining=True, not_before=at(12, 7, 18))
        problem = problem_from(load(), NOW, limits)

        self.assertEqual(solve(problem).placements[chain.steps.get().pk].start, at(12, 7, 18))
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 7, 10), duration_minutes=60
        )
        overlaps = editing.place_occurrence(dentist, at(12, 7, 10), at(12, 7, 11))
        self.assertEqual(overlaps, [])
        self.assertFalse(any(o.overlaps for o in make_plan(NOW).occurrences))

    def test_a_label_without_time_has_no_room(self) -> None:
        for name in ("Never given", "Ended"):
            with self.subTest(name):
                label = make_label(name)
                if name == "Ended":
                    give(label, at(12, 1, 9), 60, until=at(12, 3, 9))
                chain = anywhere(1, label=label)
                replan(NOW)
                placement = make_plan(NOW).placements[chain.steps.get().pk]
                self.assertTrue(placement.unplaceable)
                self.assertEqual(
                    placement.reason, "No available time matches this project's schedule and restrictions."
                )

    def test_moving_a_labels_time_moves_its_chain(self) -> None:
        reading = make_label()
        evenings = give(reading, at(12, 7, 21), 60)
        book = anywhere(2, label=reading)
        make_work()

        self.assertEqual(editing.place_occurrence(evenings, at(12, 7, 21), at(12, 7, 9)), [])  # overlaps nothing

        self.assert_goes(book, "8 21:00, 9 21:00")  # (work is an event and has that time)
        editing.place_occurrence(evenings, at(12, 8, 21), at(12, 8, 19), scope="following")
        self.assert_goes(book, "8 19:00, 9 19:00")

    def test_what_you_pinned_outside_its_label_stays(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 21), 60)
        book = anywhere(2, label=reading)
        replan(NOW)

        editing.place_part(StepPart.objects.get(step__position=1), at(12, 7, 12))
        self.assertEqual(self.starts(book), moments("7 12:00, 7 21:00"))
        editing.set_part_partly_done(StepPart.objects.get(step__position=1), 20, "tomorrow")
        self.assertTrue(all(start.astimezone(AMS).hour == 21 for start in self.starts(book)[1:]))

    def test_why_a_part_waits_for_its_label(self) -> None:
        work, reading = make_label("Work"), make_label()
        give_work(work)
        give(reading, at(12, 7, 21), 120)
        book = anywhere(1, label=reading)
        essay = anywhere(1, label=make_label("Free", work), not_before=at(12, 7, 10))
        replan(NOW)

        why = {o.series.pk: o.why for o in make_plan(NOW).occurrences if o.step is not None}

        self.assertIn("Your Reading schedule begins at 21:00.", why[book.pk])
        self.assertIn("Your Free schedule excludes Work until 18:00.", why[essay.pk])

    def test_hours_are_the_clocks_when_it_changes(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 21), 60)
        book = anywhere(1, label=reading, not_before=at(3, 28, 12, year=2027))

        plan = solve(problem_from(load(), at(3, 1, 7, year=2027), Limits()))

        self.assertEqual(plan.placements[book.steps.get().pk].start, at(3, 28, 21, year=2027))


class EditingTests(LabelCase):
    def form(self, label: Label | None = None, **data: Any) -> LabelForm:
        return LabelForm(data, instance=label)

    def save(self, label: Label | None = None, **data: Any) -> Label:
        form = self.form(label, **{"color": PRESET, **data})
        self.assertTrue(form.is_valid(), form.errors)
        return editing.save_label(form)

    def test_a_new_label_with_its_weekly_time(self) -> None:
        label = self.save(name="Reading", weekdays=["2", "6"], time_start="22:00", time_end="00:30")

        given = label.times.get()
        self.assertEqual((given.start, given.duration_minutes), (at(12, 9, 22), 150))
        self.assertEqual(given.rrule, "FREQ=WEEKLY;BYDAY=WE,SU")
        self.assertEqual([times for _, times in label_rows(NOW)[0].times], ["Wed, Sun, 22:00–00:30"])

    def save_time(self, given: LabelTime, **data: Any) -> LabelTime:
        form = LabelTimeForm(data, instance=given)
        self.assertTrue(form.is_valid(), form.errors)
        return editing.save_label_time(form)

    def test_giving_a_label_time_and_changing_it(self) -> None:
        reading = make_label()
        hours = {"time_start": "21:00", "time_end": "23:00", "first_day": "2026-12-08"}
        once = self.save_time(LabelTime(label=reading), **hours)
        self.assertEqual((once.start, once.duration_minutes, once.rrule), (at(12, 8, 21), 120, ""))

        evenings = self.save_time(once, **hours, weekdays=["0", "2"], last_day="2026-12-30")
        self.assertEqual((evenings.start, evenings.until), (at(12, 9, 21), at(12, 30, 21)))
        editing.skip_occurrence(evenings, at(12, 14, 21))
        editing.place_occurrence(evenings, at(12, 16, 21), at(12, 16, 19), scope="following")
        form = LabelTimeForm(instance=evenings)
        self.assertEqual((form["time_start"].value(), form["weekdays"].value()), (time(19), ["0", "2"]))

        self.save_time(evenings, **{**hours, "time_start": "20:00"}, weekdays=["0", "2"])
        evenings.refresh_from_db()
        self.assertFalse(evenings.retimes.exists())  # every one has the new hours, but the one left out stays out
        self.assertEqual(evenings.skips.get().original_start, at(12, 14, 20))
        self.assertIsNone(evenings.until)
        wrong = LabelTimeForm({**hours, "last_day": "2026-12-01"}, instance=LabelTime(label=reading))
        self.assertIn("last_day", wrong.errors)

    def test_what_a_label_cannot_be(self) -> None:
        work, free = make_label("Work"), make_label("All", make_label("Sport"))
        give(work, at(12, 7, 9), 60)
        cases: list[tuple[str, Label | None, dict[str, Any], str]] = [
            ("reserved", None, {"name": "Default"}, "name"),
            ("taken", None, {"name": "work"}, "name"),
            ("half a time", None, {"name": "A", "time_start": "09:00"}, "time_start"),
            ("no day", None, {"name": "A", "time_start": "09:00", "time_end": "10:00"}, "weekdays"),
            ("both", None, {"name": "A", "all_time": "on", "time_start": "9:00", "time_end": "10:00"}, "all_time"),
            ("has times", work, {"name": "Work", "all_time": "on"}, "all_time"),
            ("is left out", Label.objects.get(name="Sport"), {"name": "Sport", "all_time": "on"}, "all_time"),
            ("leaves out all time", None, {"name": "A", "all_time": "on", "outside": [free.pk]}, "outside"),
            ("leaves out itself", free, {"name": "All", "all_time": "on", "outside": [free.pk]}, "outside"),
        ]
        for name, label, data, field in cases:
            with self.subTest(name):
                self.assertIn(field, self.form(label, **data).errors)

    def test_only_a_chain_has_a_label_and_all_time_has_no_times(self) -> None:
        free, work = make_label("Free", make_label("Work")), Label.objects.get(name="Work")
        event = {"title": "A", "kind": "single", "start_0": "2026-12-08", "duration_minutes": 60, "priority": 0}
        form = SeriesForm({**event, "color": PRESET, "label": work.pk})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(editing.save_series(form).label)
        with self.assertRaisesMessage(ValidationError, "Only projects use availability schedules."):
            Series(title="B", kind="single", start=NOW, duration_minutes=5, label=work).clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Series.objects.create(title="B", kind="single", start=NOW, duration_minutes=5, label=work)
        with self.assertRaisesMessage(ValidationError, "covers all time"):
            LabelTime(label=free, start=NOW, duration_minutes=5).clean()

    def test_deleting_a_label(self) -> None:
        work = make_label("Work")
        give_work(work)
        essay = anywhere(1, label=make_label("Free", work))
        project = anywhere(1, label=work, title="Project")
        self.assertEqual(
            deleting(work),
            "All its hours will be deleted. The project using this schedule will switch to “Any time”. “Free” will no "
            "longer exclude these hours.",
        )

        editing.delete_label(work)

        project.refresh_from_db()
        self.assertIsNone(project.label)
        self.assertEqual(set(Series.objects.all()), {project, essay})
        self.assertFalse(LabelTime.objects.exists())


class UndoTests(LabelCase):
    def undone(self, change: Any) -> None:
        def state() -> str:
            return history.fingerprint(history.capture())

        before, was = history.capture(), state()
        change()
        self.assertIsNotNone(history.record_if_changed("a change", before))
        self.assertNotEqual(state(), was)
        history.undo()
        self.assertEqual(state(), was)

    def test_undo_brings_labels_back(self) -> None:
        work = make_label("Work")
        hours = give_work(work)
        editing.skip_occurrence(hours, at(12, 8, 9))
        editing.place_occurrence(hours, at(12, 9, 9), minutes=300, scope="following")
        free = make_label("Free", work)
        anywhere(1, label=free)
        replan(NOW)

        changes = {
            "added": lambda: make_label("New", work),
            "renamed": lambda: Label.objects.filter(pk=work.pk).update(name="Job"),
            "deleted": lambda: editing.delete_label(Label.objects.get(name="Work")),
            "left out": free.outside.clear,
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.undone(change)

    def test_revisions_from_before_labels(self) -> None:
        event = make_work()
        chain = anywhere(1)
        replan(NOW)
        saved = json.loads(history.capture())
        for name in ("Label", "LabelTime", "LabelTimeSkip", "LabelTimeRetime"):
            del saved[name]
        for record in saved["Series"]:
            del record["fields"]["label"]
        lists = [saved[name] for name in history.UNNAMED]
        for name, data in {"by name": saved, "a list per model": lists}.items():
            with self.subTest(name):
                Series.objects.filter(pk=chain.pk).update(label=make_label("Work"))
                Revision.objects.create(label="old", data=json.dumps(data))
                history.undo()
                self.assertEqual(set(Series.objects.filter(label=None)), {event, chain})
                self.assertFalse(Label.objects.exists())


class PageTests(LabelCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_the_whole_way_through_the_pages(self) -> None:
        settings = reverse("planner:series_list") + "?view=availability"
        form = {"name": "Work", "color": PRESET, "weekdays": ["0"], "time_start": "09:00", "time_end": "17:00"}
        self.assertRedirects(self.client.post(reverse("planner:label_new"), form), settings)
        work = Label.objects.get()
        self.assertContains(self.client.get(settings), "Mon, 09:00–17:00")
        more = {"weekdays": ["5"], "time_start": "10:00", "time_end": "12:00", "first_day": "2026-12-07"}
        page = reverse("planner:label_edit", args=[work.pk])
        self.assertRedirects(self.client.post(reverse("planner:label_time_new", args=[work.pk]), more), page)
        self.assertContains(self.client.get(page), "Sat, 10:00–12:00")
        self.assertContains(
            self.client.get(reverse("planner:label_edit", args=[work.pk])), "All its hours will be deleted"
        )
        edit = {"name": "default"}
        self.assertContains(self.client.post(reverse("planner:label_edit", args=[work.pk]), edit), "Edit schedule Work")

        chain = anywhere(1, label=work)
        for url in (reverse("planner:series_list"), reverse("planner:series_detail", args=[chain.pk])):
            self.assertContains(self.client.get(url), "Work")
        monday, saturday = work.times.all()
        skipped = {"start": at(12, 7, 9).isoformat()}
        self.client.post(reverse("planner:label_time_skip", args=[monday.pk]), {"start": at(12, 14, 9).isoformat()})
        self.client.post(reverse("planner:label_time_skip", args=[monday.pk]), skipped)
        shown = self.client.get(reverse("planner:label_time_edit", args=[monday.pk]))
        self.assertContains(shown, "<span>Mon</span> <span>14</span> <span>Dec</span>")
        self.client.post(reverse("planner:label_skip_restore", args=[monday.skips.earliest("original_start").pk]))
        self.assertEqual(monday.skips.count(), 1)
        moved = {"kind": "label", "id": monday.pk, "scope": "following", "minutes": "60"}
        self.client.post(reverse("planner:place"), {**moved, "start": at(12, 21, 9).isoformat()})
        self.client.post(reverse("planner:label_retime_remove", args=[monday.retimes.get().pk]))
        self.assertFalse(monday.retimes.exists())
        self.client.post(reverse("planner:label_time_delete", args=[saturday.pk]))
        self.assertEqual(work.times.get(), monday)
        response = self.client.post(reverse("planner:label_delete", args=[work.pk]))
        self.assertEqual(response.headers["HX-Redirect"], settings)
        self.assertFalse(Label.objects.exists())

    def test_the_form_for_a_new_time_opens_and_comes_back_with_its_mistakes(self) -> None:
        work = make_label("Work")
        url = reverse("planner:label_time_new", args=[work.pk])

        self.assertContains(self.client.get(url), "Add hours to Work")
        no_hours = {"weekdays": ["5"], "first_day": "2026-12-07"}
        self.assertContains(self.client.post(url, no_hours), "This field is required.", count=2)
        ends_first = {**no_hours, "time_start": "10:00", "time_end": "12:00", "last_day": "2026-12-01"}
        self.assertContains(self.client.post(url, ends_first), "The end date can&#x27;t be before the start date.")
        self.assertFalse(work.times.exists())

    def test_only_hours_of_one_label_that_overlap_become_one(self) -> None:
        reading, work = make_label("Reading"), make_label("Work")
        for start, minutes in ((at(12, 7, 17), 380), (at(12, 7, 21, 30), 150), (at(12, 7, 18), 60)):
            give(reading, start, minutes, "")
        give(reading, at(12, 8), 60, "")  # from midnight, where the others end
        give(work, at(12, 7, 16), 120, "")

        hours = make_plan(NOW).label_hours

        self.assertEqual(
            [(each.label.name, each.start, each.end, len(each.times)) for each in hours],
            [
                ("Work", at(12, 7, 16), at(12, 7, 18), 1),
                ("Reading", at(12, 7, 17), at(12, 8), 3),
                ("Reading", at(12, 8), at(12, 8, 1), 1),
            ],
        )

    def test_hours_that_overlap_are_one_block_that_offers_each(self) -> None:
        reading = make_label("Reading")
        give(reading, at(12, 7, 17), 380, "FREQ=WEEKLY;BYDAY=MO")
        give(reading, at(12, 7, 21, 30), 150, "FREQ=WEEKLY;BYDAY=MO")

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"})

        self.assertContains(page, "week-label-tint", count=1)
        self.assertNotContains(page, 'data-kind="label"')  # which one would be dragged?
        dialogs = page.context["dialogs"]
        self.assertEqual([each["when"] for each in dialogs["d1l1"]["times"]], ["17:00–23:20", "21:30–00:00"])
        for each in dialogs["d1l1"]["times"]:
            self.assertEqual(dialogs[each["id"]]["within"], "d1l1")
            self.assertTrue(dialogs[each["id"]]["skip"])

    def test_the_week_draws_labels_under_the_blocks(self) -> None:
        for name in ("Work", "Reading"):
            give(make_label(name), at(12, 7, 9), 120, "")
        anywhere(1, label=Label.objects.get(name="Work"))
        replan(NOW)
        plan = make_plan(NOW)

        day = build_week(plan.occurrences, at(12, 7).date(), NOW, AMS, label_hours=plan.label_hours).days[0]

        self.assertEqual([(b.id, b.lane, b.lanes) for b in day.label_hours], [("d1l1", 0, 2), ("d1l2", 1, 2)])
        self.assertEqual([(b.id, b.lanes) for b in day.blocks], [("d1b1", 1)])
        page = self.client.get(reverse("planner:week"))
        self.assertContains(page, "week-label-tint", count=2)
        year = build_year(plan.occurrences, at(12, 1).date(), NOW, AMS, set())
        self.assertEqual([entry.series.title for entry in year.entries], ["Driving theory"])

    def test_a_label_is_no_series(self) -> None:
        reading = make_label()
        give(reading, at(12, 7, 21), 60)
        chain = anywhere(1, label=reading, title="Ulysses")
        replan(NOW)

        listed = self.client.get(reverse("planner:series_list")).context["overview"]
        self.assertEqual([row["series"] for row in listed], [chain])
        self.assertEqual([series for row in priorities.levels() for series in row], [chain])
        self.assertEqual([o.series for o in make_plan(NOW).occurrences], [chain])


class ToolTests(PlannerToolCase):
    def setUp(self) -> None:
        super().setUp()
        Label.objects.all().delete()  # the hours its chain has in the other tests
        replan(NOW)

    def test_labels_by_the_assistant(self) -> None:
        said = self.text("planner_add_label", name="Nights", weekdays=["mon"], time_start="22:00", time_end="23:30")
        nights = Label.objects.get()
        self.assertIn(f"Added l{nights.pk} Nights. Its time is h", said)
        self.text("planner_add_label", name="Days", all_time=True, outside=[f"l{nights.pk}"])
        self.text("planner_update_series", series=f"s{self.chain.pk}", label=f"l{nights.pk}")

        table = rows(self.text("planner_labels"))
        self.assertEqual([row[1:3] for row in table[1:]], [["Days", "Any time except Nights"], ["Nights", table[2][2]]])
        self.assertIn("Mon, 22:00–23:30", table[2][2])
        self.assertEqual(table[2][3], f"s{self.chain.pk} Reading")
        listed = {row[2]: row for row in rows(self.text("planner_series"))}
        self.assertEqual(listed["Reading"][-1], f"l{nights.pk} Nights")
        plan = {row[6]: row for row in rows(self.text("planner_plan", days=1))}
        given = nights.times.get()
        self.assertEqual(plan["Nights"][4:6], [f"h{given.pk}", "label"])
        self.assertEqual(plan["Reading"][1], "2026-12-07 22:00")
        self.assertNotIn("Nights", listed)
        free = rows(self.text("planner_free_time", days=1, ignore_chains=True))
        self.assertEqual(free[-1][1:3], ["2026-12-07 18:00", "2026-12-08 00:00"])

        self.text("planner_update_series", series=f"s{self.chain.pk}", title="Books")
        self.chain.refresh_from_db()
        self.assertEqual(self.chain.label, nights)  # left out: it stays
        self.text("planner_update_series", series=f"s{self.chain.pk}", label=None)
        self.chain.refresh_from_db()
        self.assertIsNone(self.chain.label)
        self.text("planner_update_label", label=f"l{nights.pk}", name="Late")
        self.text("planner_undo")
        self.assertTrue(Label.objects.filter(name="Nights").exists())

    def test_times_of_a_label_by_the_assistant(self) -> None:
        label = make_label("Nights")
        hours = {"time_start": "22:00", "time_end": "23:00"}
        self.assertIn("Every day, 22:00–23:00", self.text("planner_add_label_time", label=f"l{label.pk}", **hours))
        given = label.times.get()
        once = {"first_day": "2026-12-09", "last_day": "2026-12-09"}
        self.text("planner_add_label_time", label=f"l{label.pk}", **hours, **once)
        self.assertEqual(len([o for o in make_plan(NOW).label_times if o.time.pk != given.pk]), 1)

        named = f"h{given.pk}"
        self.text("planner_update_label_time", label_time=named, weekdays=["mon"])
        self.assertEqual(LabelTime.objects.get(pk=given.pk).rrule, "FREQ=WEEKLY;BYDAY=MO")
        said = self.text(
            "planner_move_occurrence", series=named, occurrence="2026-12-07 22:00", start="2026-12-07 20:00"
        )
        self.assertIn(f"{named} Nights to 2026-12-07 20:00", said)
        self.text("planner_skip_occurrence", series=named, occurrence="2026-12-14 22:00")
        self.assertEqual(given.skips.count(), 2)

    def test_trying_a_chain_with_a_label(self) -> None:
        label = make_label("Nights")
        give(label, at(12, 7, 22), 90)
        draft = {"title": "Book", "kind": "chain", "steps": [{"title": "One", "minutes": 60}]}

        said = self.text("planner_what_if", add=[{**draft, "label": f"l{label.pk}"}])

        self.assertIn("Book – 1. One: 2026-12-07 22:00-2026-12-07 23:00", said)
        text, refused = self.call("planner_what_if", add=[{**draft, "label": "l999"}])
        self.assertTrue(refused)
        self.assertIn("You have no label l999", text)
