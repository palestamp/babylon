from datetime import date, time, timedelta
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.forms import SeriesForm, StepForm
from planner.models import Series, Step
from planner.services.scheduler import replan
from planner.views import _gap

from .helpers import NOW, PRESET, at, make_chain, make_plan, make_work


def add_step(chain: Series, minutes: int = 60, **fields: Any) -> Step:
    position = chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def starts(chain: Series) -> list[Any]:
    return [s.start for s in Step.objects.filter(series=chain).order_by("position")]


class StartAndDeadlineTests(TestCase):
    def test_a_step_is_not_placed_before_its_earliest_start(self) -> None:
        chain = make_chain(0)
        add_step(chain, not_before=at(12, 9, 12))
        add_step(chain)

        replan(NOW)

        self.assertEqual(starts(chain), [at(12, 9, 18), at(12, 9, 19)])  # the next step follows it

    def test_a_week_fixed_course_lands_each_step_in_its_week(self) -> None:
        chain = make_chain(0)
        for week in (7, 14, 21):  # topics are taught on Mondays; each is due by the end of that week
            add_step(chain, not_before=at(12, week), deadline=at(12, week + 7))

        replan(NOW)

        self.assertEqual(starts(chain), [at(12, 7, 18), at(12, 14, 18), at(12, 21, 18)])
        self.assertFalse(Step.objects.filter(late=True).exists())

    def test_a_week_with_no_room_makes_the_step_late_but_still_places_it(self) -> None:
        chain = make_chain(0, opens=time(18), closes=time(19))
        Series.objects.create(  # every evening of week one is taken
            title="Away",
            kind=Series.Kind.RECURRING,
            priority=90,
            start=at(12, 7, 18),
            duration_minutes=60,
            rrule="FREQ=DAILY;COUNT=7",
        )
        first = add_step(chain, not_before=at(12, 7), deadline=at(12, 14))
        second = add_step(chain, not_before=at(12, 14), deadline=at(12, 21))

        replan(NOW)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.start, at(12, 14, 18))
        self.assertTrue(first.late)
        self.assertFalse(second.late)  # the next week's step is on time
        self.assertEqual(second.start, at(12, 15, 18))  # after the late step, still inside its week
        self.assertEqual([s.pk for s in make_plan(NOW).late], [first.pk])

    def test_the_chain_deadline_applies_to_every_step_and_the_earlier_one_wins(self) -> None:
        chain = make_chain(0, deadline=at(12, 9))
        on_time = add_step(chain)
        own_deadline = add_step(chain, deadline=at(12, 7, 18, 30))  # earlier than the chain's
        after_chain = add_step(chain)  # next day: past the chain deadline

        replan(NOW)

        for step in (on_time, own_deadline, after_chain):
            step.refresh_from_db()
        self.assertEqual(starts(chain), [at(12, 7, 18), at(12, 7, 19), at(12, 7, 20)])
        self.assertEqual((on_time.late, own_deadline.late, after_chain.late), (False, True, False))

    def test_chain_not_before_still_holds(self) -> None:
        chain = make_chain(1, not_before=at(12, 14))

        replan(NOW)

        self.assertEqual(starts(chain), [at(12, 14, 18)])

    def test_replanning_twice_changes_nothing_with_late_steps(self) -> None:
        chain = make_chain(0, deadline=at(12, 7, 12))
        add_step(chain)

        self.assertEqual(len(replan(NOW)), 1)
        self.assertEqual(replan(NOW), [])
        self.assertTrue(Step.objects.get().late)

    def test_a_deadline_must_follow_the_earliest_start(self) -> None:
        form = StepForm(
            {
                "title": "x",
                "duration_minutes": "60",
                "not_before_0": "2026-12-10",
                "not_before_1": "10:00",
                "deadline_0": "2026-12-09",
                "deadline_1": "10:00",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(form.non_field_errors(), ["The deadline must be after the earliest start."])  # said once


class DependencyTests(TestCase):
    def setUp(self) -> None:
        self.first = make_chain(2, title="Theory")
        self.second = make_chain(2, title="Practice", priority=10)
        self.second.depends_on.add(self.first)

    def test_a_chain_starts_after_the_one_it_waits_for_ends(self) -> None:
        replan(NOW)

        self.assertEqual(starts(self.first), [at(12, 7, 18), at(12, 7, 19)])
        self.assertEqual(starts(self.second), [at(12, 7, 20), at(12, 7, 21)])
        self.assertEqual(make_plan(NOW).waiting_for, {self.second.pk: [self.first.pk]})

    def test_it_follows_when_the_earlier_chain_moves(self) -> None:
        replan(NOW)
        Step.objects.filter(series=self.first, position=1).update(pinned_not_before=at(12, 10, 12))

        replan(NOW)

        self.assertEqual(starts(self.first), [at(12, 10, 18), at(12, 10, 19)])
        self.assertEqual(starts(self.second)[0], at(12, 10, 20))

    def test_it_waits_for_several_chains(self) -> None:
        third = make_chain(1, title="Reading", priority=5)
        self.second.depends_on.add(third)

        replan(NOW)

        self.assertEqual(starts(third), [at(12, 7, 20)])
        self.assertEqual(starts(self.second)[0], at(12, 7, 21))

    def test_a_high_priority_chain_pulls_the_one_it_waits_for_ahead_of_others(self) -> None:
        make_chain(1, title="Hobby", priority=20)  # ranks between the two, unrelated
        important = make_chain(1, title="Exam prep", priority=100)
        important.depends_on.add(self.first)  # a low-priority chain: it must still go first

        replan(NOW)

        self.assertLess(starts(self.first)[1], starts(important)[0])
        self.assertEqual(starts(self.first)[0], at(12, 7, 18))  # ahead of the hobby

    def test_it_is_unplaceable_when_the_chain_it_waits_for_is(self) -> None:
        Step.objects.filter(series=self.first, position=1).update(duration_minutes=24 * 60 * 3)  # fits no window

        replan(NOW)

        self.assertTrue(all(s.unplaceable for s in Step.objects.filter(series=self.second)))

    def test_a_finished_chain_stops_holding_the_other_back(self) -> None:
        replan(NOW)
        Step.objects.filter(series=self.first).update(done_at=at(12, 7, 15))
        Step.objects.filter(series=self.first).update(start=at(12, 7, 10), end=at(12, 7, 11))
        replan(at(12, 8, 7))

        self.assertEqual(starts(self.second)[0], at(12, 8, 18))

    def test_a_finished_chain_is_no_longer_shown_as_waited_for(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("reader"))
        pages = [reverse("planner:series_detail", args=[self.second.pk]), reverse("planner:series_list")]
        theory = Step.objects.filter(series=self.first)
        now = timezone.now()

        theory.filter(position=1).update(done_at=now, start=now, end=now)
        replan()
        self.assertContains(self.client.get(pages[0]), "after Theory")  # a step is still open
        self.assertContains(self.client.get(pages[1]), '<td class="plan-waits">Theory</td>')

        theory.update(done_at=now, start=now, end=now)
        replan()
        self.assertNotContains(self.client.get(pages[0]), "after Theory")
        self.assertNotContains(self.client.get(pages[1]), '<td class="plan-waits">Theory</td>')
        self.assertEqual(list(self.second.depends_on.all()), [self.first])  # reopen it, and it is waited for again

    def test_an_empty_chain_is_ignored(self) -> None:
        empty = make_chain(0, title="Nothing yet")
        self.second.depends_on.add(empty)

        replan(NOW)

        self.assertEqual(starts(self.second)[0], at(12, 7, 20))

    def test_a_cycle_is_broken_instead_of_failing(self) -> None:
        self.first.depends_on.add(self.second)

        with self.assertLogs("planner.solver", "WARNING"):
            replan(NOW)

        self.assertTrue(all(s.start is not None for s in Step.objects.all()))

    def test_order_is_unchanged_without_dependencies(self) -> None:
        self.second.depends_on.clear()
        work = make_work(priority=50)

        result = make_plan(NOW)

        self.assertEqual([o.series for o in result.occurrences if o.series == work][:1], [work])
        self.assertEqual(starts_of(result, self.first)[0], at(12, 7, 18))
        self.assertEqual(starts_of(result, self.second)[0], at(12, 7, 20))


def starts_of(result: Any, chain: Series) -> list[Any]:
    return [o.start for o in result.occurrences if o.series == chain]


class DependencyFormTests(TestCase):
    def data(self, **extra: Any) -> dict[str, Any]:
        return {
            "title": "Chain",
            "kind": "chain",
            "priority": "1",
            "color": PRESET,
            "weekdays": ["0"],
            **extra,
        }

    def test_a_chain_cannot_wait_for_one_that_waits_for_it(self) -> None:
        a, b = make_chain(1, title="A"), make_chain(1, title="B")
        b.depends_on.add(a)

        form = SeriesForm(self.data(depends_on=[b.pk]), instance=a)

        self.assertFalse(form.is_valid())
        self.assertIn("wait for each other", str(form.errors["depends_on"]))

    def test_the_dependencies_are_checkboxes_so_several_can_be_picked(self) -> None:
        make_chain(1, title="A")
        make_chain(1, title="B")

        form = SeriesForm()

        boxes = [str(box.tag()) for box in form["depends_on"]]
        self.assertEqual(len(boxes), 2)
        self.assertTrue(all('type="checkbox"' in box and 'name="depends_on"' in box for box in boxes))

    def test_a_chain_is_not_offered_itself(self) -> None:
        a = make_chain(1, title="A")

        form = SeriesForm(self.data(depends_on=[a.pk]), instance=a)

        self.assertFalse(form.is_valid())
        self.assertIn("depends_on", form.errors)

    def test_dependencies_and_deadline_are_saved_for_chains_and_cleared_otherwise(self) -> None:
        other = make_chain(1, title="Other")
        form = SeriesForm(self.data(depends_on=[other.pk], deadline_0="2026-12-20", deadline_1="12:00"))
        self.assertTrue(form.is_valid(), form.errors)
        chain = form.save()
        self.assertEqual(list(chain.depends_on.all()), [other])
        self.assertIsNotNone(chain.deadline)

        single = SeriesForm(
            {
                "title": "Dentist",
                "kind": "single",
                "priority": "1",
                "color": PRESET,
                "start_0": "2026-12-08",
                "start_1": "10:00",
                "duration_minutes": "30",
                "deadline_0": "2026-12-20",
                "deadline_1": "12:00",
                "depends_on": [other.pk],
            }
        )
        self.assertTrue(single.is_valid(), single.errors)
        saved = single.save()
        self.assertEqual((saved.deadline, saved.depends_on.count()), (None, 0))


class DeadlinePageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_the_series_list_flags_late_steps_and_waiting_chains(self) -> None:
        first = make_chain(1, title="Theory", deadline=None)
        Step.objects.filter(series=first).update(deadline=None)
        late = make_chain(1, title="Practice")
        late.depends_on.add(first)
        Step.objects.filter(series=late).update(
            not_before=None, deadline=NOW - timedelta(days=400)
        )  # a deadline long past: certainly missed

        response = self.client.get(reverse("planner:series_list"))

        self.assertContains(response, ">step late</span>")  # the project itself has no deadline
        self.assertContains(response, '<td class="plan-waits">Theory</td>')  # waits for

    def test_the_series_page_shows_the_constraints(self) -> None:
        first = make_chain(0, title="Theory")
        chain = make_chain(0, title="Practice", deadline=at(12, 31, 12), not_before=at(12, 1))
        chain.depends_on.add(first)
        add_step(chain, not_before=at(12, 8), deadline=at(12, 9))

        with patch("django.utils.timezone.now", return_value=NOW):  # the deadline still lies ahead
            response = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertContains(response, "after Theory")
        self.assertContains(response, "Theory")
        self.assertContains(response, "deadline ")
        self.assertContains(response, ">by Tue 8 Dec<")  # midnight: Tuesday is the last day there is time on
        self.assertContains(response, 'title="deadline Wed 9 Dec 2026, 00:00"')

    def test_the_series_page_shows_a_deadline_only_where_there_is_one(self) -> None:
        chain = make_chain(0, title="Practice")
        add_step(chain, deadline=at(12, 9, 17))
        add_step(chain)

        with patch("django.utils.timezone.now", return_value=NOW):  # the deadline still lies ahead
            response = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertEqual([row["due"] for row in response.context["rows"]], [date(2026, 12, 9), None])
        self.assertContains(response, 'title="deadline ', count=1)

    def test_a_step_shows_the_deadline_that_counts(self) -> None:
        chain = make_chain(0, deadline=at(12, 31))
        add_step(chain, deadline=at(12, 1), done_at=at(12, 1))  # finished: asks for nothing
        add_step(chain, deadline=at(12, 9))  # stricter than what follows: its own
        add_step(chain)  # none: that of step 5
        add_step(chain, deadline=at(12, 27))  # later than that of step 5
        add_step(chain, deadline=at(12, 25))
        add_step(chain)  # only the chain's
        with patch("django.utils.timezone.now", return_value=NOW):
            page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertEqual(
            [(row["due"], row["due_for"]) for row in page.context["rows"]],
            [
                (None, ""),
                (date(2026, 12, 8), ""),
                (date(2026, 12, 24), "step 5"),
                (date(2026, 12, 24), "step 5"),
                (date(2026, 12, 24), ""),
                (date(2026, 12, 30), "the chain"),
            ],
        )
        self.assertContains(page, "It has to be finished by Thu 24 Dec already, because of step 5.", count=2)
        self.assertNotContains(page, ">by Thu 24 Dec*</button>")
        self.assertContains(page, ">by Sat 26 Dec</button>")
        self.assertContains(page, ">by Thu 24 Dec</button>", count=1)  # its own: no asterisk
        self.assertContains(page, 'name="day" value="2026-12-26"')  # your own date is kept, and the form has it

    def test_a_step_that_holds_up_a_due_one_is_late(self) -> None:
        chain = make_chain(0, opens=time(18), closes=time(19))
        for deadline in (None, at(12, 20), at(12, 8)):  # an hour a day from the 7th
            add_step(chain, deadline=deadline)
        with patch("django.utils.timezone.now", return_value=NOW):
            page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertEqual([row["missed"] for row in page.context["rows"]], [False, True, True])

    def test_a_steps_deadline_is_set_changed_and_removed_from_the_chains_page(self) -> None:
        chain = make_chain(0)
        step = add_step(chain, not_before=at(12, 8))
        url = reverse("planner:step_deadline", args=[step.pk])
        for data, expected in (
            ({"day": "2026-12-23"}, at(12, 24)),  # the whole day counts
            ({"day": "2026-12-23", "time": "17:00"}, at(12, 23, 17)),
            ({"day": ""}, at(12, 23, 17)),  # refused: nothing changes
            ({"day": "2026-12-06"}, at(12, 23, 17)),  # refused: before its earliest start
            ({"clear": "1", "day": "2026-12-23"}, None),
        ):
            with self.subTest(data=data):
                response = self.client.post(url, data)
                step.refresh_from_db()
                self.assertEqual(step.deadline, expected)
                self.assertRedirects(
                    response, reverse("planner:series_detail", args=[chain.pk]), fetch_redirect_response=False
                )

    def test_the_deadline_form_opens_with_the_day_the_page_shows(self) -> None:
        chain = make_chain(0)
        add_step(chain, deadline=at(12, 24))
        add_step(chain, deadline=at(12, 24, 17))
        add_step(chain)

        page = self.client.get(reverse("planner:series_detail", args=[chain.pk])).content.decode()

        forms = page.split('class="step-due"')[1:]
        self.assertEqual(['name="day" value="2026-12-23"' in form for form in forms], [True, False, False])
        self.assertIn('name="time" value=""', forms[0])
        self.assertIn('name="day" value="2026-12-24"', forms[1])
        self.assertIn('name="time" value="17:00"', forms[1])
        self.assertIn('name="day" value=""', forms[2])
        self.assertEqual(['name="clear"' in form for form in forms], [True, True, False])

    def test_the_step_page_has_the_new_fields(self) -> None:
        step = add_step(make_chain(0))

        page = self.client.get(reverse("planner:step_edit", args=[step.pk]))

        self.assertContains(page, 'name="not_before_0"')
        self.assertContains(page, 'name="deadline_1"')


class DefaultTimeTests(TestCase):
    """A date without a time means midnight, in local time."""

    def step_data(self, **extra: Any) -> dict[str, Any]:
        return {"title": "x", "duration_minutes": "60", **extra}

    def test_a_date_alone_means_midnight(self) -> None:
        form = StepForm(self.step_data(not_before_0="2026-12-10", deadline_0="2026-12-12", deadline_1="18:30"))

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["not_before"], at(12, 10, 0, 0))
        self.assertEqual(form.cleaned_data["deadline"], at(12, 12, 18, 30))

    def test_the_forms_say_what_a_date_alone_means(self) -> None:
        series = SeriesForm()
        step = StepForm()

        for field in (series["start"], series["until"], series["not_before"], step["not_before"]):
            self.assertIn("A date alone means 00:00, the start of that day.", field.help_text)
        for field in (series["deadline"], step["deadline"]):
            self.assertIn("include the whole day", field.help_text)

    def test_deadlines_include_the_day_and_midnight_round_trips(self) -> None:
        for form in (SeriesForm(), StepForm()):
            field = form.fields["deadline"]
            self.assertEqual(field.clean(["2026-12-12", ""]), at(12, 13))
            self.assertEqual(field.clean(["2026-12-12", "00:00"]), at(12, 12))
            self.assertEqual(field.clean(field.widget.decompress(at(12, 13))), at(12, 13))

    def test_a_time_without_a_date_is_refused(self) -> None:
        form = StepForm(self.step_data(deadline_1="18:30"))

        self.assertFalse(form.is_valid())
        self.assertIn("Pick a date", str(form.errors["deadline"]))

    def test_nothing_entered_stays_empty(self) -> None:
        form = StepForm(self.step_data())

        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data["deadline"])

    def test_the_form_shows_a_date_and_a_time_input(self) -> None:
        html = str(StepForm()["deadline"])

        self.assertIn('type="date"', html)
        self.assertIn('type="time"', html)

    def test_an_existing_value_is_shown_in_local_time(self) -> None:
        step = Step(title="x", duration_minutes=60, deadline=at(12, 12, 18, 30))

        html = str(StepForm(instance=step)["deadline"])

        self.assertIn('value="2026-12-12"', html)
        self.assertIn('value="18:30"', html)

    def test_moving_a_step_to_a_date_means_midnight(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        step = add_step(make_chain(0))
        day = (timezone.localdate() + timedelta(days=10)).isoformat()

        self.client.post(reverse("planner:step_move", args=[step.pk]), {"when_0": day, "when_1": ""})

        step.refresh_from_db()
        assert step.pinned_not_before is not None
        local = timezone.localtime(step.pinned_not_before)
        self.assertEqual((local.date().isoformat(), local.hour, local.minute), (day, 0, 0))


class LatePartTests(TestCase):
    """A split step is late only on the parts that end after the deadline."""

    def setUp(self) -> None:
        # an hour each evening: a two-hour step needs two evenings; the deadline falls between them
        self.chain = make_chain(0, opens=time(18), closes=time(19))
        self.step = add_step(self.chain, 120, splittable=True, deadline=at(12, 7, 19, 30))

    def test_only_the_part_behind_the_deadline_is_late(self) -> None:
        result = make_plan(NOW)

        occurrences = [o for o in result.occurrences if o.step == self.step]
        placement = result.placements[self.step.pk]
        self.assertEqual([o.late for o in occurrences], [False, True])
        self.assertEqual([p.late for p in placement.parts], [False, True])
        self.assertTrue(placement.late)  # the step as a whole finishes late
        self.assertEqual(result.late, [self.step])

    def test_the_step_is_stored_as_late(self) -> None:
        replan(NOW)

        self.step.refresh_from_db()
        self.assertTrue(self.step.late)

    def test_a_step_that_makes_its_deadline_has_no_late_part(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(deadline=at(12, 9, 12))

        placement = make_plan(NOW).placements[self.step.pk]

        self.assertFalse(placement.late)
        self.assertFalse(any(p.late for p in placement.parts))

    def test_the_pages_mark_only_that_part(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        with patch("django.utils.timezone.now", return_value=NOW):  # the pages plan from "now"
            self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
            replan(NOW)

            detail = self.client.get(reverse("planner:series_detail", args=[self.chain.pk]))

        self.assertContains(detail, 'class="step-due-show is-missed"', count=1)  # the step's deadline itself is red
        self.assertContains(detail, 'chip chip-late">late</span>', count=1)  # only the late part

    def test_the_chains_deadline_is_red_only_when_the_chain_misses_it(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        with patch("django.utils.timezone.now", return_value=NOW):
            self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
            for deadline, missed in ((at(12, 8), True), (at(12, 31), False)):  # only the step is late for the second
                with self.subTest(deadline=deadline):
                    Series.objects.filter(pk=self.chain.pk).update(deadline=deadline)
                    replan(NOW)

                    page = self.client.get(reverse("planner:series_detail", args=[self.chain.pk])).content.decode()

                    above = page.split('class="series-head"')[1].split('<ol class="steps"')[0]
                    head = above.split("</header>")[0]
                    self.assertEqual('class="is-missed"' in head, missed)
                    self.assertIn(">2 h left<", head)
                    self.assertNotIn("steps done", above)
                    self.assertIn(">Mon 7 Dec<" if missed else ">Wed 30 Dec<", head)
                    self.assertIn(">Tue 8 Dec ", head)
                    self.assertIn(">1 day late<" if missed else ">22 days to spare<", head)

    def test_the_gap_between_the_deadline_and_the_planned_finish(self) -> None:
        for deadline, finish, complete, expected in (
            (at(12, 25), at(12, 26, 16, 30), True, "2 days late"),  # midnight: due by the end of the 24th
            (at(12, 25), at(12, 25, 1), True, "1 day late"),
            (at(12, 24, 17), at(12, 24, 19), True, "2 h late"),
            (at(12, 25), at(12, 25), True, "just in time"),  # until midnight, for a deadline at midnight
            (at(12, 24, 17), at(12, 24, 17), True, "just in time"),
            (at(12, 25), at(12, 23, 20), True, "1 day to spare"),
            (at(12, 25), at(12, 23, 20), False, ""),  # some work has no place yet
            (at(12, 25), at(12, 26, 20), False, "2 days late"),
            (at(12, 24, 23), at(12, 25, 0, 30), True, "1 h 30 min late"),  # a time of its own: hours, past midnight too
            (at(12, 24, 19), at(12, 24, 18, 30), True, "30 min to spare"),
        ):
            with self.subTest(deadline=deadline, finish=finish, complete=complete):
                self.assertEqual(_gap(deadline, finish, complete), expected)

    def test_a_step_due_after_its_chain_shows_the_chains_deadline(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(deadline=at(12, 20))
        Series.objects.filter(pk=self.chain.pk).update(deadline=at(12, 8))
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        with patch("django.utils.timezone.now", return_value=NOW):
            self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
            replan(NOW)

            page = self.client.get(reverse("planner:series_detail", args=[self.chain.pk]))

        self.assertContains(page, ">by Mon 7 Dec*</button>")  # the date it misses
        self.assertContains(page, "It has to be finished by Mon 7 Dec already, because of the chain.")

    def test_a_step_late_for_its_chains_deadline_shows_that_one_in_red(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(deadline=None)
        Series.objects.filter(pk=self.chain.pk).update(deadline=at(12, 7, 19, 30))
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        with patch("django.utils.timezone.now", return_value=NOW):
            self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
            replan(NOW)

            page = self.client.get(reverse("planner:series_detail", args=[self.chain.pk])).content.decode()

        shown = page.split('class="step-due"')[1].split("</button>")[0]
        self.assertIn("is-missed", shown)
        self.assertIn("because of the chain", shown)
