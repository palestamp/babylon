"""A step's window: what you save, what it lets go of, and what others put on it."""

from datetime import datetime, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.actions import EDITOR
from planner.forms import StepForm
from planner.models import Revision, Series, Step, StepPart
from planner.services import editing, scheduler
from planner.services.editing import PlannerError
from planner.services.windows import date_said, deadline_said, inherited_deadlines, own_start, span_said, start_said

from .dialogs import step_panels, week_steps
from .helpers import NOW, FrozenClockMixin, at, fresh, make_chain
from .test_settle import counted_plans


def add_step(chain: Series, minutes: int = 60, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    values: dict[str, Any] = {"title": f"Step {position}", "duration_minutes": minutes, **fields}
    return Step.objects.create(series=chain, position=position, **values)


class WordsTests(TestCase):
    def test_moments_in_words(self) -> None:
        for said, expected in (
            (start_said(at(12, 8)), "Tue 8 Dec"),
            (start_said(at(12, 8, 15)), "Tue 8 Dec · 15:00"),
            (
                start_said(at(1, 2, 15, year=timezone.localdate().year + 1))[-12:],
                f"{timezone.localdate().year + 1} · 15:00",
            ),
            (deadline_said(at(12, 9)), "Tue 8 Dec"),  # the whole of Tuesday
            (deadline_said(at(12, 9, 17)), "Wed 9 Dec · 17:00"),
            (span_said(at(12, 8, 10), at(12, 8, 11, 30)), "Tue 8 Dec · 10:00–11:30"),
            (span_said(at(12, 8, 23), at(12, 9)), "Tue 8 Dec · 23:00–00:00"),
            (span_said(at(12, 8, 23, 30), at(12, 9, 0, 30)), "Tue 8 Dec · 23:30–00:30 next day"),
        ):
            with self.subTest(expected):
                self.assertEqual(said.replace(f" {2026} ", " ").removesuffix(" 2026"), expected)


class DateWordsTests(FrozenClockMixin, TestCase):
    def test_a_date_is_as_short_as_it_can_be(self) -> None:
        year = NOW.year
        for said, expected in (
            (date_said(at(12, 8)), "Tue 8 Dec"),
            (date_said(at(12, 8, 15)), "Tue 8 Dec · 15:00"),
            (date_said(at(12, 9), ends=True), "Tue 8 Dec"),  # the whole of Tuesday
            (date_said(at(12, 8, 23, 59), ends=True), "Tue 8 Dec"),  # as good as the whole of it
            (date_said(at(12, 8, 23, 59)), "Tue 8 Dec · 23:59"),  # a start at that time is no whole day
            (date_said(at(12, 8, 17), ends=True), "Tue 8 Dec · 17:00"),
            (date_said(at(1, 2, year=year + 1)), "Sat 2 Jan"),  # the next year, but near
            (date_said(at(12, 8, year=year + 1)), f"Wed 8 Dec {year + 1}"),
        ):
            with self.subTest(expected):
                self.assertEqual(said, expected)


class WindowCase(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        # two hours each evening: a four-hour step takes two
        self.chain = make_chain(0, opens=None, closes=None, title="Ethics")
        self.step = add_step(self.chain, 240, title="Kant", splittable=True, min_part_minutes=120)
        scheduler.replan(NOW)

    def stored(self) -> Step:
        return Step.objects.get(pk=self.step.pk)

    def parts(self) -> list[StepPart]:
        return list(self.step.parts.order_by("index"))

    def post(self, name: str, pk: int, **data: str) -> Any:
        """What an editor of the page posts."""
        return self.client.post(reverse(f"planner:{name}", args=[pk]), data, headers={EDITOR: "1"})


class SetWindowTests(WindowCase):
    def test_both_limits_are_one_change_and_one_plan(self) -> None:
        scheduler.forget_plan()
        with counted_plans() as solved:
            saved = editing.set_window(self.step, at(12, 9, 15), at(12, 12))

        step = self.stored()
        self.assertEqual((step.not_before, step.deadline, saved.changed), (at(12, 9, 15), at(12, 12), True))
        self.assertEqual(len(solved), 1)
        self.assertTrue(all(part.start >= at(12, 9, 15) for part in self.parts()))

    def test_a_deadline_alone_touches_neither_the_start_nor_what_you_pinned(self) -> None:
        part = self.parts()[0]
        editing.place_part(part, at(12, 7, 18))
        for stored in ({"not_before": at(12, 7)}, {"pinned_not_before": at(12, 7, 17)}, {}):
            with fresh(self, str(stored)):
                Step.objects.filter(pk=self.step.pk).update(**stored)
                before = self.stored()
                editing.set_window(self.step, own_start(before, NOW), at(12, 20))

                step = self.stored()
                self.assertEqual(step.deadline, at(12, 20))
                self.assertEqual(
                    (step.not_before, step.pinned_not_before), (before.not_before, before.pinned_not_before)
                )
                self.assertTrue(StepPart.objects.get(pk=part.pk).pinned)

    def test_a_later_start_releases_only_the_pins_before_it(self) -> None:
        self.assertEqual(len(self.parts()), 2)
        early, late = self.parts()
        editing.place_part(late, at(12, 12, 10))
        editing.place_part(early, at(12, 8, 10))

        saved = editing.set_window(self.step, at(12, 9), None)

        self.assertEqual(saved.released, [at(12, 8, 10)])
        self.assertEqual([part.pinned for part in self.parts()].count(True), 1)
        self.assertTrue(StepPart.objects.filter(step=self.step, pinned=True, start=at(12, 12, 10)).exists())
        self.assertTrue(all(part.start >= at(12, 9) for part in self.parts()))

    def test_clearing_the_start_lifts_a_wait_too(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(not_before=at(12, 8), pinned_not_before=at(12, 9))

        editing.set_window(self.step, None, None)

        step = self.stored()
        self.assertEqual((step.not_before, step.pinned_not_before), (None, None))

    def test_saving_what_is_there_changes_nothing(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(pinned_not_before=at(12, 9, 15), deadline=at(12, 20))

        self.assertFalse(editing.set_window(self.step, at(12, 9, 15), at(12, 20)).changed)

        self.assertEqual(self.stored().pinned_not_before, at(12, 9, 15))

    def test_what_is_refused(self) -> None:
        for start, deadline in ((at(12, 9), at(12, 9)), (at(12, 9), at(12, 8))):
            with self.assertRaisesMessage(PlannerError, "must be after the earliest start"):
                editing.set_window(self.step, start, deadline)
        editing.set_done(self.step, True)
        with self.assertRaisesMessage(PlannerError, "The dates of a completed step can't be changed."):
            editing.set_window(self.step, None, at(12, 20))

    def test_a_part_fixed_before_the_earliest_start_takes_it_along(self) -> None:
        editing.set_window(self.step, at(12, 9), None)

        editing.place_part(self.parts()[0], at(12, 8, 10))

        self.assertEqual(self.stored().not_before, at(12, 8, 10))

    def test_going_on_right_away_lifts_an_earliest_start_ahead(self) -> None:
        for resume, kept in (("now", False), ("hour", True)):
            with fresh(self, resume):
                editing.set_window(self.step, at(12, 9), None)
                editing.set_part_partly_done(self.parts()[0], 60, resume)
                self.assertEqual(own_start(self.stored(), NOW), at(12, 9) if kept else None)


class InheritedTests(WindowCase):
    def test_who_asks_for_what(self) -> None:
        add_step(self.chain, deadline=at(12, 15))
        add_step(self.chain)
        steps = list(self.chain.steps.order_by("position"))
        for deadline, expected in ((None, ["“Step 2”", None, None]), (at(12, 12), ["the project"] * 3)):
            with self.subTest(deadline=deadline):
                self.chain.deadline = deadline
                found = inherited_deadlines(self.chain, steps)
                self.assertEqual([found[s.pk].source if s.pk in found else None for s in steps], expected)

    def test_clearing_its_own_date_leaves_the_projects(self) -> None:
        Series.objects.filter(pk=self.chain.pk).update(deadline=at(12, 20))
        editing.set_window(self.step, None, at(12, 15))
        url = reverse("planner:series_detail", args=[self.chain.pk])
        before = step_panels(self.client.get(url).content.decode())[0]["window"]
        self.post("step_about", self.step.pk, deadline_0="", deadline_1="")
        after = step_panels(self.client.get(url).content.decode())[0]["window"]

        self.assertEqual(before["deadline"]["said"], "Mon 14 Dec")
        self.assertNotIn("tighter", {k for k, v in before["inherited"].items() if v})
        self.assertNotIn("deadline", after)
        self.assertEqual(
            after["inherited"]["said"], "The project is due on 19 December, so this step must be completed by then."
        )
        self.assertTrue(after["inherited"]["tighter"])
        # what the pages show: the date that holds, and whose it is when it isn't the step's own
        self.assertEqual(before["due"], {"said": "Mon 14 Dec"})
        self.assertEqual(after["due"], {"said": "Sat 19 Dec", "source": "from the project"})


class WindowPageTests(WindowCase):
    def test_it_is_saved_from_either_page_and_undone_as_one(self) -> None:
        for page in ("/planner/?start=2026-12-07", f"/planner/series/{self.chain.pk}/"):
            with fresh(self, page):
                response = self.post(
                    "step_about",
                    self.step.pk,
                    start_0="2026-12-09",
                    start_1="15:00",
                    deadline_0="2026-12-20",
                    deadline_1="",
                    next=page,
                )
                self.assertRedirects(response, page, fetch_redirect_response=False)
                step = self.stored()
                self.assertEqual((step.not_before, step.deadline), (at(12, 9, 15), at(12, 21)))
                self.assertContains(self.client.get(page), "Dates saved for “Kant”.", count=1)
                self.assertEqual(Revision.objects.count(), 1)
                self.client.post(reverse("planner:undo"))
                step = self.stored()
                self.assertEqual((step.not_before, step.deadline), (None, None))

    def test_errors_go_beside_their_fields_and_nothing_is_saved(self) -> None:
        for data, errors in (
            ({"start_1": "15:00"}, {"start": "Enter a date as well."}),
            ({"deadline_1": "15:00"}, {"deadline": "Enter a date as well."}),
            (
                {"start_0": "2026-12-09", "deadline_0": "2026-12-08"},
                {"deadline": "The deadline must be after the earliest start."},
            ),
        ):
            with self.subTest(data=data):
                response = self.post("step_about", self.step.pk, **data)
                self.assertEqual((response.status_code, response.json()), (422, errors))
        self.assertFalse(Revision.objects.exists())
        self.assertIsNone(self.stored().not_before)
        plain = self.client.post(reverse("planner:step_about", args=[self.step.pk]), {"start_1": "15:00"})
        self.assertContains(self.client.get(plain["Location"]), "Enter a date as well.")

    def test_it_says_what_it_released(self) -> None:
        editing.place_part(self.parts()[0], at(12, 8, 10))
        page = f"/planner/series/{self.chain.pk}/"
        window = step_panels(self.client.get(page).content.decode())[0]["window"]
        self.assertEqual(window["pins"], [{"at": "2026-12-08T10:00", "said": "on Tuesday at 10:00"}])

        self.post("step_about", self.step.pk, start_0="2026-12-09", next=page)

        self.assertContains(self.client.get(page), "on Tuesday at 10:00")

    def test_a_window_in_trouble_says_so(self) -> None:
        for values, trouble in (
            ({"deadline": at(12, 7, 9)}, "The projected finish is after the deadline."),
            ({"pinned_not_before": at(12, 9), "deadline": at(12, 8)}, "The earliest start is after the deadline."),
            ({}, None),
        ):
            with fresh(self, str(trouble)):
                Step.objects.filter(pk=self.step.pk).update(**values)
                page = self.client.get(reverse("planner:series_detail", args=[self.chain.pk])).content.decode()
                self.assertEqual(step_panels(page)[0]["window"].get("trouble"), trouble)


class FixTests(WindowCase):
    def fix(self, when: datetime, **data: str) -> Any:
        day, clock = f"{when:%Y-%m-%d}", f"{when:%H:%M}"
        return self.post("part_fix", self.parts()[0].pk, when_0=day, when_1=clock, next="/planner/", **data)

    def test_it_keeps_its_length(self) -> None:
        part = self.parts()[0]
        editing.place_part(part, at(12, 8, 9))

        self.post("part_fix", part.pk, when_0="2026-12-08", when_1="11:00")

        part.refresh_from_db()
        self.assertEqual((part.start, part.end, part.pinned), (at(12, 8, 11), at(12, 8, 13), True))

    def test_the_week_follows_it_to_where_it_is_now(self) -> None:
        response = self.fix(at(12, 16, 11))  # the length isn't said

        self.assertRedirects(response, "/planner/?start=2026-12-14", fetch_redirect_response=False)

    def test_another_length_is_asked_for_and_changes_the_estimate(self) -> None:
        part = self.parts()[0]

        self.fix(timezone.localtime(part.start), minutes=str(int(part.length.total_seconds()) // 60 + 30))

        self.assertTrue(self.parts()[0].pinned)  # also where it was
        self.assertEqual(self.stored().duration_minutes, 270)

    def test_it_is_not_put_outside_the_window_unasked(self) -> None:
        editing.set_window(self.step, at(12, 9), None)

        response = self.fix(at(12, 8, 11))

        self.assertEqual(response.status_code, 422)
        self.assertIn("before the earliest start", response.json()[""])
        self.assertEqual(self.stored().not_before, at(12, 9))

    def test_a_time_is_needed(self) -> None:
        for data in (
            {"when_0": "2026-12-08"},
            {"when_1": "10:00"},
            {"when_0": "2026-12-08", "when_1": "10:00", "minutes": "x"},
        ):
            with self.subTest(data=data):
                self.assertEqual(self.post("part_fix", self.parts()[0].pk, **data).status_code, 422)


class NotesTests(WindowCase):
    def test_notes_show_on_both_pages_and_leave_the_plan(self) -> None:
        before = [(part.pk, part.start) for part in self.parts()]
        scheduler.forget_plan()

        self.post("step_about", self.step.pk, description="Read\nsection I", next="/planner/")

        week = week_steps(self.client.get("/planner/").content.decode())
        series = step_panels(self.client.get(f"/planner/series/{self.chain.pk}/").content.decode())
        self.assertEqual({step["description"] for step in [*week, *series]}, {"Read\nsection I"})
        self.assertEqual([(part.pk, part.start) for part in self.parts()], before)
        self.client.post(reverse("planner:undo"))
        self.assertEqual(self.stored().description, "")

    def test_notes_and_dates_are_one_change(self) -> None:
        data = {"description": "Section I", "start_0": "2026-12-09", "deadline_0": "2026-12-20"}
        for sent, said in (
            (data, "Description and dates saved for “Kant”."),
            ({"description": "Section I"}, "Description saved for “Kant”."),
            ({"start_0": "2026-12-09"}, "Dates saved for “Kant”."),
        ):
            with fresh(self, said):
                self.post("step_about", self.step.pk, **sent, next="/planner/")
                self.assertContains(self.client.get("/planner/"), said, count=1)
                self.assertEqual(Revision.objects.count(), 1)
                self.client.post(reverse("planner:undo"))
                step = self.stored()
                self.assertEqual((step.description, step.not_before, step.deadline), ("", None, None))

    def test_what_is_not_sent_or_not_changed_stays(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(description="Two\nlines", deadline=at(12, 21))
        self.post("step_about", self.step.pk, description="Two\r\nlines", deadline_0="2026-12-20", next="/planner/")
        self.assertFalse(Revision.objects.exists())
        self.post("step_about", self.step.pk, start_0="2026-12-09")
        step = self.stored()
        self.assertEqual((step.description, step.not_before, step.deadline), ("Two\nlines", at(12, 9), at(12, 21)))

    def test_a_completed_step_keeps_its_dates_and_nothing_is_half_saved(self) -> None:
        editing.set_done(self.step, True)
        response = self.post("step_about", self.step.pk, description="Section I", start_0="", deadline_0="2026-12-20")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.stored().description, "")
        self.post("step_about", self.step.pk, description="Section I")
        self.assertEqual(self.stored().description, "Section I")


class PanelTests(WindowCase):
    """Both pages say the same, and offer what isn't refused."""

    def test_minutes_and_amounts(self) -> None:
        for values, progress in (
            ({}, {"left": "4 h remaining"}),
            ({"amount": 7, "unit": "questions"}, {"done": "0 of 7 questions completed", "left": "4 h remaining"}),
        ):
            with fresh(self, str(values)):
                Step.objects.filter(pk=self.step.pk).update(**values)
                week = week_steps(self.client.get("/planner/").content.decode())[0]
                (series,) = step_panels(self.client.get(f"/planner/series/{self.chain.pk}/").content.decode())
                self.assertEqual(week["progress"], progress)
                for name in ("progress", "window", "finish", "title"):
                    self.assertEqual(week[name], series[name])

    def test_a_total_credits_only_what_was_added(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(amount=7, unit="questions", min_part_minutes=30)
        self.post("part_partly_done", self.parts()[0].pk, reached="3", resume="now")
        self.post("part_partly_done", self.parts()[1].pk, reached="5", resume="now")

        self.assertEqual([part.amount for part in self.parts() if part.done_at], [3, 2])
        (panel,) = step_panels(self.client.get(f"/planner/series/{self.chain.pk}/").content.decode())
        self.assertEqual(panel["progress"]["done"], "5 of 7 questions completed")
        self.assertEqual(["reopen" in entry for entry in panel["completed"]], [False, True])
        self.assertRegex(panel["completed"][1]["said"], r"^Block 2 · .+ · \d\d:\d\d–\d\d:\d\d.* · 2 questions$")
        refused = self.post("part_partly_done", self.parts()[2].pk, reached="9", resume="now")
        self.assertEqual(refused.status_code, 422)

    def test_a_later_part_says_what_comes_first(self) -> None:
        add_step(self.chain, 60, title="Hume")
        scheduler.replan(NOW)

        steps = week_steps(self.client.get("/planner/?start=2026-12-07").content.decode())
        steps += week_steps(self.client.get("/planner/?start=2026-12-14").content.decode())

        self.assertEqual(len(self.parts()), 2)
        self.assertEqual(steps[0]["finish"]["label"], "Complete block")
        self.assertEqual(
            [step.get("blocked") for step in steps[1:]], ["Complete block 1 first.", "Complete “Kant” first."]
        )

    def test_a_short_part_is_only_finished(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(duration_minutes=8, splittable=False)
        scheduler.replan(NOW)
        (panel,) = step_panels(self.client.get(f"/planner/series/{self.chain.pk}/").content.decode())
        self.assertNotIn("log", panel["finish"])


class StepFormTests(WindowCase):
    """The "Edit step" form shows the same earliest start, a wait included."""

    def form(self, **changes: str) -> StepForm:
        step = self.stored()
        shown = StepForm(instance=step)
        start = shown.initial["not_before"]
        data = {"title": "Kant", "duration_minutes": "240", "splittable": "on", "min_part_minutes": "120"}
        if start:
            local = timezone.localtime(start)
            data |= {"not_before_0": f"{local:%Y-%m-%d}", "not_before_1": f"{local:%H:%M}"}
        return StepForm(data | changes, instance=step)

    def test_a_wait_left_alone_stays_one_and_another_start_replaces_it(self) -> None:
        wait = NOW + timedelta(days=2)
        Step.objects.filter(pk=self.step.pk).update(pinned_not_before=wait)

        form = self.form(title="Kant I")
        self.assertTrue(form.is_valid(), form.errors)
        editing.save_step(form)
        self.assertEqual((self.stored().not_before, self.stored().pinned_not_before), (None, wait))

        self.assertFalse(self.form(deadline_0=f"{timezone.localdate(NOW):%Y-%m-%d}").is_valid())
        form = self.form(not_before_0="2026-12-11", not_before_1="")
        self.assertTrue(form.is_valid(), form.errors)
        editing.save_step(form)
        self.assertEqual((self.stored().not_before, self.stored().pinned_not_before), (at(12, 11), None))
